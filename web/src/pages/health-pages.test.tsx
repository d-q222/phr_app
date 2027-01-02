import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import type { RecordType } from "../api/client";
import { fakeApi, openApp, refusal } from "../test-app";

afterEach(() => vi.unstubAllGlobals());

const field = (name: string, kind: "text" | "date" | "number") => ({ name, label: name, kind, options: [], required: name === "title_name", starts_today: false });
const type = (table: RecordType["table"], title: string, first: string): RecordType => ({
  table,
  title,
  singular: "record",
  order_by: first,
  newest_first: true,
  fields: [{ ...field(first, "text"), required: true }],
});
const TYPES = [type("lab_results", "Labs", "test_name"), type("wearable_records", "Wearables", "metric_type"), type("conditions", "Tracked conditions", "condition_name")];
const NOTES_TYPE = type("health_entries", "Health timeline", "title");
const START = { "GET /api/record-types": TYPES };

const LABS = [
  { id: 2, test_name: "LDL", lab_date: "2026-03-01", numeric_value: 120, unit: "mg/dL", flag: "High", reference_low: 0, reference_high: 100 },
  { id: 1, test_name: "LDL", lab_date: "2026-01-01", numeric_value: 140, unit: "mg/dL", flag: null },
  { id: 3, test_name: "LDL", lab_date: "2026-04-01", numeric_value: null, unit: "mg/dL", flag: null },
];

test("labs chart the numbers, keep the source's flag and mention what is not charted", async () => {
  fakeApi({ ...START, "GET /api/people/1/records/lab_results": LABS });
  openApp("#/1/lab_results");
  const chart = await screen.findByRole("img", { name: /Line chart of LDL, mg\/dL: 2 readings/ });
  expect(chart.querySelector('[data-shape="up"]')).not.toBeNull();
  const places = [...chart.querySelectorAll<SVGElement>("[data-say]")];
  expect(places).toHaveLength(2);
  places.forEach((mark, index) => (mark.getBoundingClientRect = () => new DOMRect(index * 100, 0, 10, 10)));
  for (const [at, mark] of [[2, places[0]], [90, places[1]]] as const) {
    fireEvent.pointerMove(chart, { clientX: at, clientY: 60 });
    expect(screen.getByText(mark!.dataset.say!)).toBeInTheDocument();
  }
  expect(screen.getByText(/Not charted: 1 lab record has no Numeric value/)).toBeInTheDocument();
});

test("a chart opens on a test whose newest result is flagged", async () => {
  const result = (id: number, test_name: string, lab_date: string, flag: string) => ({ id, test_name, lab_date, flag, numeric_value: 5, result_value: "5" });
  const labs = [result(1, "Albumin", "2026-03-01", "Normal"), result(2, "Albumin", "2026-01-01", "High"), result(3, "LDL", "2026-02-01", "High")];
  fakeApi({ ...START, "GET /api/people/1/records/lab_results": labs });
  openApp("#/1/lab_results");
  expect(await screen.findByLabelText("Chart")).toHaveValue("LDL");
});

test("averages follow the readings, and say what they leave out", async () => {
  const weight = { metric_type: "Weight", latest: 79, unit: "kg", latest_timestamp: "2026-03-01", average: 79.5, minimum: 79, maximum: 80, count: 2, left_out: 1 };
  fakeApi({ ...START, "GET /api/people/1/records/wearable_records": [], "GET /api/people/1/reading-summary": [weight] });
  openApp("#/1/wearable_records");
  await userEvent.click(await screen.findByText("Average and range of each reading"));
  expect(screen.getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["Weight", "79 kg", "Mar 1, 2026", "79.5", "79 to 80", "2"]);
  expect(screen.getByText("Weight: 1 reading with a different or missing unit is left out.")).toBeInTheDocument();
});

test("wearables with nothing to chart show no chart", async () => {
  fakeApi({ ...START, "GET /api/people/1/records/wearable_records": [{ id: 1, metric_type: "Steps", value: null, timestamp: "2026-01-01" }] });
  openApp("#/1/wearable_records");
  expect(await screen.findByText("Steps")).toBeInTheDocument();
  expect(screen.queryByRole("img")).toBeNull();
});

const KEPT = {
  "GET /api/record-types": [...TYPES, NOTES_TYPE],
  "GET /api/people/1/records/health_entries": [
    { id: 1, title: "Chest pain", entry_date: "2020-03-13", severity: 7, note: "Called the clinic." },
    { id: 2, title: "Annual labs ordered", entry_date: "2020-01-02", severity: null, note: null },
  ],
  "GET /api/people/1/records/appointments": [{ id: 1, title: "Urgent visit", provider: "Dr. Lee", appointment_date: "2020-03-13", status: "Completed", notes: "Sent home." }],
  "GET /api/people/1/records/lab_results": [
    { id: 1, test_name: "Albumin", lab_date: "2020-03-13", numeric_value: 4, unit: "g/dL", flag: "Normal" },
    { id: 2, test_name: "Potassium", lab_date: "2020-03-13", numeric_value: 6.2, unit: "mmol/L", flag: "Critical" },
  ],
  "GET /api/people/1/records/medications": [
    { id: 1, name: "Lisinopril", start_date: "2020-01-05", end_date: "2020-03-20", status: "Completed" },
    { id: 2, name: "Cetirizine", start_date: "2020-02-05", end_date: "2020-03-25", status: "Paused" },
    { id: 3, name: "Magnesium", start_date: null, end_date: null, status: "Unknown" },
  ],
};

test("each lab result is one short row: test, result, flag, range, date", async () => {
  const sent = fakeApi({
    "GET /api/record-types": TYPES,
    "GET /api/people/1/records/lab_results": [
      { id: 1, test_name: "LDL", lab_date: "2026-03-01", result_value: "106", numeric_value: 106, unit: "mg/dL", flag: "High", reference_low: 0, reference_high: 100, notes: "Fasting." },
      { id: 2, test_name: "Iron", lab_date: "2026-02-01", result_value: null, numeric_value: 9, unit: "ug/dL", flag: null, reference_low: null, reference_high: null },
      { id: 3, test_name: "TSH", lab_date: "2026-01-01", result_value: "", numeric_value: null, unit: "mg/dL", flag: null, reference_low: null, reference_high: 4 },
    ],
  });
  openApp("#/1/lab_results");
  await screen.findByRole("button", { name: /^Edit LDL/ });
  const table = screen.getAllByRole("table").at(-1)!;
  const cells = () => within(table).getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("cell").slice(0, 6).map((cell) => cell.textContent?.replace("\u00A0", " ")));
  expect(cells()).toEqual([
    ["LDL", "106 mg/dL", "High", "0 to 100", "Mar 1, 2026", "Fasting."],
    ["Iron", "9 ug/dL", "Not recorded", "Not recorded", "Feb 1, 2026", "Not recorded"],
    ["TSH", "Not recorded", "Not recorded", "up to 4", "Jan 1, 2026", "Not recorded"],
  ]);
  await userEvent.click(within(table).getByRole("button", { name: "Result" }));
  expect(cells().map(([name]) => name)).toEqual(["Iron", "LDL", "TSH"]);
  await userEvent.click(screen.getByRole("button", { name: /^Edit Iron/ }));
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(sent.every((call) => call.method === "GET")).toBe(true);
});

test("the timeline tells one month at a time: notes, visits, results with their flag, and medicines", async () => {
  fakeApi(KEPT);
  openApp("#/1/health_entries");
  const told = within(await screen.findByRole("region", { name: "What happened when" }));
  expect(told.getByRole("heading", { level: 2, name: "March 2020" })).toBeInTheDocument();
  expect(told.getAllByRole("heading", { level: 3 }).map((day) => day.textContent)).toEqual(["March 25, 2020 Wednesday", "March 20, 2020 Friday", "March 13, 2020 Friday"]);
  expect(told.getByText("Medicines on record then: Lisinopril, Cetirizine (paused).")).toBeInTheDocument();
  expect(told.getByText("Severity 7 of 10")).toBeInTheDocument();
  expect(told.getByText("Called the clinic.")).toBeInTheDocument();
  expect(told.getByText("Dr. Lee")).toBeInTheDocument();
  expect(told.getAllByRole("link").map((link) => link.textContent)).toEqual(["Potassium", "Albumin"]);
  expect(told.getByText("Critical")).toBeInTheDocument();
  expect(told.queryByText("Normal")).toBeNull();
  expect(screen.getByText(/1 record has no date that can be read and is not on the timeline/)).toBeInTheDocument();
});

test("the timeline moves with the arrow keys and a touch, and stops at its ends", async () => {
  fakeApi(KEPT);
  openApp("#/1/health_entries");
  const slider = await screen.findByRole("slider", { name: "Time" });
  const shown = () => slider.getAttribute("aria-valuetext");
  fireEvent.keyDown(slider, { key: "ArrowRight" });
  expect(shown()).toBe("March 2020");
  fireEvent.keyDown(slider, { key: "ArrowLeft" });
  expect(shown()).toBe("February 2020");
  fireEvent.keyDown(slider, { key: "ArrowDown" });
  fireEvent.keyDown(slider, { key: "ArrowDown" });
  expect(shown()).toBe("January 2020");
  expect(screen.getByText("Annual labs ordered", { selector: "strong" })).toBeInTheDocument();
  const labs = screen.getByText("Annual labs ordered", { selector: "strong" }).closest("li")!;
  expect(labs).toHaveTextContent(/^Annual labs ordered$/);
  expect(labs.querySelectorAll("span, p")).toHaveLength(0);
  fireEvent.keyDown(slider, { key: "ArrowUp" });
  expect(shown()).toBe("February 2020");
  const picture = screen.getByRole("img", { name: /^Timeline\. From/ });
  fireEvent.keyDown(slider, { key: "a" });
  expect(shown()).toBe("February 2020");
  picture.getBoundingClientRect = () => new DOMRect(200, 0, 600, 300);
  fireEvent.pointerDown(picture, { clientX: 790 });
  expect(shown()).toBe("March 2020");
  fireEvent.pointerDown(picture, { clientX: 500 });
  expect(shown()).toBe("February 2020");
  fireEvent.pointerDown(picture, { clientX: 220 });
  expect(shown()).toBe("January 2020");
  fireEvent.change(slider, { target: { value: String(Date.UTC(2020, 2, 10)) } });
  expect(shown()).toBe("March 2020");
});

test("a month with no medicine on record does not mention any", async () => {
  fakeApi({ ...KEPT, "GET /api/people/1/records/medications": [] });
  openApp("#/1/health_entries");
  expect(await screen.findByRole("heading", { level: 2, name: "March 2020" })).toBeInTheDocument();
  expect(screen.queryByText(/Medicines on record then/)).toBeNull();
});

test("a timeline that fails to load never reads as empty, and one with nothing draws nothing", async () => {
  const empty = Object.fromEntries(["health_entries", "appointments", "lab_results", "medications"].map((table) => [`GET /api/people/1/records/${table}`, []]));
  fakeApi({ ...KEPT, ...empty });
  const first = openApp("#/1/health_entries");
  expect(await screen.findByRole("heading", { name: "Every note" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "What happened when" })).toBeNull();
  first.unmount();
  fakeApi({ ...KEPT, "GET /api/people/1/records/medications": refusal(503, "Busy.") });
  openApp("#/1/health_entries");
  expect(await screen.findByText(/the timeline.*Busy\./i)).toBeInTheDocument();
});

test("each kind of reading says its newest value and its change, and lab results stay out", async () => {
  const measure = (kind: "lab" | "reading", name: string, latest: string, said: string, points: [string, number][]) => ({
    id: name, kind, name, unit: "", latest, date: points.at(-1)![0], flag: null, low: null, high: null, place: null, direction: null, said, about: null, learn: null, parts: [],
    points: points.map(([date, value]) => ({ date, value, text: String(value), flag: null })),
  });
  fakeApi({
    ...START,
    "GET /api/people/1/records/wearable_records": [{ id: 1, metric_type: "Steps", value: 9100, timestamp: "2026-12-31" }],
    "GET /api/people/1/reading-summary": [],
    "GET /api/people/1/measures": [
      measure("lab", "LDL", "106 mg/dL", "Lower than 146.", [["2026-12-01", 106]]),
      measure("reading", "Weight", "80 kg", "This is the only reading so far.", [["2024-01-05", 80]]),
      { ...measure("reading", "Glucose", "96 mg/dL", "About the same.", [["2025-01-05", 95], ["2025-01-05", 96]]), about: "Glucose is a sugar." },
      measure("reading", "Steps", "9100 steps", "Higher than 5200 on September 7, 2026.", [["2026-09-07", 5200], ["2026-12-31", 9100]]),
    ],
  });
  openApp("#/1/wearable_records");
  const readings = within(await screen.findByRole("region", { name: "Each reading over time" }));
  expect(readings.getAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")])).toEqual([["Steps", "#/1/results/Steps%2C%20at%20home"], ["Glucose", "#/1/results/Glucose%2C%20at%20home"], ["Weight", "#/1/results/Weight%2C%20at%20home"]]);
  expect(readings.getByText("9100 steps")).toBeInTheDocument();
  expect(readings.getByText("Higher than 5200 on September 7, 2026.")).toBeInTheDocument();
  expect(readings.getAllByRole("img")).toHaveLength(1);
  expect(readings.getByText("Newest January 5, 2024")).toBeInTheDocument();
  expect(readings.getByText("Newest January 5, 2025")).toBeInTheDocument();
  expect(readings.getByText("Glucose is a sugar.")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Average and range of each reading" })).toBeNull();
});

test("an overview of readings that fails to load never reads as none", async () => {
  fakeApi({ ...START, "GET /api/people/1/records/wearable_records": [], "GET /api/people/1/reading-summary": [], "GET /api/people/1/measures": refusal(503, "Busy.") });
  openApp("#/1/wearable_records");
  expect(await screen.findByText(/overview of these readings/i)).toHaveTextContent("Busy.");
});

test("a condition opens on its main measurement, whatever comes first by name", async () => {
  conditionsApi([{ ...HYPERLIPID, records: { lab_results: [...LABS, { ...LABS[0], id: 9, test_name: "Albumin" }] } }]);
  openApp("#/1/conditions");
  expect(await screen.findByRole("checkbox", { name: "LDL" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "Albumin" })).not.toBeChecked();
});

const CONDITIONS = "GET /api/people/1/condition-records";
const HYPERLIPID = { name: "High Cholesterol", mapped: true, headline_table: "lab_results", headline_record: "LDL", records: { lab_results: LABS.map((row) => ({ ...row, test_name: "LDL" })) } };
const conditionsApi = (answer: unknown) => fakeApi({ ...START, [CONDITIONS]: answer, "GET /api/people/1/records/conditions": [] });

test("a condition shows its sections and switching changes them", async () => {
  conditionsApi([HYPERLIPID, { name: "Rare thing", mapped: false, records: {} }, { name: "Gout", mapped: true, records: {} }]);
  openApp("#/1/conditions");
  expect(await screen.findByRole("radio", { name: "High Cholesterol" })).toBeChecked();
  for (const name of ["Measurement trends", "First and latest", "Source-flag history", "How often recorded", "Linked records"]) {
    expect(screen.getByRole("heading", { name })).toBeInTheDocument();
  }
  expect(screen.queryByRole("heading", { name: "Recorded symptom severity" })).toBeNull();
  expect(screen.getByText("-20")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("radio", { name: "Rare thing" }));
  expect(screen.getByText(/knows no records commonly kept/)).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Linked records" })).toBeNull();
  await userEvent.click(screen.getByRole("radio", { name: "Gout" }));
  expect(screen.getByText(/are recorded yet/)).toBeInTheDocument();
  expect(screen.queryByText(/knows no records/)).toBeNull();
  expect(screen.getByRole("img", { name: /Small line chart for High Cholesterol/ })).toBeInTheDocument();
});

test("a condition shows only the sections it has records for", async () => {
  const note = { id: 1, title: "Chest pain", entry_date: "2026-01-01", severity: 7 };
  conditionsApi([
    { name: "Gout", mapped: true, records: {} },
    { name: "Angina", mapped: true, records: { health_entries: [note] } },
    { name: "Asthma", mapped: true, records: { health_entries: [{ ...note, severity: 40 }] } },
  ]);
  openApp("#/1/conditions");
  const sections = async (name: string) => {
    await userEvent.click(await screen.findByRole("radio", { name }));
    return screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent).slice(1, -1);
  };
  expect(await sections("Gout")).toEqual([]);
  expect(await sections("Angina")).toEqual(["Recorded symptom severity", "Source-flag history", "How often recorded", "Linked records"]);
  expect(await sections("Asthma")).toEqual(["Recorded symptom severity", "Source-flag history", "How often recorded", "Linked records"]);
  expect(screen.getByText(/Not charted: 1 with a severity/)).toBeInTheDocument();
});

test("conditions that fail to load never read as none", async () => {
  conditionsApi(refusal(503, "Busy."));
  openApp("#/1/conditions");
  expect(await screen.findByText(/Records for tracked conditions could not be loaded. This does not mean there are none/)).toBeInTheDocument();
});

const YEAR = new Date().getFullYear();
const PARTS = {
  "GET /api/people/1/body-map": {
    systems: [],
    parts: [
      { id: "liver", name: "Liver", about: "It cleans the blood.", learn: "https://medlineplus.gov/liverdiseases.html", systems: [], related_systems: [], records: 0, latest_date: null, flagged: null },
      { id: "lungs", name: "Lungs", about: "", learn: "", systems: [], related_systems: [], records: 9, latest_date: `${YEAR}-01-01`, flagged: "earlier" },
      { id: "heart", name: "Heart", about: "", learn: "", systems: [], related_systems: [], records: 2, latest_date: `${YEAR}-03-01`, flagged: "now" },
    ],
  },
};
const record = (id: number, date: string, flagged: string | null) => ({
  source_table: "lab_results",
  record_id: id,
  name: "LDL",
  date,
  value: "130",
  numeric_value: 130,
  unit: "mg/dL",
  flag: flagged && "High",
  reference_range: null,
  note: null,
  relevance: "organ_function_marker",
  flagged,
});

test("the body map works from the keyboard and says which flags are earlier", async () => {
  fakeApi({
    ...PARTS,
    "GET /api/people/1/body-map/heart": { status: "Needs review", reason: "From the server.", latest_date: "2026-03-01", records: [record(2, "2026-03-01", "current"), record(1, "2026-01-01", "historical")] },
    "GET /api/people/1/body-map/liver": { status: "No data", reason: "No relevant records are available.", latest_date: null, records: [] },
  });
  openApp("#/1/body-map");
  const heart = await screen.findByRole("button", { name: "Heart, 2 records, flagged by the lab now" });
  expect(screen.getAllByRole("listitem").filter((item) => item.closest(".part-list")).map((item) => item.textContent)).toEqual([
    "Heart2 records, newest March 1Flagged by the lab now",
    "Lungs9 records, newest January 1Flagged earlier",
  ]);
  expect(screen.getByText(/Nothing recorded for/)).toHaveTextContent("Nothing recorded for liver.");
  heart.focus();
  await userEvent.keyboard("{Enter}");
  expect(heart).toHaveAttribute("aria-pressed", "true");
  expect(await screen.findByRole("heading", { name: "Needs review" })).toBeInTheDocument();
  expect(screen.getByText("From the server.")).toBeInTheDocument();
  const labs = within(screen.getByRole("heading", { name: "Labs" }).closest("section")!);
  expect(labs.getByText("Flagged in the latest result")).toBeInTheDocument();
  expect(labs.getByText("Flagged earlier")).toBeInTheDocument();
  screen.getByRole("button", { name: "Liver, nothing recorded" }).focus();
  await userEvent.keyboard(" ");
  expect(await screen.findByText(/No records found for this body area/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "All parts" }));
  expect(screen.getByRole("heading", { name: "Where the records are" })).toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("button", { name: "liver" })).toHaveFocus());
});

test("a body area that fails to load never reads as none", async () => {
  fakeApi({ ...PARTS, "GET /api/people/1/body-map/heart": refusal(503, "Busy.") });
  openApp("#/1/body-map");
  await userEvent.click(await screen.findByRole("button", { name: /^Heart2/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Records for Heart could not be loaded. This does not mean there are none.");
  expect(screen.queryByText(/No records found/)).toBeNull();
});

const HABIT = {
  id: "sleep",
  title: "Sleep",
  amount: "7 hours or more a day",
  text: "Going to bed at the same time helps.",
  ages: "ages 18 to 60",
  links: [{ title: "Healthy sleep", url: "https://medlineplus.gov/healthysleep.html" }],
  ideas: ["Turn screens off 30 minutes before bed"],
  readings: [{ name: "Sleep", latest: "6.1 h", date: "2026-03-01", said: "It was 7 h before." }],
};

test("advice shows the person's own reading beside it, and a step can go on the to-do list", async () => {
  const sent = fakeApi({ ...START, "GET /api/people/1/healthy-living": { knows_age: true, habits: [HABIT] }, "POST /api/people/1/records/reminders": { id: 9 } });
  openApp("#/1/healthy");
  const sleep = within(await screen.findByRole("region", { name: "Sleep" }));
  expect(sleep.getByText("7 hours or more a day")).toBeInTheDocument();
  expect(sleep.getByRole("link", { name: "Sleep in the records" })).toHaveAttribute("href", "#/1/results/Sleep");
  expect(sleep.getByText(/6.1 h on March 1, 2026. It was 7 h before./)).toBeInTheDocument();
  await userEvent.click(sleep.getByRole("button", { name: /Turn screens off/ }));
  expect(await sleep.findByText("On the to-do list for next week")).toBeInTheDocument();
  const nextWeek = new Date();
  nextWeek.setDate(nextWeek.getDate() + 7);
  const due_date = nextWeek.toLocaleDateString("sv");
  expect(sent.find((call) => call.method === "POST")?.body).toMatchObject({ title: "Turn screens off 30 minutes before bed", status: "Upcoming", due_date });
});

test("a step that could not be saved says so", async () => {
  fakeApi({ ...START, "GET /api/people/1/healthy-living": { knows_age: true, habits: [HABIT] }, "POST /api/people/1/records/reminders": refusal(500, "The disk is full.") });
  openApp("#/1/healthy");
  await userEvent.click(await screen.findByRole("button", { name: /Turn screens off/ }));
  expect(await screen.findByText(/was not added. The disk is full./)).toBeInTheDocument();
  expect(screen.queryByText("On the to-do list for next week")).toBeNull();
});

test("without a birth date the page asks for one and still shows who to call", async () => {
  fakeApi({ ...START, "GET /api/people/1/healthy-living": { knows_age: false, habits: [] } });
  openApp("#/1/healthy");
  expect(await screen.findByRole("link", { name: "Add a birth date" })).toHaveAttribute("href", "#/family");
  expect(screen.getByRole("link", { name: "988" })).toHaveAttribute("href", "tel:988");
});
