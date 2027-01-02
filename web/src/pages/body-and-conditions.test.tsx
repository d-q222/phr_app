import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RecordType } from "../api/client";
import { readShapes } from "../body/model";
import { ALEX, ANSWER, fakeApi, openApp, refusal, type Sent } from "../test-app";

const scene = vi.hoisted(() => ({ create: vi.fn() }));
vi.mock("../body/scene", () => ({ createScene: scene.create }));

afterEach(() => vi.unstubAllGlobals());
beforeEach(() => void scene.create.mockReset());

const HOME = "GET /api/people/1/home";
const LINKED = "GET /api/people/1/condition-records";
const EMPTY = { has_records: true, medicines_now: 0, allergies: 0, folder: null, later_visits: [], left_questions: [], to_do: [], flags: [], changes: [], days: [] };
const lab = (id: number, test_name: string, lab_date: string, numeric_value: number | null, unit = "mg/dL", more = {}) => ({ id, test_name, lab_date, numeric_value, result_value: null, unit, flag: "", reference_low: null, reference_high: null, notes: null, ...more });
const type = (table: RecordType["table"], singular: string, first: string): RecordType => ({ table, title: `Every ${singular}`, singular, order_by: first, newest_first: true, fields: [{ name: first, label: first, kind: "text", options: [], required: true, starts_today: false }] });
const TYPES = [type("medications", "medication", "name"), type("conditions", "condition", "condition_name"), type("health_entries", "note", "title")];
const tables = (rows: Record<string, unknown[]>) => Object.fromEntries(["lab_results", "wearable_records", "medications", "health_entries"].map((table) => [`GET /api/people/1/records/${table}`, rows[table] ?? []]));
const counts = (section: HTMLElement) => Object.fromEntries([...section.querySelectorAll("dt")].map((label) => [label.textContent, label.nextElementSibling?.textContent]));
const cells = (table: HTMLElement) => within(table).getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent));
const sectionOf = (name: string) => screen.getByRole("heading", { name }).closest<HTMLElement>("section, details")!;

test("a result is explained by the words for that test, and the menu shows where you are", async () => {
  const labs = ["2026-01-01", "2026-03-01", "2026-05-01"].map((day, index) => lab(index + 1, "LDL", day, 140 - index));
  const about = (kind: string, name: string, words: string) => ({ kind, name, about: words, learn: null });
  const measures = [about("reading", "LDL", "Words about a home reading."), about("lab", "Iron", "Words about iron."), about("lab", "LDL", "LDL carries cholesterol.")];
  fakeApi({ [HOME]: EMPTY, ...tables({ lab_results: labs }), "GET /api/people/1/measures": measures });
  const page = openApp("#/1/results");
  expect(await screen.findByText("LDL carries cholesterol.")).toBeInTheDocument();
  expect(screen.queryByText(/Words about/)).toBeNull();
  expect(screen.queryByText(/Learn more at MedlinePlus/)).toBeNull();
  expect([...screen.getByLabelText("Test").querySelectorAll("optgroup")].map((group) => group.label)).toEqual(["Other lab results"]);
  expect(screen.queryByText(/Drag the slider|not on the chart|dates are close/)).toBeNull();
  page.unmount();
  const strep = lab(5, "Strep", "2026-07-01", null, "", { result_value: "Positive" });
  const steps = { id: 1, metric_type: "Steps", value: 9100, unit: "steps", timestamp: "2026-06-01" };
  fakeApi({ [HOME]: EMPTY, ...tables({ lab_results: [...labs, lab(4, "LDL", "2026-07-01", 120), strep], wearable_records: [steps] }) });
  openApp("#/1/results/LDL");
  expect(await screen.findByText("Drag the slider to move through time.")).toBeInTheDocument();
  const marked = () => within(screen.getByRole("navigation", { name: "Tests" })).getAllByRole("link").filter((link) => link.hasAttribute("aria-current")).map((link) => link.textContent);
  expect(marked()).toEqual(["LDL120 mg/dL"]);
  expect(screen.getByRole("button", { name: "Add a lab result" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Search and edit all lab results" })).toHaveAttribute("href", "#/1/lab_results");
  await userEvent.selectOptions(screen.getByLabelText("Test"), "Steps");
  expect(await screen.findByRole("button", { name: "Add a reading" })).toBeInTheDocument();
  expect(marked()).toEqual(["Steps9,100 steps"]);
  expect(screen.getByRole("link", { name: "Search and edit all readings" })).toHaveAttribute("href", "#/1/wearable_records");
  expect(screen.queryByRole("heading", { name: "Around that time" })).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText("Test"), "Strep");
  expect(await screen.findByRole("heading", { level: 1, name: "Strep" })).toBeInTheDocument();
  expect(screen.queryByText(/not on the chart/)).toBeNull();
});

test("a condition compares the first and latest result only when the unit is the same", async () => {
  const labs = [
    lab(1, "LDL", "2026-01-01", 120), lab(2, "LDL", "2026-02-01", 120), lab(3, "Zinc", "2026-01-01", 1), lab(4, "Zinc", "2026-02-01", 3, "mg/dL", { flag: "High" }),
    lab(5, "Iron", "2026-01-01", 5, "mg"), lab(6, "Iron", "2026-02-01", 6, "g"), lab(7, "TSH", "2026-02-01", null, "mU/L", { result_value: "<0.01" }),
  ];
  const medications = [{ id: 1, name: "Atorvastatin", start_date: "2026-01-05", status: "Active" }, { id: 2, name: "Zinc pills", start_date: null, status: "Active" }];
  fakeApi({ "GET /api/record-types": TYPES, [LINKED]: [{ name: "High Cholesterol", mapped: true, headline_table: "lab_results", headline_record: "LDL", records: { lab_results: labs, medications, wearable_records: [] } }], "GET /api/people/1/records/conditions": [] });
  openApp("#/1/conditions");
  await screen.findByRole("heading", { name: "First and latest" });
  expect(screen.getByRole("heading", { name: "Every condition recorded" })).toBeInTheDocument();
  expect(counts(sectionOf("High Cholesterol"))).toEqual({ "Linked records": "9", "Source-flagged results": "1", "Medications recorded": "2", "Most recent record": "Feb 1, 2026" });
  expect(cells(within(sectionOf("First and latest")).getByRole("table"))).toEqual([
    ["Iron", "Mixed units", "5 mg", "Not flagged", "6 g", "Not flagged", "Not compared", "2"],
    ["LDL", "mg/dL", "120", "Not flagged", "120", "Not flagged", "0", "2"],
    ["Zinc", "mg/dL", "1", "Not flagged", "3", "High", "+2", "2"],
  ]);
  expect(screen.getByText("Not on the timeline: 1 medication record with no readable start date.")).toBeInTheDocument();
  expect(screen.getByText(/^Timing only\./)).toBeInTheDocument();
  const linked = sectionOf("Linked records");
  expect([...linked.querySelectorAll("h3")].map((title) => title.textContent)).toEqual(["Lab results", "Medications"]);
  expect(cells(within(linked).getAllByRole("table")[0]!).map((row) => row.slice(1, 3))).toEqual([["LDL", "120"], ["LDL", "120"], ["Zinc", "1"], ["Zinc", "3"], ["Iron", "5"], ["Iron", "6"], ["TSH", "<0.01"]]);
});

test("each measurement of a condition can be added to the chart and taken off again", async () => {
  const labs = [1, 2, 3].flatMap((day) => [lab(day, "LDL", `2026-01-0${day}`, 120 + day), lab(10 + day, "Zinc", `2026-01-0${day}`, day)]);
  const note = { id: 1, title: "Chest pain", entry_date: "2026-01-01", severity: 7 };
  const condition = { name: "High Cholesterol", mapped: true, headline_table: "lab_results", headline_record: "LDL", records: { lab_results: labs, health_entries: [note] } };
  fakeApi({ "GET /api/record-types": TYPES, [LINKED]: [condition], "GET /api/people/1/records/conditions": [] });
  openApp("#/1/conditions");
  await screen.findByRole("heading", { name: "Measurement trends" });
  const charted = () => within(sectionOf("Measurement trends")).queryAllByRole("img").map((chart) => /Line chart of (\w+)/.exec(chart.getAttribute("aria-label")!)?.[1]);
  const tick = (name: string) => userEvent.click(screen.getByRole("checkbox", { name }));
  expect(charted()).toEqual(["LDL"]);
  expect(screen.queryByText(/Pick at least one|Timing only|Not on the timeline|Not charted/)).toBeNull();
  await tick("Zinc");
  expect(charted()).toEqual(["LDL", "Zinc"]);
  await tick("LDL");
  expect(charted()).toEqual(["Zinc"]);
  await tick("Zinc");
  expect(charted()).toEqual([]);
  expect(screen.getByText("Pick at least one to chart.")).toBeInTheDocument();
  const spread = () => within(sectionOf("Variability")).getByRole("img", { hidden: true }).getAttribute("aria-label");
  expect(spread()).toContain("LDL");
  await userEvent.selectOptions(screen.getByLabelText("Spread of"), "Zinc (mg/dL)");
  expect(spread()).toContain("Zinc");
});

test("the health timeline adds and lists notes, not another kind of record", async () => {
  fakeApi({ "GET /api/record-types": TYPES, ...tables({ health_entries: [{ id: 1, title: "Dizzy spell" }], medications: [{ id: 1, name: "Zinc" }] }), "GET /api/people/1/records/appointments": [] });
  openApp("#/1/health_entries");
  expect(await screen.findByRole("button", { name: "Edit Dizzy spell" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Add note" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Edit Zinc" })).toBeNull();
});

test("home draws a condition from the unit measured last", async () => {
  const both = (older: string, newer: string) => ({ lab_results: [lab(1, "LDL", "2020-01-01", 9, older), lab(2, "LDL", "2020-06-01", 3, newer)] });
  const condition = { source: null, mapped: true, headline_table: "lab_results", headline_record: "LDL" };
  fakeApi({ [HOME]: EMPTY, [LINKED]: [{ ...condition, name: "First", records: both("mg/dL", "mmol/L") }, { ...condition, name: "Second", records: both("mmol/L", "mg/dL") }] });
  openApp("#/1/dashboard");
  const glance = within(await screen.findByRole("region", { name: "Conditions" }));
  const cardOf = async (name: string) => (await glance.findByRole("heading", { name })).closest("li")!;
  expect(await cardOf("First")).toHaveTextContent("3 mmol/L");
  expect(await cardOf("Second")).toHaveTextContent("3 mg/dL");
});

test("home counts as overdue only what is overdue", async () => {
  const to_do = ["ahead", "overdue", "undated"].map((when, id) => ({ id, title: when, due_date: "2026-01-01", status: "Upcoming", when }));
  fakeApi({ [HOME]: { ...EMPTY, to_do } });
  openApp("#/1/dashboard");
  expect(await screen.findByRole("link", { name: "1 Overdue" })).toHaveAttribute("href", "#/1/reminders");
});

test("home opens on the newest day, and a square shows what was recorded on its day", async () => {
  const days = [
    { date: "2020-01-02", items: [{ kind: "note", text: "Dizzy spell", flag: null }] },
    { date: "2020-01-05", items: [{ kind: "result", text: "LDL 106", flag: "High" }, { kind: "result", text: "Iron 9", flag: null }, { kind: "visit", text: "Checkup", flag: null }] },
  ];
  fakeApi({ [HOME]: { ...EMPTY, days } });
  openApp("#/1/dashboard");
  const region = within(await screen.findByRole("region", { name: "Days with something recorded" }));
  const listed = () => region.getAllByRole("listitem").map((item) => item.textContent);
  expect(listed()).toEqual(["Lab resultsLDL 106High, Iron 9", "VisitCheckup"]);
  const first = region.getByRole("button", { name: "January 2, 2020, 1 recorded" });
  expect(first.querySelectorAll("path")).toHaveLength(4);
  await userEvent.click(first);
  expect(listed()).toEqual(["NoteDizzy spell"]);
  expect(region.getByRole("heading", { level: 3 })).toHaveTextContent("Thursday, January 2, 2020");
});

const part = (id: string, name: string, records: number, systems: string[] = []) => ({ id, name, about: `About the ${id}.`, learn: "https://medlineplus.gov/", systems, related_systems: [], records, latest_date: null, flagged: null });
const MAP = { systems: [], parts: [part("heart", "Heart", 2), part("liver", "Liver", 0)] };
const SYSTEMS = {
  systems: [{ id: "cardiovascular", name: "Heart and vessels" }, { id: "musculoskeletal", name: "Bones and muscles" }],
  parts: [part("heart", "Heart", 2, ["cardiovascular"]), part("bones", "Bones", 1, ["musculoskeletal"]), part("muscles", "Muscles", 9, ["musculoskeletal"])],
};
const CONCERN = { id: "a", urgency: "visit", title: "High LDL", seen: "Seen.", why: "Because.", ask: "What about it?", asked: false, parts: ["heart"], learn: "https://medlineplus.gov/", records: [] };
const record = (source_table: string, record_id: number, more = {}) => ({ source_table, record_id, name: "LDL", date: "2026-03-01", value: null, numeric_value: null, unit: null, flag: null, reference_range: null, note: null, relevance: "organ_function_marker", flagged: null, ...more });

test("a body part counts its flags, and shows each value with its unit", async () => {
  const labs = [
    record("lab_results", 1, { value: "130", numeric_value: 130, unit: "mg/dL", flag: "High", flagged: "current" }),
    record("lab_results", 2, { value: "150", numeric_value: 150, unit: "mg/dL", flag: "High", flagged: "historical", date: "2026-01-01" }),
    record("lab_results", 3, { value: "160", numeric_value: 160, unit: "mg/dL", flag: "High", flagged: "historical", date: "2025-01-01" }),
    record("lab_results", 4, { value: "", unit: "mg/dL", date: "2024-01-01" }),
    record("lab_results", 5, { unit: "mg/dL", date: "2023-01-01" }),
  ];
  fakeApi({ "GET /api/people/1/body-map": MAP, "GET /api/people/1/body-map/heart": { status: "Needs review", reason: "From the records.", latest_date: "2026-03-01", records: labs } });
  openApp("#/1/body-map/heart");
  await screen.findByRole("heading", { name: "Labs" });
  expect(counts(sectionOf("Needs review"))).toEqual({ Records: "5", "Flagged now": "1", "Flagged earlier": "2", Newest: "Mar 1, 2026" });
  expect(cells(within(sectionOf("Labs")).getByRole("table")).map((row) => row[2])).toEqual(["130 mg/dL", "150 mg/dL", "160 mg/dL", "Not recorded", "Not recorded"]);
  expect(screen.getByRole("img", { name: /Line chart of LDL, mg\/dL: 3 readings/ })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Symptom severity" })).toBeNull();
});

test("a symptom severity is charted, and one that cannot be is counted instead of passed over", async () => {
  const area = (value: string) => ({ status: "Recorded", reason: "From the records.", latest_date: null, records: [record("health_entries", 1, { name: "Chest pain", value })] });
  let value = "7";
  fakeApi({ "GET /api/people/1/body-map": MAP, "GET /api/people/1/body-map/heart": () => area(value) });
  const page = openApp("#/1/body-map/heart");
  await screen.findByRole("heading", { name: "Symptom severity" });
  expect(screen.queryByText(/^Not charted/)).toBeNull();
  page.unmount();
  value = "40";
  openApp("#/1/body-map/heart");
  expect(await screen.findByText(/^Not charted: 1 with a severity/)).toBeInTheDocument();
});

test("the map points at something to raise, or offers the AI, only where there is something", async () => {
  fakeApi({ [HOME]: EMPTY, "GET /api/people/1/body-map": MAP, "GET /api/people/1/concerns": [CONCERN] });
  const page = openApp("#/1/dashboard");
  expect(await screen.findByText("Something to raise")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /^Heart2 records/ }));
  expect(screen.getByRole("button", { name: "Ask the AI what the records say" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "All parts" }));
  await userEvent.click(screen.getByRole("button", { name: "liver" }));
  expect(screen.getByText("Nothing is recorded for this part yet.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Ask the AI what the records say" })).toBeNull();
  page.unmount();
  fakeApi({ [HOME]: EMPTY, "GET /api/people/1/body-map": MAP });
  openApp("#/1/dashboard");
  await screen.findByText("Has records");
  expect(screen.queryByText("Something to raise")).toBeNull();
});

test("a picked system is marked, explained when it is one part, and lists the fullest part first", async () => {
  fakeApi({ [HOME]: EMPTY, "GET /api/people/1/body-map": SYSTEMS });
  openApp("#/1/body-map");
  const systems = within(await screen.findByRole("group", { name: "Show one system" }));
  const picked = () => systems.getAllByRole("button", { pressed: true }).map((button) => button.textContent);
  expect(picked()).toEqual(["Whole body"]);
  expect(screen.queryByText(/Nothing recorded for/)).toBeNull();
  await userEvent.click(systems.getByRole("button", { name: "Heart and vessels" }));
  expect(picked()).toEqual(["Heart and vessels"]);
  expect(screen.getByText("About the heart.")).toBeInTheDocument();
  await userEvent.click(systems.getByRole("button", { name: "Bones and muscles" }));
  expect(screen.queryByText(/^About the/)).toBeNull();
  expect([...document.querySelectorAll(".part-list strong")].map((name) => name.textContent)).toEqual(["Muscles", "Bones"]);
});

function withPictures() {
  vi.stubGlobal("WebGL2RenderingContext", vi.fn());
  vi.stubGlobal("matchMedia", () => new EventTarget());
}

test.each([
  ["Female", "reproductive_female"],
  ["Male", "reproductive_male"],
  [" female", "reproductive_female"],
  ["F", "reproductive_female"],
  ["m", "reproductive_male"],
  ["Intersex", "reproductive_organs"],
  [null, "reproductive_organs"],
])("the body drawn for someone whose sex is kept as %s has the organs that fit, and says when it is ready", async (sex, organs) => {
  withPictures();
  let finish = () => {};
  const show = vi.fn((_view: { reproductive: string }) => new Promise<void>((resolve) => (finish = resolve)));
  scene.create.mockReturnValue({ show, recolor: () => {}, dispose: () => {} });
  fakeApi({ "GET /api/people": [{ ...ALEX, sex }], "GET /api/people/1/body-map": MAP, [HOME]: EMPTY });
  openApp("#/1/body-map");
  await waitFor(() => expect(show).toHaveBeenCalled());
  expect(show.mock.calls[0]?.[0].reproductive).toBe(organs);
  expect(screen.getByText("Drawing the body")).toBeInTheDocument();
  await act(async () => finish());
  expect(screen.queryByText("Drawing the body")).toBeNull();
});

test("pointing at the body names the part, and what is picked decides which layer is drawn", async () => {
  withPictures();
  const show = vi.fn((_view: { layers: Set<string> }) => Promise.resolve());
  scene.create.mockReturnValue({ show, recolor: () => {}, dispose: () => {} });
  fakeApi({ [HOME]: EMPTY, "GET /api/people/1/body-map": SYSTEMS });
  openApp("#/1/dashboard");
  await waitFor(() => expect(scene.create).toHaveBeenCalled());
  const { onHover, onPick } = scene.create.mock.calls[0]![1] as { onHover: (at: object | null) => void; onPick: (part: string) => void };
  const named = () => document.querySelector(".stage-hover")?.textContent;
  const layers = () => [...show.mock.lastCall![0].layers];
  act(() => onHover({ part: "bones", x: 1, y: 1 }));
  expect(named()).toBe("Bones");
  act(() => onHover(null));
  expect(named()).toBeUndefined();
  act(() => onPick("bones"));
  expect(screen.getByRole("heading", { name: "Bones" })).toBeInTheDocument();
  expect(layers()).toEqual(["bones"]);
  act(() => onPick("heart"));
  expect(layers()).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Heart and vessels" }));
  expect(layers()).toEqual(["vessels"]);
});

test("when the body cannot be drawn in depth, a flat one takes its place", async () => {
  withPictures();
  scene.create.mockImplementation(() => {
    throw new Error("No graphics");
  });
  fakeApi({ "GET /api/people/1/body-map": MAP, [HOME]: EMPTY });
  openApp("#/1/body-map");
  expect(await screen.findByRole("button", { name: "Heart, 2 records" })).toBeInTheDocument();
  expect(screen.queryByText("Drawing the body")).toBeNull();
});

test("a shape of the body is drawn in its own place", () => {
  const head = new TextEncoder().encode(JSON.stringify([{ name: "one", at: [1000, 2000, 3000], span: 0, points: 3, corners: 0, wide: false }]).padEnd(100));
  const file = new Uint8Array(4 + head.length + 8);
  new DataView(file.buffer).setUint32(0, head.length, true);
  file.set(head, 4);
  expect([...readShapes(file.buffer)[0]!.positions]).toEqual([1, 3, -2]);
});

test("a health report offers dates and a way on only where they help, and keeps every line whole", async () => {
  const lines = [
    { name: "LDL", detail: "106 mg/dL", date: null, flag: null, note: "40 lower than the first." },
    { name: null, detail: "Two results are flagged.", date: null, flag: null, note: null },
  ];
  fakeApi({ "POST /api/people/1/insights": { groups: [{ heading: "Newest", lines }], warning: null, disclaimer: "Not a diagnosis.", ai: null } });
  openApp("#/1/insights");
  const report = within(await screen.findByRole("region", { name: "Report" }));
  const choose = (name: string) => userEvent.click(screen.getByRole("checkbox", { name }));
  const offered = () => [report.queryByLabelText("Dates") !== null, report.queryByRole("link")?.getAttribute("href")];
  expect((await report.findAllByRole("listitem")).map((item) => item.textContent)).toEqual(["LDL106 mg/dL40 lower than the first.", "Two results are flagged."]);
  expect(report.queryByRole("status")).toBeNull();
  expect(offered()).toEqual([true, undefined]);
  for (const [name, hasDates, page] of [["Lab results", true, "results"], ["Medicines", false, "medicines"], ["Symptoms", true, "health_entries"], ["Activity and sleep", true, "results"], ["Weight", true, "results"], ["Next visit", false, "visits"], ["To do", false, "reminders"]] as const) {
    await choose(name);
    expect([name, ...offered()]).toEqual([name, hasDates, `#/1/${page}`]);
    await choose(name);
  }
  await choose("Medicines");
  await choose("To do");
  expect(offered()).toEqual([false, undefined]);
});

test("an AI report that fails says so, and can be asked for again", async () => {
  let works = false;
  const answer = ({ body }: Sent) => ((body as { use_ai: boolean }).use_ai && !works ? refusal(503, "The database is busy.") : { groups: [], warning: null, disclaimer: "Not a diagnosis.", ai: ANSWER });
  fakeApi({ "POST /api/people/1/insights": answer });
  openApp("#/1/insights");
  await screen.findByText("Nothing is recorded for this.");
  expect(screen.queryByRole("alert")).toBeNull();
  const button = screen.getByRole("button", { name: "Make an AI report" });
  await userEvent.click(button);
  expect(await screen.findByRole("alert")).toHaveTextContent("The report could not be made. The database is busy.");
  works = true;
  await userEvent.click(button);
  expect(await screen.findByText(ANSWER.text)).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(button).toBeEnabled();
});

test("one test written two ways is one line of change, and opens first when it is the main one", async () => {
  const labs = [lab(1, "ldl", "2026-01-01", 120), lab(2, "LDL", "2026-02-01", 110), lab(3, "Albumin", "2026-02-01", 4)];
  const condition = (rows: unknown[]) => ({ "GET /api/record-types": TYPES, [LINKED]: [{ name: "High Cholesterol", mapped: true, headline_table: "lab_results", headline_record: "LDL", records: { lab_results: rows } }], "GET /api/people/1/records/conditions": [] });
  const charted = () => within(sectionOf("Measurement trends")).queryAllByRole("img").map((chart) => /Line chart of (\w+)/.exec(chart.getAttribute("aria-label")!)?.[1]);
  fakeApi(condition(labs));
  const page = openApp("#/1/conditions");
  await screen.findByRole("heading", { name: "First and latest" });
  const rows = cells(within(sectionOf("First and latest")).getByRole("table"));
  expect(rows.map((row) => [row[0], row[2], row[4], row[6]])).toEqual([["Albumin", "4", "4", "0"], ["LDL", "120", "110", "-10"]]);
  expect(charted()).toEqual(["LDL"]);
  page.unmount();
  fakeApi(condition([labs[0], labs[2]]));
  openApp("#/1/conditions");
  await screen.findByRole("heading", { name: "First and latest" });
  expect(charted()).toEqual(["ldl"]);
});

test("everything that can be pressed or filled in has a name a screen reader can say", async () => {
  const labs = [1, 2, 3, 4].map((day) => lab(day, "LDL", `2026-01-0${day}`, 100 + day, "mg/dL", { flag: "High" }));
  fakeApi({ [HOME]: EMPTY, ...tables({ lab_results: labs }) });
  const controls = ["button", "link", "textbox", "searchbox", "combobox", "checkbox", "slider", "img", "dialog"] as const;
  const page = openApp("#/1/results/LDL");
  await screen.findByRole("slider");
  for (const control of controls) for (const element of screen.queryAllByRole(control)) expect(element).toHaveAccessibleName();
  page.unmount();
  openApp("#/family");
  await userEvent.click(await screen.findByRole("button", { name: "Add a profile" }));
  for (const control of controls) for (const element of screen.queryAllByRole(control)) expect(element).toHaveAccessibleName();
});
