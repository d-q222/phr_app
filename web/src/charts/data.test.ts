import { expect, test } from "vitest";
import {
  bySeries,
  changeWords,
  countWords,
  firstLatest,
  flagHistory,
  flagWords,
  happeningsNear,
  headlinePoints,
  latestDay,
  medicationSpans,
  missingNumbers,
  monthlyCounts,
  numberOf,
  rangePeriod,
  seriesWithRange,
  severityPoints,
  severityWords,
  spanWords,
  spreadWords,
  testsOf,
  trendPoints,
  trendWords,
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
  const dated = ["2026-02-01", "2026-03-01", "2026-01-01"].map((entry_date) => ({ entry_date, severity: 5 }));
  expect(severityPoints(dated).map((entry) => entry.date)).toEqual(["2026-01-01", "2026-02-01", "2026-03-01"]);
});

test("the newest result is the one with the latest date, whatever order it was typed in", () => {
  const [found] = testsOf([lab(1, "2026-03-01", 106), lab(2, "2026-01-01", 140), lab(3, null, 99)], []);
  expect([found?.latestDate, found?.latestText]).toEqual(["2026-03-01", expect.stringContaining("106")]);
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
  expect(testsOf([], rows).find((item) => item.name === "Blood pressure")?.readings.map((reading) => [reading.value, reading.lower])).toEqual([[131, 84]]);
  expect(shown).toEqual({ "Blood pressure": ["131/84"], "Blood Pressure Systolic": ["118", "150"], "Blood Pressure Diastolic": ["76", "95"] });
});

test("each chart says in words what it shows, and never that a result is fine", () => {
  const trend = (...rows: ReturnType<typeof lab>[]) => trendWords(trendPoints({ lab_results: rows }));
  const old = lab(1, "2020-01-05", 146);
  expect(trend(old, lab(2, "2020-06-01", 106, { reference_high: 100, flag: "High" }))).toBe(
    "Newest: 106 mg/dL on June 1, 2020, down from 146 mg/dL on January 5, 2020. Above the range recorded with it, up to 100. The source flagged it High.",
  );
  expect(trend(old, lab(2, "2020-06-01", 146, { reference_low: 150 }))).toBe("Newest: 146 mg/dL on June 1, 2020, the same as on January 5, 2020. Below the range recorded with it, from 150.");
  expect(trend(lab(1, "2020-01-05", 100, { reference_low: 50, reference_high: 100, flag: "Normal" }))).toBe("Newest: 100 mg/dL on January 5, 2020. Inside the range recorded with it, 50 to 100.");
  expect(flagWords(flagHistory({ lab_results: [old] }))).toContain("not the same as every result being fine");
  expect(flagWords(flagHistory({ lab_results: [lab(3, "2020-01-01", 1, { flag: "Critical" }), old] }))).toBe("The source flagged 1 of 2 records. The newest is LDL, Critical, on January 1, 2020.");
  expect(countWords(monthlyCounts({ lab_results: [old, lab(2, "2020-01-06", 1), lab(3, "2020-02-01", 1)] }))).toBe("3 records in all, and never more than 2 in one month.");
  const points = trendPoints({ lab_results: [old, lab(2, "2020-01-06", 100), lab(3, "2020-02-01", 99)] });
  expect(spreadWords(valueRanges(points, "month"), "month")).toBe("The widest spread in one month was from 100 to 146, in Jan 2020.");
  expect(spreadWords(valueRanges(points.slice(2), "month"), "month")).toBe("The readings did not change within any month.");
  const note = (entry_date: string, severity: number) => ({ id: 1, title: "Headache", entry_date, severity });
  expect(severityWords(severityPoints([note("2020-01-01", 8), note("2020-02-01", 3)]))).toBe("Newest: Headache, 3 of 10, on February 1, 2020. The highest was 8, on January 1, 2020.");
  expect(severityWords(severityPoints([note("2020-01-01", 3), note("2020-02-01", 3)]))).toContain("None was rated higher.");
  expect(spanWords(medicationSpans([{ name: "A", start_date: "2020-01-01" }, { name: "B", start_date: "2020-01-01", end_date: "2020-02-01" }], "2020-03-01"))).toBe("2 medicines recorded. 1 has no end date.");
});

test("one test written in two ways keeps one name, the newest, in every chart", () => {
  const rows = [lab(1, "2026-01-01", 120, { test_name: "ldl", flag: "High" }), lab(2, "2026-02-01", 110), lab(3, "2026-01-15", 115, { test_name: "Ldl" })];
  expect(new Set(trendPoints({ lab_results: rows }).map((point) => point.record))).toEqual(new Set(["LDL"]));
  expect(new Set(flagHistory({ lab_results: rows }).map((mark) => mark.record))).toEqual(new Set(["LDL"]));
  expect(firstLatest(trendPoints({ lab_results: rows }))).toMatchObject([{ change: -10, results: 3 }]);
});

test("a result is compared with the one before it and with the first, and each only once", () => {
  const readings = testsOf([lab(1, "2026-01-01", 120), lab(2, "2026-02-01", 110), lab(3, "2026-03-01", 115)], [])[0]!.readings;
  expect(readings.map((_, index) => changeWords(readings, index))).toEqual(["The first result in the record.", "10 lower than on January 1, 2026.", "5 higher than on February 1, 2026. 5 lower than on January 1, 2026."]);
  expect(changeWords(readings.slice(0, 1), 0)).toBe("The only result in the record.");
});

test("a result exactly at an end of its range is inside it", () => {
  const said = (value: number) => trendWords(trendPoints({ lab_results: [lab(1, "2026-01-01", value, { reference_low: 50, reference_high: 100 })] }));
  for (const [value, place] of [[49, "Below"], [50, "Inside"], [100, "Inside"], [101, "Above"]] as const) expect(said(value)).toContain(`${place} the range recorded with it, 50 to 100.`);
});

test("what happened near a result is told oldest first, from two weeks before to two weeks after", () => {
  const medicines = [{ name: "Zinc", start_date: "2026-01-15", end_date: "2026-01-29" }, { name: "Iron", start_date: "2025-12-31", end_date: "2026-01-30" }];
  const notes = [{ title: "Dizzy", entry_date: "2026-01-15" }, { title: "Cough", entry_date: "2026-01-01" }];
  expect(happeningsNear(medicines, notes, Date.UTC(2026, 0, 15)).map((item) => item.text)).toEqual(["Cough", "Dizzy", "Started Zinc", "Last day of Zinc"]);
});

test("the widest spread is the one named, and the highest severity only when it is higher", () => {
  const month = (start: string, minimum: number, maximum: number) => ({ start: Date.parse(start), minimum, maximum, average: minimum });
  expect(spreadWords([month("2026-01-01", 100, 110), month("2026-02-01", 20, 60), month("2026-03-01", 90, 120)], "month")).toBe("The widest spread in one month was from 20 to 60, in Feb 2026.");
  const note = (id: number, severity: number) => ({ id, title: "Cough", entry_date: `2026-01-0${id}`, severity });
  const said = (...levels: number[]) => severityWords(severityPoints(levels.map((level, index) => note(index + 1, level))));
  expect(said(4, 8, 5)).toContain("The highest was 8, on January 2, 2026.");
  expect(said(3, 5, 5)).toContain("None was rated higher.");
  expect(said(5)).toBe("Newest: Cough, 5 of 10, on January 1, 2026.");
});
