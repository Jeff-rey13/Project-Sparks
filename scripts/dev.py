"""Start the API and the web app together (cross-platform). Ctrl+C stops both."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROD = "--prod" in sys.argv


def main() -> None:
    uv = shutil.which("uv") or "uv"
    pnpm = shutil.which("pnpm") or "pnpm"
    api_cmd = [uv, "run", "uvicorn", "app.main:app", "--port", "8000"] + ([] if PROD else ["--reload"])
    web_cmd = [pnpm, "start"] if PROD else [pnpm, "dev"]
    procs = [
        subprocess.Popen(api_cmd, cwd=ROOT / "services" / "api"),
        subprocess.Popen(web_cmd, cwd=ROOT / "apps" / "web"),
    ]
    print("Sparks: API http://localhost:8000/docs  ·  web http://localhost:3000")
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
