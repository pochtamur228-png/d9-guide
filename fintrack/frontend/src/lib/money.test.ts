import { describe, expect, it } from "vitest";
import { fmtMoney, normalizeAmount } from "./money";

describe("fmtMoney", () => {
  it("formats tenge without float", () => {
    expect(fmtMoney("4500.00")).toBe("4 500 ₸");
    expect(fmtMoney("1234567.50")).toBe("1 234 567,50 ₸");
    expect(fmtMoney("-20000.00")).toBe("−20 000 ₸");
    expect(fmtMoney("0.00", "KZT", { signed: true })).toBe("0 ₸");
    expect(fmtMoney("100.00", "USD", { signed: true })).toBe("+100 $");
    expect(fmtMoney("0.10")).toBe("0,10 ₸");
    // больше 2^53 — float сломался бы, строки нет
    expect(fmtMoney("90071992547409930.00")).toBe("90 071 992 547 409 930 ₸");
  });
});

describe("normalizeAmount", () => {
  it("accepts common inputs", () => {
    expect(normalizeAmount("4 500")).toBe("4500");
    expect(normalizeAmount("4500,5")).toBe("4500.5");
    expect(normalizeAmount("1 234,56 ₸")).toBe("1234.56");
    expect(normalizeAmount("-500", true)).toBe("-500");
  });
  it("rejects bad inputs", () => {
    for (const s of ["", "abc", "1.234", "0", "-5", "1e5", "00"]) expect(normalizeAmount(s)).toBeNull();
  });
});
