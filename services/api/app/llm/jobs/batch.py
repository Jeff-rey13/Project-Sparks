"""Background job: L1 + L2 over all unprocessed emails/remarks. Yields progress."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from typing import Any

from app import db
from app.llm.jobs import parser, remarks

_state: dict[str, Any] = {"running": False, "done": 0, "total": 0, "stage": "", "error": None, "started": None}
_lock = threading.Lock()


def state() -> dict[str, Any]:
    return dict(_state)


def store_extraction(message_id: int, res: dict[str, Any]) -> None:
    with db.cursor() as cur:
        cur.execute("DELETE FROM extractions WHERE message_id = ?", [message_id])
        rows = []
        for k, f in res["fields"].items():
            sp = f.get("span") or (None, None)
            rows.append((message_id, k, json.dumps(f["value"]), bool(f["uncertain"]), sp[0], sp[1], None))
        cur.executemany("INSERT INTO extractions VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        status = "uncertain" if res["uncertain"] else "parsed"
        cur.execute(
            "UPDATE messages SET parse_status = ? WHERE message_id = ? AND parse_status <> 'accepted'",
            [status, message_id],
        )


def process_all() -> Iterator[dict[str, Any]]:
    with _lock:
        if _state["running"]:
            yield {"type": "error", "message": "A processing job is already running."}
            return
        _state.update(running=True, done=0, error=None, started=time.time())
    try:
        with db.cursor() as cur:
            msgs = cur.execute("""SELECT message_id, raw_text, received_at FROM messages
                                  WHERE parse_status = 'new' ORDER BY message_id""").fetchall()
            rems = cur.execute("""SELECT r.report_id, r.remarks FROM noon_reports r
                                  LEFT JOIN remark_labels l USING (report_id)
                                  WHERE l.report_id IS NULL ORDER BY r.report_id""").fetchall()
        total = len(msgs) + len(rems)
        _state["total"] = total
        times: list[float] = []
        _state["stage"] = "Parsing emails (L1)"
        for mid, text, recv in msgs:
            t = time.perf_counter()
            res = parser.parse_email(text, recv.year)
            store_extraction(mid, res)
            if not res["stats"].get("cached"):
                times.append(time.perf_counter() - t)
            _state["done"] += 1
            yield _progress(f"Email {mid}", times)
        _state["stage"] = "Reading remarks (L2)"
        for rid, rm in rems:
            res = remarks.interpret(rm or "")
            remarks.store(rid, res)
            _state["done"] += 1
            yield _progress(f"Remark {rid}", times)
        from app.analysis.run import run_analysis

        _state["stage"] = "Updating analysis"
        run_analysis()  # L2 labels now exclude operational days from the baseline
        yield {"type": "done", **state(), "avg_s_per_email": round(sum(times) / len(times), 2) if times else None}
    except Exception as exc:  # noqa: BLE001
        _state["error"] = str(exc)
        yield {"type": "error", "message": str(exc)}
    finally:
        _state["running"] = False


def _progress(item: str, times: list[float]) -> dict[str, Any]:
    return {
        "type": "progress",
        "item": item,
        "done": _state["done"],
        "total": _state["total"],
        "stage": _state["stage"],
        "avg_s_per_email": round(sum(times) / len(times), 2) if times else None,
    }
