import { expect, test } from "vitest";
import { happenedBy, storyOf, worstLast, type Kept } from "./timeline";

const TODAY = "2026-12-31";
const NOTHING: Kept = { entries: [], visits: [], labs: [], medicines: [] };
const note = (id: number, entry_date: string, severity: number | string | null = null) => ({ id, title: `Note ${id}`, entry_date, severity, note: null });
const lab = (id: number, lab_date: string, flag: string | null) => ({ id, test_name: "Potassium", lab_date, result_value: "", numeric_value: 6.2, unit: "mmol/L", flag });
const visit = (id: number, appointment_date: string, status: string) => ({ id, title: "Checkup", provider: "Dr. Lee", appointment_date, status });

test("notes, visits, results and medicines of one month are told together, in order", () => {
  const story = storyOf(TODAY, {
    entries: [note(1, "2026-12-13", 7)],
    visits: [visit(1, "2026-12-10", "Completed"), visit(2, "2026-10-10", "Missed")],
    labs: [lab(1, "2026-12-11", "Critical")],
    medicines: [{ id: 1, name: "Lisinopril", dose: "10 mg", start_date: "2026-10-05", end_date: "2026-12-20", status: "Completed" }],
  });
  expect(story?.stretches.map(({ label, events }) => [label, events.map((event) => `${event.day} ${event.title}${event.detail && `, ${event.detail}`}`)])).toEqual([
    ["October 2026", ["2026-10-05 Started Lisinopril, 10 mg", "2026-10-10 Checkup, Dr. Lee, Missed"]],
    ["December 2026", ["2026-12-10 Checkup, Dr. Lee", "2026-12-11 Potassium, 6.2 mmol/L", "2026-12-13 Note 1", "2026-12-20 Last day of Lisinopril"]],
  ]);
  expect(story?.stretches.map(({ medicines }) => medicines.length)).toEqual([1, 1]);
  expect(story?.said).toMatch(/: 1 note, 2 visits, 1 lab result, 1 medicine\.$/);
  expect(story?.domain).toEqual([Date.UTC(2026, 9, 1), Date.UTC(2027, 0, 1)]);
});

test("a visit that was canceled, or anything still ahead, did not happen", () => {
  const { events, undated } = happenedBy(TODAY, { ...NOTHING, entries: [note(1, TODAY), note(2, "2027-01-01")], visits: [visit(1, "2026-10-10", "Canceled"), visit(2, "2026-10-10", "scheduled")] });
  expect(events.map((event) => event.key)).toEqual(["visit 2", "note 1"]);
  expect(events[0]?.detail).toBe("Dr. Lee");
  expect(undated).toBe(0);
});

test("a record with no readable date is counted, not placed", () => {
  const kept = { ...NOTHING, entries: [note(1, "last spring")], medicines: [{ id: 1, name: "Magnesium", start_date: null, end_date: null }] };
  expect(happenedBy(TODAY, kept)).toEqual({ events: [], undated: 2 });
  expect(storyOf(TODAY, kept)).toBeNull();
});

test.each([
  ["2026-01-15", "January 2026", 12],
  ["2025-01-15", "January 2025", 12],
  ["2024-12-15", "Oct to Dec 2024", 12],
  ["2021-01-15", "Jan to Mar 2021", 12],
  ["2020-12-15", "2020", 12],
])("from %s the first part of the timeline is %s", (day, label) => {
  const story = storyOf(TODAY, { ...NOTHING, entries: [note(1, day), note(2, TODAY)] });
  expect(story?.stretches[0]?.label).toBe(label);
  expect(story?.stretches).toHaveLength(2);
});

test("a medicine belongs to a part of the timeline only while it was recorded", () => {
  const medicine = (id: number, start_date: string, end_date: string | null) => ({ id, name: `Medicine ${id}`, start_date, end_date, status: "Active" });
  const story = storyOf(TODAY, { ...NOTHING, entries: [note(1, "2026-10-15"), note(2, "2026-11-15")], medicines: [medicine(1, "2026-09-01", "2026-10-31"), medicine(2, "2026-11-01", null), medicine(3, "2027-02-01", null)] });
  const during = Object.fromEntries(story!.stretches.map(({ label, medicines }) => [label, medicines.map((span) => span.name)]));
  expect(during).toMatchObject({ "October 2026": ["Medicine 1"], "November 2026": ["Medicine 2"] });
  expect(story?.spans.map((span) => span.name)).toEqual(["Medicine 1", "Medicine 2"]);
});

test("a medicine whose last day is the first of a month belongs to that month", () => {
  const story = storyOf(TODAY, { ...NOTHING, medicines: [{ id: 1, name: "Lisinopril", start_date: "2026-10-05", end_date: "2026-11-01", status: "Completed" }] });
  expect(story?.stretches.map(({ label, medicines }) => [label, medicines.length])).toEqual([["October 2026", 1], ["November 2026", 1]]);
});

test("a medicine started today is on the timeline", () => {
  const story = storyOf(TODAY, { ...NOTHING, medicines: [{ id: 1, name: "Lisinopril", start_date: TODAY, end_date: null }] });
  expect(story?.spans).toHaveLength(1);
});

test("the most serious flag is drawn last, so nothing covers it", () => {
  const { events } = happenedBy(TODAY, { ...NOTHING, labs: [lab(1, "2026-12-11", "Critical"), lab(2, "2026-12-12", "Normal"), lab(3, "2026-12-13", "High"), lab(4, "2026-12-14", null)] });
  expect(worstLast(events).map(([day]) => day)).toEqual(["2026-12-14", "2026-12-12", "2026-12-13", "2026-12-11"]);
});

test.each([[1, 1], [10, 10], [0, null], [11, null], ["bad", null]])("a severity of %s is read as %s", (written, read) => {
  expect(happenedBy(TODAY, { ...NOTHING, entries: [note(1, TODAY, written)] }).events[0]?.severity).toBe(read);
});
