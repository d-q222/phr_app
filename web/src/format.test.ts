import { expect, test, vi } from "vitest";
import { compareValues, dayInWords, daysBefore, daysFromNow, formatDate, grouped, keyed, rangeOf, resultOf, timeOf, today, whenIs } from "./format";

test.each([
  ["106", 106, "106 mg/dL"],
  ["<0.01", 0.01, "<0.01 mg/dL"],
  ["1,200", 1200, "1,200 mg/dL"],
  ["", 9, "9 mg/dL"],
  [null, 0, "0 mg/dL"],
  ["Positive", null, "Positive mg/dL"],
  ["", null, ""],
])("a result written %s and kept as %s reads %s", (result_value, numeric_value, said) => {
  expect(resultOf({ result_value, numeric_value, unit: "mg/dL" }).replace("\u00A0", " ")).toBe(said);
});

test("a number that disagrees with the written result is shown beside it", () => {
  const said = (result_value: string, numeric_value: number) => resultOf({ result_value, numeric_value, unit: null });
  expect(said("106", 160)).toBe("106 (160 as a number)");
  expect(said("Positive", 1)).toBe("Positive (1 as a number)");
});

test("a result with no unit has no space after it", () => {
  expect(resultOf({ result_value: "Negative", numeric_value: null, unit: null })).toBe("Negative");
});

test.each([
  [0, 100, "0 to 100"],
  [null, 5.6, "up to 5.6"],
  [0, null, "from 0"],
  [null, null, null],
  [undefined, undefined, null],
])("a range from %s to %s reads %s", (reference_low, reference_high, said) => {
  expect(rangeOf({ reference_low, reference_high } as Parameters<typeof rangeOf>[0])).toBe(said);
});

function on<T>(day: string, look: () => T): T {
  vi.setSystemTime(new Date(`${day}T12:00:00`));
  const seen = look();
  vi.useRealTimers();
  return seen;
}

test("a day names its year only when it is not this year", () => {
  const said = on("2026-06-15", () => ["2026-01-05", "2025-12-31T23:59:00", "Spring 2026", "2026-02-30", null].map((day) => dayInWords(day)));
  expect(said).toEqual(["January 5", "December 31, 2025", "Spring 2026", "2026-02-30", ""]);
});

test("today is the day on the clock, and days are counted back from it", () => {
  expect(on("2026-03-01", today)).toBe("2026-03-01");
  expect(on("2026-03-01", () => [0, 1, 366].map(daysBefore))).toEqual(["2026-03-01", "2026-02-28", "2025-02-28"]);
});

test.each([
  [-2, "2 days ago", "on June 13"],
  [-1, "yesterday", "on June 14"],
  [0, "today", "today"],
  [1, "tomorrow", "tomorrow"],
  [2, "in 2 days", "on Wednesday"],
  [6, "in 6 days", "on Sunday"],
  [7, "in 7 days", "on June 22"],
])("%i days from now reads %s", (away, counted, named) => {
  expect(daysFromNow(away)).toBe(counted);
  expect(on("2026-06-15", () => whenIs(daysBefore(-away), away))).toBe(named);
});

test.each([
  ["2026-01-05", "Jan 5, 2026"],
  ["2026-12-31T00:00:00", "Dec 31, 2026"],
  ["2026-01-05T08:30:15Z", "Jan 5, 2026 08:30"],
  ["2026-01-05 08:30", "Jan 5, 2026 08:30"],
  ["2026-01-05 8:30 PM", "Jan 5, 2026 8:30 PM"],
  ["2026-02-29", "2026-02-29"],
  ["2024-02-29", "Feb 29, 2024"],
  ["last week", "last week"],
])("the date %s is shown as %s", (written, said) => {
  expect(formatDate(written)).toBe(said);
});

test.each([
  ["T00:00:00", 0],
  [" 12:05 AM", 5],
  ["T08:30:00", 510],
  [" 8:30 am", 510],
  [" 12:00 PM", 720],
  [" 8:30 p.m.", 1230],
  ["T23:59", 1439],
  [" 25:00", 0],
  [" 13:00 PM", 0],
  [" 0:30 AM", 0],
  [" 10:75", 0],
])("the time in %s counts as %i minutes into the day", (clock, minutes) => {
  expect(timeOf(`2026-01-05${clock}`)).toBe(Date.UTC(2026, 0, 5) + minutes * 60_000);
});

test("seconds count, and a date that cannot be read has no time", () => {
  expect(timeOf("2026-01-05T00:01:30")).toBe(Date.UTC(2026, 0, 5) + 90_000);
  expect(["2026-13-01", "unknown", "", null].map(timeOf)).toEqual([null, null, null, null]);
});

test("results are put in order by size, whatever way they are written", () => {
  const ordered = ["-3", "−2", "<0.5", "0.5", ">0.5", "0,7", "9", "1,200", "12,000.5", "Negative", "positive"];
  expect(ordered.toReversed().toSorted(compareValues)).toEqual(ordered);
  expect(["≤5", "5", "≥5"].toReversed().toSorted(compareValues)).toEqual(["≤5", "5", "≥5"]);
});

test("items that read the same still get keys of their own", () => {
  expect(keyed(["a", "b", "a"], (text) => text).map(([key]) => key)).toEqual(["0 a", "0 b", "1 a"]);
});

test("large whole numbers get a comma and other text is left alone", () => {
  expect(["999", "1000", "1234567", "12/80", "1000.5"].map(grouped)).toEqual(["999", "1,000", "1,234,567", "12/80", "1000.5"]);
});
