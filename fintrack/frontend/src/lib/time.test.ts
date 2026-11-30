import { describe, expect, it } from "vitest";
import { dayKey, fmtTime, fromInputValue, toInputValue } from "./time";

const TZ = "Asia/Almaty"; // UTC+5

describe("time in owner's timezone", () => {
  it("formats in Almaty regardless of device", () => {
    expect(fmtTime("2026-11-30T04:37:00Z", TZ)).toBe("09:37");
    expect(dayKey("2026-11-30T19:30:00Z", TZ)).toBe("2026-12-01"); // уже 1 декабря в Алматы
  });
  it("round-trips datetime-local", () => {
    expect(toInputValue("2026-11-30T04:37:00Z", TZ)).toBe("2026-11-30T09:37");
    expect(fromInputValue("2026-11-30T09:37", TZ)).toBe("2026-11-30T09:37:00+05:00");
    expect(new Date(fromInputValue("2026-12-01T00:30", TZ)).toISOString()).toBe("2026-11-30T19:30:00.000Z");
    expect(fromInputValue("2026-07-01T12:00", "Europe/Berlin")).toBe("2026-07-01T12:00:00+02:00");
  });
});
