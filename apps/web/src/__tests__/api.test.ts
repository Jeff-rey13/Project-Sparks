import { describe, expect, it } from "vitest";
import { parseSseChunk } from "@/lib/api";

describe("parseSseChunk", () => {
  it("parses complete events and keeps the partial tail", () => {
    const buf = 'data: {"type":"token","text":"Hi"}\n\ndata: {"type":"final"}\n\ndata: {"type":"tok';
    const { events, rest } = parseSseChunk(buf);
    expect(events).toEqual([{ type: "token", text: "Hi" }, { type: "final" }]);
    expect(rest).toBe('data: {"type":"tok');
  });

  it("handles CRLF line endings and multi-line data", () => {
    const { events } = parseSseChunk('data: {"type":\r\ndata: "x"}\r\n\r\n');
    expect(events).toEqual([{ type: "x" }]);
  });

  it("ignores keep-alive comments and invalid JSON", () => {
    const { events, rest } = parseSseChunk(": ping\n\ndata: not json\n\n");
    expect(events).toEqual([]);
    expect(rest).toBe("");
  });
});
