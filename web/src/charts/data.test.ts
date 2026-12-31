import { expect, test } from "vitest";
import {
  bySeries,
  firstLatest,
  flagHistory,
  headlinePoints,
  latestDay,
  medicationSpans,
  missingNumbers,
  monthlyCounts,
  numberOf,
  rangePeriod,
  seriesWithRange,
  severityPoints,
  testsOf,
  trendPoints,
  uncharted,
  undatedCount,
  valueRanges,
} from "./data";

const lab = (id: number, date: string | null, value: number | string | null, extra = {}) => ({ id, test_name: "LDL", lab_date: date, numeric_value: value, unit: "mg/dL", ...extra });

test("tied dates are ordered by row id, whatever order the rows arrive in", () => {
  const points = trendPoints({ lab_results: [lab(9, "2026-01-01", 2, { flag: "High" }), lab(3, "2026-01-01", 1)] });
  expect(points.map((point) => point.value)).toEqual([1, 2]);
  const [summary] = firstLatest(points);
  expect([summary!.first.flag, summary!.latest.flag, summary!.change]).toEqual(["", "High", 1]);
});

test("missing and text numbers are never read as zero, and zero is a reading", () => {
  for (const value of ["trace", null, "", "  ", "<0.01", "0x10", "Infinity"]) expect(numberOf(value)).toBeNull();
  const rows = [lab(1, "2026-01-01", "trace"), lab(2, "2026-01-02", null), lab(3, "2026-01-03", ""), lab(4, "2026-01-04", 0), lab(5, "2026-01-05", "7.5")];
  expect(trendPoints({ lab_results: rows }).map((point) => point.value)).toEqual([0, 7.5]);
  expect(missingNumbers("lab_results", rows)).toBe(3);
});

test("odd dates are left out of charts and counted, and offsets never move the day", () => {
  const records = { lab_results: [lab(1, "last spring", 1), lab(2, "2026-02-30", 2), lab(3, null, 3), lab(4, "2026-01-01T00:30:00+14:00", 4)] };
  expect(trendPoints(records).map((point) => new Date(point.time).toISOString())).toEqual(["2026-01-01T00:30:00.000Z"]);
  expect(undatedCount(records)).toBe(3);
  expect(latestDay(records)).toBe("2026-01-01");
  expect(flagHistory(records)).toHaveLength(1);
});

test("mixed units are separated and give no change", () => {
  const points = trendPoints({ lab_results: [lab(1, "2026-01-01", 232, { unit: "lb" }), lab(2, "2026-02-01", 93, { unit: "kg" }), lab(3, "2026-03-01", 90, { unit: null })] });
  expect(bySeries(points).map((series) => series[0]!.unit)).toEqual(["", "kg", "lb"]);
  expect(firstLatest(points)[0]).toMatchObject({ unit: "Mixed units", change: null, results: 3 });
});

test("only labs carry flags, and no flag stays empty", () => {
  const marks = flagHistory({
    lab_results: [lab(1, "2026-01-02", 1, { flag: "Unknown" }), lab(2, "2026-01-03", 1, { flag: "  " })],
    wearable_records: [{ id: 1, metric_type: "Weight", timestamp: "2026-01-01T08:00:00Z", value: 1, flag: "High" }],
  });
  expect(marks.map((mark) => mark.flag)).toEqual(["", "Unknown", ""]);
});

test("months are counted by record type", () => {
  const counts = monthlyCounts({ lab_results: [lab(1, "2026-01-02", null), lab(2, "2026-01-30", 1)], medications: [{ start_date: "2026-03-01" }, { start_date: "soon" }] });
  expect(counts).toEqual([
    { month: "2026-01", type: "Lab results", count: 2 },
    { month: "2026-03", type: "Medications", count: 1 },
  ]);
});

test("the range period widens until a period holds two readings", () => {
  const quarterly = trendPoints({ lab_results: [lab(1, "2026-01-05", 10), lab(2, "2026-02-05", 13)] });
  expect(rangePeriod(quarterly)).toBe("quarter");
  expect(valueRanges(quarterly, "quarter")).toEqual([{ start: Date.UTC(2026, 0, 1), minimum: 10, maximum: 13, average: 11.5 }]);
  const lone = trendPoints({ lab_results: [lab(1, "2024-01-05", 10), lab(2, "2026-02-05", 13)] });
  expect(rangePeriod(lone)).toBeNull();
  expect(seriesWithRange(lone)).toEqual([]);
});

test("an open medication is never given an end date", () => {
  const spans = medicationSpans(
    [
      { name: "Open", start_date: "2026-01-01", end_date: null, status: "Stopped" },
      { name: "Vague", start_date: "2026-02-01", end_date: "when better" },
      { name: "Backwards", start_date: "2026-03-01", end_date: "2026-01-01" },
      { name: "Undated", start_date: null },
    ],
    "2026-06-01",
  );
  expect(spans.map((span) => [span.name, span.openEnded, span.endLabel])).toEqual([
    ["Open", true, "No end date recorded"],
    ["Vague", true, "End date could not be read: when better"],
    ["Backwards", false, "Jan 1, 2026"],
  ]);
  expect(spans[0]!.end).toBe(Date.UTC(2026, 5, 1));
  expect(spans[2]!.end).toBe(spans[2]!.start);
});

test("severity keeps whole numbers from 1 to 10 and counts the rest", () => {
  const rows = [3, "8", 0, 11, "bad", 2.5, null].map((severity) => ({ entry_date: "2026-01-01", severity }));
  expect(severityPoints(rows).map((entry) => entry.severity)).toEqual([3, 8]);
  expect(uncharted(rows)).toBe(4);
});

test("the headline series matches its name regardless of case and punctuation", () => {
  const records = { lab_results: [lab(1, "2026-01-01", 1, { test_name: " ldl  cholesterol " }), lab(2, "2026-01-01", 2)] };
  expect(headlinePoints({ headline_table: "lab_results", headline_record: "LDL-Cholesterol", records }).map((point) => point.value)).toEqual([1]);
  expect(headlinePoints({ records })).toEqual([]);
});

test("two pressures written for one day are never mixed into one", () => {
  const row = (id: number, side: string, value: number, timestamp: string) => ({ id, metric_type: `Blood Pressure ${side}`, value, unit: "mmHg", timestamp });
  const rows = [
    row(6, "Diastolic", 84, "2026-12-29"),
    row(5, "Systolic", 131, "2026-12-29"),
    row(4, "Diastolic", 76, "2026-12-28"),
    row(3, "Systolic", 118, "2026-12-28"),
    row(2, "Diastolic", 95, "2026-12-28"),
    row(1, "Systolic", 150, "2026-12-28"),
  ];
  const shown = Object.fromEntries(testsOf([], rows).map((item) => [item.name, item.readings.map((reading) => reading.text).toSorted()]));
  expect(shown).toEqual({ "Blood pressure": ["131/84"], "Blood Pressure Systolic": ["118", "150"], "Blood Pressure Diastolic": ["76", "95"] });
});
