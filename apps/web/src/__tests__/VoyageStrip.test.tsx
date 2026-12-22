import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

afterEach(cleanup);
import { VoyageStrip } from "@/components/VoyageStrip";
import type { EventRow, Performance, Voyage } from "@/lib/api";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

type Day = Performance["daily"][number];
const day = (date: string, status: "ok" | "warning" | "error"): Day =>
  ({ report_date: date, status, excess_pct: 1, excess_pct_smoothed: 1, voyage_id: "V01", labels: [], beaufort: 3 }) as unknown as Day;

const daily = [day("2026-06-01", "ok"), day("2026-06-02", "error"), day("2026-06-02", "ok"), day("2026-06-03", "warning")];
const voyages = [{ voyage_id: "V01", start_date: "2026-06-01", end_date: "2026-06-03", condition: "laden", from_port: "Port Hedland", to_port: "Qingdao" }] as unknown as Voyage[];
const events: EventRow[] = [];

describe("VoyageStrip", () => {
  it("collapses duplicate dates and announces the day count", () => {
    render(<VoyageStrip daily={daily} voyages={voyages} events={events} selected={null} onSelect={() => {}} />);
    expect(screen.getByRole("application").getAttribute("aria-label")).toContain("3 noon reports");
  });

  it("moves with the arrow keys and selects with Enter", () => {
    const onSelect = vi.fn();
    render(<VoyageStrip daily={daily} voyages={voyages} events={events} selected={null} onSelect={onSelect} />);
    const svg = screen.getByRole("application");
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    fireEvent.keyDown(svg, { key: "Enter" });
    expect(onSelect).toHaveBeenLastCalledWith("2026-06-02");
    fireEvent.keyDown(svg, { key: "End" });
    fireEvent.keyDown(svg, { key: "Enter" });
    expect(onSelect).toHaveBeenLastCalledWith("2026-06-03");
    fireEvent.keyDown(svg, { key: "Escape" });
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });
});
