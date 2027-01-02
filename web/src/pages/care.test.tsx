import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { ALEX, fakeApi, openApp, refusal, type Sent } from "../test-app";

afterEach(() => vi.unstubAllGlobals());

const HOME = "GET /api/people/1/home";
const EMPTY = { has_records: true, medicines_now: 0, allergies: 0, folder: null, later_visits: [], left_questions: [], to_do: [], flags: [], changes: [], days: [] };
const FOLDER = {
  visit: { id: 5, title: "Cardiology consult", provider: "Dr. Patel", appointment_date: "2027-03-01", status: "Scheduled", notes: "Bring the log" },
  days_away: 40,
  since: "2026-09-01",
  since_last_visit: false,
  sheets: [
    { id: "medicines", title: "Medicines and allergies", summary: "1 medicine taken now", packed: false, groups: [{ heading: "Taking now", lines: [{ name: "Metformin", detail: "500 mg", date: null, flag: null, note: null }] }] },
    { id: "results", title: "Lab results", summary: "1 result", packed: false, groups: [{ heading: "Newest", lines: [{ name: "LDL", detail: "106 mg/dL", date: "2026-12-01", flag: "High", note: null }] }] },
  ],
  questions: [],
  suggestions: ["Does my LDL need checking again?"],
};
const PACK = "PUT /api/people/1/visits/5/sheets/medicines";
const TABLES = ["lab_results", "wearable_records", "medications", "health_entries"];
const records = (rows: Record<string, unknown[]>) => Object.fromEntries(TABLES.map((table) => [`GET /api/people/1/records/${table}`, rows[table] ?? []]));
const lab = (id: number, lab_date: string, numeric_value: number, flag = "High") => ({ id, test_name: "LDL", lab_date, numeric_value, result_value: null, unit: "mg/dL", flag, reference_low: null, reference_high: null, notes: null });

test("home shows the records, then the visit, what is due and what was flagged before", async () => {
  fakeApi({
    [HOME]: {
      ...EMPTY,
      folder: FOLDER,
      to_do: [{ id: 2, title: "Flu shot", due_date: "2026-01-01", status: "Upcoming", when: "overdue" }],
      flags: [
        { test: "LDL", current: true, flagged: lab(1, "2026-12-01", 106), latest: lab(1, "2026-12-01", 106) },
        { test: "Potassium", current: false, flagged: lab(2, "2026-10-01", 6.2, "Critical"), latest: lab(3, "2026-11-01", 4.7, "Normal") },
      ],
    },
  });
  openApp("#/1/dashboard");
  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("What your records show");
  expect(screen.getByRole("heading", { name: /You see Dr\.\sPatel on March 1/ })).toBeInTheDocument();
  expect(screen.getByText(/Overdue since/)).toHaveClass("is-late");
  const flagged = within(screen.getByRole("region", { name: "Flagged by the lab before" }));
  expect(flagged.getByText("Critical")).toBeInTheDocument();
  expect(flagged.getByText(/Newest: 4.7 mg\/dL, .*, Normal/)).toBeInTheDocument();
  expect(flagged.getByRole("link", { name: "Potassium" })).toHaveAttribute("href", "#/1/results/Potassium");
});

test("a new record starts with what to add, and a record with no visit still shows the rest", async () => {
  let home: object = { ...EMPTY, has_records: false };
  fakeApi({ [HOME]: () => home });
  const { unmount } = openApp("#/1/dashboard");
  expect(await screen.findByRole("heading", { name: "Start Alex Rivera's record" })).toBeInTheDocument();
  unmount();
  home = EMPTY;
  const allergyOnly = openApp("#/1/dashboard");
  expect(await screen.findByText(/No visit is booked/)).toBeInTheDocument();
  allergyOnly.unmount();
  home = { ...EMPTY, days: [{ date: "2026-12-01", items: [{ kind: "result", text: "LDL 106 mg/dL", flag: "High" }] }] };
  openApp("#/1/dashboard");
  expect(await screen.findByText(/No visit is booked/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /1 recorded, one flagged High/ })).toBeInTheDocument();
});

test("a sheet goes into the folder, and comes back out when saving fails", async () => {
  let works = true;
  const packed = { ...FOLDER, sheets: FOLDER.sheets.map((sheet, index) => ({ ...sheet, packed: index === 0 })) };
  const sent = fakeApi({ [HOME]: { ...EMPTY, folder: FOLDER }, [PACK]: () => (works ? packed : refusal(503, "The database is busy.")) });
  openApp("#/1/dashboard");
  const medicines = await screen.findByRole("checkbox", { name: /Medicines and allergies/ });
  await userEvent.click(medicines);
  expect(await screen.findByText("1 of 3 in the folder")).toBeInTheDocument();
  expect(sent.at(-1)?.body).toEqual({ packed: true });
  works = false;
  await userEvent.click(medicines);
  expect(await screen.findByRole("alert")).toHaveTextContent("The folder was not changed. The database is busy.");
  expect(medicines).toBeChecked();
});

test("the demo keeps its folder on this page and asks the server to save nothing", async () => {
  const sent = fakeApi({ "GET /api/health": { status: "ok", demo: true }, [HOME]: { ...EMPTY, folder: FOLDER } });
  openApp("#/1/dashboard");
  await userEvent.click(await screen.findByRole("checkbox", { name: /Lab results/ }));
  expect(screen.getByText("1 of 3 in the folder")).toBeInTheDocument();
  expect(sent.every((call) => call.method === "GET")).toBe(true);
});

test("only what is in the folder will be printed, with the lab's flag", async () => {
  let folder = FOLDER;
  fakeApi({
    "GET /api/people/1/records/appointments": [{ ...FOLDER.visit, appointment_date: "2099-03-01" }],
    "GET /api/people/1/visits/5": () => folder,
    "PUT /api/people/1/visits/5/sheets/results": () => (folder = { ...folder, sheets: folder.sheets.map((sheet) => ({ ...sheet, packed: sheet.id === "results" })) }),
    "POST /api/people/1/visits/5/questions": ({ body }: Sent) => ({ ...folder, questions: [{ id: 9, text: (body as { text: string }).text }] }),
  });
  openApp("#/1/visits");
  await userEvent.click(await screen.findByRole("checkbox", { name: /Lab results/ }));
  const paper = within(screen.getByRole("region", { name: "What will be printed" }));
  expect(await paper.findByText("High")).toBeInTheDocument();
  expect(paper.queryByText("Metformin")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Does my LDL need checking again?" }));
  expect(await paper.findByText("Does my LDL need checking again?")).toBeInTheDocument();
});

test("each row shows the result as written, or the reading, with its unit on the same line", async () => {
  fakeApi({
    [HOME]: EMPTY,
    ...records({
      lab_results: [{ ...lab(1, "2026-01-01", 146), result_value: "", unit: "mg/dL" }],
      wearable_records: [{ id: 1, metric_type: "Steps", value: 9100, unit: "steps", timestamp: "2026-01-01" }],
    }),
  });
  const labs = openApp("#/1/results/LDL");
  expect((await screen.findAllByRole("cell")).map((cell) => cell.textContent)).toContain("146\u00A0mg/dL");
  labs.unmount();
  openApp("#/1/results/Steps");
  expect((await screen.findAllByRole("cell")).map((cell) => cell.textContent)).toContain("9100\u00A0steps");
});

test("the slider moves through time and says what was known then", async () => {
  const labs = [lab(1, "2026-01-01", 146), lab(2, "2026-03-01", 132), lab(3, "2026-05-01", 118), lab(4, "2026-07-01", 106)];
  fakeApi({
    [HOME]: EMPTY,
    ...records({ lab_results: labs, medications: [{ id: 1, name: "Atorvastatin", start_date: "2026-03-05", end_date: null }], health_entries: [{ id: 1, title: "Far away", entry_date: "2026-05-01" }] }),
  });
  openApp("#/1/results/LDL");
  const slider = await screen.findByRole("slider", { name: "Date" });
  expect(screen.getByText(/12 lower than on May 1/)).toHaveTextContent("40 lower than on January 1");
  fireEvent.keyDown(slider, { key: "ArrowLeft" });
  fireEvent.keyDown(slider, { key: "ArrowLeft" });
  expect(await screen.findByText(/14 lower than on January 1/)).toBeInTheDocument();
  expect(screen.getByText("Started Atorvastatin")).toBeInTheDocument();
  expect(screen.queryByText("Far away")).toBeNull();
  fireEvent.change(slider, { target: { value: String(Date.UTC(2026, 3, 10)) } });
  expect(await screen.findByText(/The newest result then was from March 1/)).toBeInTheDocument();
});

test("results that are not plain numbers are shown as written, never compared", async () => {
  fakeApi({ [HOME]: EMPTY, ...records({ lab_results: [lab(1, "2026-01-01", 0.02), { ...lab(2, "2026-03-01", 0.01), result_value: "<0.01" }] }) });
  openApp("#/1/results/LDL");
  expect(await screen.findByText(/It was 0.02 on January 1/)).toBeInTheDocument();
  expect(screen.queryByText(/lower|higher/)).toBeNull();
});

test("a medicine that was stopped is not among those taken", async () => {
  fakeApi({
    ...records({ medications: [{ id: 1, name: "Metformin", status: "Active" }, { id: 2, name: "Ibuprofen", status: "Stopped" }, { id: 3, name: "Magnesium", status: "Unknown" }] }),
    "GET /api/people/1/records/allergies": [{ id: 1, allergen: "Penicillin", reaction: "Rash" }],
  });
  openApp("#/1/medicines");
  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("You take 1 medicine");
  expect(within(screen.getByRole("heading", { name: "Paused or stopped" }).parentElement!).getByText("Ibuprofen")).toBeInTheDocument();
  expect(within(screen.getByRole("heading", { name: "Not clear if still taken" }).parentElement!).getByText("Magnesium")).toBeInTheDocument();
  expect(screen.getByText("Penicillin")).toBeInTheDocument();
});

test("the emergency card opens from any page and leads with calling for help", async () => {
  fakeApi({ "GET /api/people/1/records/medications": [], "GET /api/people/1/emergency-snapshot": () => new Response("# Emergency Snapshot\n\nPenicillin") });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: "Emergency card" }));
  const card = within(document.querySelector("dialog")!);
  expect(card.getByText(/call your local emergency number now/)).toBeInTheDocument();
  expect(await card.findByText("Penicillin")).toBeInTheDocument();
});

test("a to-do that cannot be saved is not shown as done", async () => {
  fakeApi({
    "GET /api/people": [ALEX],
    [HOME]: { ...EMPTY, to_do: [{ id: 2, title: "Flu shot", due_date: "2026-01-01", status: "Upcoming", when: "overdue" }] },
    "PATCH /api/people/1/records/reminders/2": refusal(503, "The database is busy."),
  });
  openApp("#/1/dashboard");
  const box = await screen.findByRole("checkbox", { name: /Flu shot/ });
  await userEvent.click(box);
  expect(await screen.findByRole("alert")).toHaveTextContent("Flu shot was not changed");
  await waitFor(() => expect(box).not.toBeChecked());
});

const packedOnly = (...ids: string[]) => ({ ...FOLDER, sheets: FOLDER.sheets.map((sheet) => ({ ...sheet, packed: ids.includes(sheet.id) })) });

test.each([
  ["both are saved", () => Response.json(packedOnly("medicines")), true],
  ["the first is refused", () => refusal(503, "The database is busy."), false],
])("two quick ticks show what was kept when %s", async (_name, firstAnswer, isFirstKept) => {
  let answerFirst: (response: Response) => void = () => undefined;
  const sent = fakeApi({
    [HOME]: { ...EMPTY, folder: FOLDER },
    [PACK]: () => new Promise<Response>((resolve) => (answerFirst = resolve)),
    "PUT /api/people/1/visits/5/sheets/results": () => packedOnly(...(isFirstKept ? ["medicines"] : []), "results"),
  });
  openApp("#/1/dashboard");
  const medicines = await screen.findByRole("checkbox", { name: /Medicines and allergies/ });
  const results = screen.getByRole("checkbox", { name: /Lab results/ });
  await userEvent.click(medicines);
  await userEvent.click(results);
  expect(medicines).toBeChecked();
  expect(results).toBeChecked();
  await act(async () => answerFirst(firstAnswer()));
  await waitFor(() => expect(sent.filter((call: Sent) => call.method === "PUT")).toHaveLength(2));
  await waitFor(() => expect((medicines as HTMLInputElement).checked).toBe(isFirstKept));
  expect(results).toBeChecked();
});

test("a canceled visit says so instead of saying who is seen", async () => {
  const visit = { ...FOLDER.visit, status: "Canceled" };
  fakeApi({ "GET /api/people/1/records/appointments": [visit], "GET /api/people/1/visits/5": { ...FOLDER, visit } });
  openApp("#/1/visits/5");
  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(/The visit with Dr\.\sPatel on March 1.* was canceled/);
  expect(screen.queryByText(/You see/)).not.toBeInTheDocument();
});

test("home counts what matters and shows each condition with its main measurement", async () => {
  const linked = { name: "High Cholesterol", source: "Cardiologist", mapped: true, headline_table: "lab_results", headline_record: "LDL", records: { lab_results: [lab(1, "2020-01-01", 146), lab(2, "2020-06-01", 106)] } };
  fakeApi({
    [HOME]: { ...EMPTY, medicines_now: 2, allergies: 3, flags: [{ test: "LDL", current: true, flagged: lab(2, "2020-06-01", 106), latest: lab(2, "2020-06-01", 106) }] },
    "GET /api/people/1/condition-records": [linked, { ...linked, name: "Eczema", source: null, headline_table: null, records: {} }],
  });
  openApp("#/1/dashboard");
  const glance = within(await screen.findByRole("region", { name: "At a glance" }));
  expect(glance.getAllByRole("link").map((link) => link.textContent)).toEqual(["2 Medicines taken now", "3 Allergies", "1 Tests the lab flags now", "0 Overdue"]);
  const conditions = within(await screen.findByRole("region", { name: "Conditions" }));
  expect(await conditions.findByRole("link", { name: "High Cholesterol" })).toHaveAttribute("href", "#/1/conditions/High%20Cholesterol");
  expect(conditions.getByText("Named by: Cardiologist. 2 linked records.")).toBeInTheDocument();
  expect(conditions.getByText(/Newest: 106 mg\/dL on June 1, 2020, down from 146 mg\/dL/)).toBeInTheDocument();
  expect(conditions.getByText("No linked records yet.")).toBeInTheDocument();
});

test("a result says what the test is, and the AI is asked only when someone presses the button", async () => {
  const CHAT = "POST /api/people/1/chat";
  let works = false;
  const answer = { text: "LDL was 106 mg/dL.", written_by: "model", left_out: 0, sources: [], problem: null };
  const sent = fakeApi({
    ...records({ lab_results: [lab(1, "2020-01-01", 146)] }),
    [HOME]: EMPTY,
    "GET /api/people/1/measures": [{ name: "LDL", about: "LDL carries cholesterol.", learn: "https://medlineplus.gov/x" }],
    [CHAT]: () => (works ? answer : refusal(503, "The database is busy.")),
  });
  openApp("#/1/results/LDL");
  expect(await screen.findByText(/LDL carries cholesterol\./)).toBeInTheDocument();
  const button = screen.getByRole("button", { name: "Ask the AI what the records say" });
  expect(sent.some((call) => call.path.endsWith("/chat"))).toBe(false);
  await userEvent.click(button);
  expect(await screen.findByText(/No answer was received/)).toBeInTheDocument();
  works = true;
  await userEvent.click(screen.getByRole("button", { name: "Ask the AI what the records say" }));
  expect(await screen.findByText("LDL was 106 mg/dL.")).toBeInTheDocument();
  expect(screen.queryByText(/No answer was received/)).toBeNull();
});

test("the visit shown at the top is not listed a second time", async () => {
  const visit = (id: number, title: string, appointment_date: string) => ({ id, title, provider: null, appointment_date, status: "Scheduled", notes: null });
  const rows = [FOLDER.visit, visit(6, "Eye exam", "2999-01-02")].map((row) => ({ ...row, appointment_date: row.id === 5 ? "2999-01-01" : row.appointment_date }));
  fakeApi({ "GET /api/people/1/records/appointments": rows, "GET /api/people/1/visits/5": { ...FOLDER, visit: rows[0] } });
  openApp("#/1/visits");
  const coming = (await screen.findByRole("heading", { name: "Coming up" })).closest("section") as HTMLElement;
  expect(within(coming).getByText("Eye exam")).toBeInTheDocument();
  expect(within(coming).queryByText("Cardiology consult")).toBeNull();
});

test("a home reading with the same name as a lab test has a page of its own", async () => {
  const glucose = { ...lab(1, "2026-05-01", 104, "Normal"), test_name: "Glucose" };
  const taken = (id: number, timestamp: string, value: number) => ({ id, metric_type: "Glucose", timestamp, value, unit: "mg/dL", source: "Meter" });
  const both = records({ lab_results: [glucose], wearable_records: [taken(1, "2026-06-01T08:00:00", 251), taken(2, "2026-06-02T08:00:00", 198)] });
  fakeApi({ [HOME]: EMPTY, ...both });
  const page = openApp("#/1/results/Glucose");
  expect(await screen.findByText("104")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: /^Glucose, at home/ }));
  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Glucose, at home");
  expect(screen.getAllByText(/198/).length).toBeGreaterThan(1);
  expect(screen.getByRole("heading", { name: "2 readings" })).toBeInTheDocument();
  expect(screen.queryByText(/No flag from the lab/)).toBeNull();
  page.unmount();
  fakeApi({ [HOME]: EMPTY, ...both, "GET /api/people/1/records/lab_results": [] });
  openApp("#/1/results/Glucose%2C%20at%20home");
  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(/^Glucose$/);
});

test("the results page starts with what the lab flagged, the most serious first and then the newest", async () => {
  const named = (id: number, test_name: string, day: string, flag: string | null, more = {}) => ({ ...lab(id, day, 5, flag ?? ""), test_name, flag, ...more });
  const labs = [
    named(1, "Albumin", "2026-06-01", "Normal"),
    named(2, "Calcium", "2026-01-01", "High"),
    named(3, "Iron", "2026-05-01", "Low"),
    named(4, "Potassium", "2025-01-01", "Critical"),
    named(5, "Zinc", "2026-06-01", null, { result_value: "", numeric_value: null }),
  ];
  fakeApi({ [HOME]: EMPTY, ...records({ lab_results: labs }) });
  const page = openApp("#/1/results");
  const list = await screen.findByRole("navigation", { name: "Tests" });
  expect(within(list).getAllByRole("heading").map((title) => title.textContent)).toEqual(["Flagged by the lab", "Other lab results"]);
  expect(within(list).getAllByRole("link").map((link) => link.firstChild?.textContent)).toEqual(["Potassium", "Iron", "Calcium", "Albumin", "Zinc"]);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Potassium");
  expect(screen.queryByText(/No flag from the lab/)).toBeNull();
  page.unmount();
  openApp("#/1/results/Zinc");
  expect(await screen.findByText("No result written")).toBeInTheDocument();
  expect(screen.getByText(/No flag from the lab/)).toBeInTheDocument();
});

test("a moment on the results page shows its note, its range and what else happened", async () => {
  const labs = [{ ...lab(1, "2026-01-01", 146), notes: "Not fasting." }, { ...lab(2, "2026-05-01", 118), reference_low: 0, reference_high: 100 }, { ...lab(3, "2026-06-01", 2), unit: "mmol/L" }, { ...lab(4, "2026-07-01", 117) }];
  fakeApi({ [HOME]: EMPTY, ...records({ lab_results: labs, health_entries: [{ id: 1, title: "Dizzy spell", entry_date: "2026-05-10" }] }) });
  openApp("#/1/results/LDL");
  expect(await screen.findByText("1 is not on the chart, because the date, number or unit does not fit it.")).toBeInTheDocument();
  expect(screen.getByText("Nothing else was recorded within two weeks.")).toBeInTheDocument();
  expect(screen.queryByText(/Note:/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /^May 1/ }));
  expect(screen.getByText("The lab's range, shaded on the chart, was 0 to 100.")).toBeInTheDocument();
  expect(screen.getByText("Dizzy spell")).toBeInTheDocument();
  expect(screen.getByText(/not because one caused the other/)).toBeInTheDocument();
  expect(screen.queryByText("Nothing else was recorded within two weeks.")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /^January 1/ }));
  expect(screen.getByText("Note: Not fasting.")).toBeInTheDocument();
  expect(screen.queryByText(/shaded on the chart/)).toBeNull();
});

test("allergies are listed with what is known, and none recorded is said only when there are none", async () => {
  const allergies = [{ id: 1, allergen: "Penicillin", reaction: "Rash", severity: "Unknown" }, { id: 2, allergen: "Latex", reaction: null, severity: null }];
  const medicines = [
    { id: 1, name: "Metformin", status: "Active", dose: "500 mg", frequency: "twice a day", start_date: "2025-01-02", reason: "Diabetes", notes: "With food." },
    { id: 2, name: "Zinc", status: "", dose: null, end_date: "2999-01-01" },
    { id: 3, name: "Iron", status: "", end_date: "2020-01-01" },
    { id: 4, name: "Warfarin", status: "Paused", dose: "5 mg", start_date: "2020-01-01", end_date: "2020-02-01" },
  ];
  fakeApi({ ...records({ medications: medicines }), "GET /api/people/1/records/allergies": allergies });
  const page = openApp("#/1/medicines");
  const section = await screen.findByRole("region", { name: "Allergies" });
  expect(within(section).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["PenicillinRashEdit", "LatexReaction not recordedEdit"]);
  expect(within(section).queryByText("None recorded.")).toBeNull();
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("You take 2 medicines");
  expect(screen.getByText("500 mg, twice a day")).toBeInTheDocument();
  expect(screen.getByText("Diabetes. Since January 2, 2025")).toBeInTheDocument();
  expect(screen.getByText("Dose not recorded")).toBeInTheDocument();
  expect(screen.getByText("Until January 1, 2999")).toBeInTheDocument();
  const ended = screen.getByRole("heading", { name: "Paused or stopped" }).parentElement!;
  expect(within(ended).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["IronUntil January 1, 2020Edit", "WarfarinPaused, 5 mg, January 1, 2020 to February 1, 2020Edit"]);
  page.unmount();
  fakeApi({ ...records({}), "GET /api/people/1/records/allergies": [] });
  openApp("#/1/medicines");
  expect(await screen.findByText("None recorded.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("No current medicines recorded");
});

test("the counts on Home count only what is flagged now and what is overdue", async () => {
  const flag = (id: number, name: string, current: boolean, flagged: string) => ({ test: name, current, flagged: { id, lab_date: "2026-01-01", flag: flagged }, latest: { id, lab_date: "2026-06-01", flag: current ? flagged : null, result_value: null, numeric_value: 0, unit: "mg/dL" } });
  const task = (id: number, when: string) => ({ id, title: `Task ${id}`, due_date: "2026-01-01", when, days_away: 1 });
  const change = (id: number, difference: number | null, more = {}) => ({ name: `Test ${id}`, first: "1200", first_date: "2025-01-01", latest: "7", latest_date: "2026-01-01", unit: "mg/dL", difference, flag: null, count: 3, ...more });
  const home = {
    ...EMPTY,
    flags: [flag(1, "LDL", true, "High"), flag(2, "Iron", false, "Low"), flag(3, "Zinc", false, "Low")],
    to_do: [task(1, "overdue"), task(2, "later")],
    changes: [change(1, -2.5), change(2, 1200), change(3, 0), change(4, null, { flag: "High" }), change(5, 1), change(6, 1)],
  };
  fakeApi({ [HOME]: home });
  const page = openApp("#/1/dashboard");
  const glance = await screen.findByRole("region", { name: "At a glance" });
  expect(within(glance).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["0 Medicines taken now", "0 Allergies", "1 Tests the lab flags now", "1 Overdue"]);
  const before = screen.getByRole("region", { name: "Flagged by the lab before" });
  expect(within(before).getAllByRole("link").map((link) => link.textContent)).toEqual(["Iron", "Zinc"]);
  expect(before).toHaveTextContent("Newest: 0 mg/dL, June 1, 2026, no flag.");
  const rows = screen.getAllByRole("link", { name: /^Test \d/ }).map((link) => link.querySelector(".by")!.textContent);
  expect(rows).toEqual(["2.5 lower3 results", "1,200 higher3 results", "No change3 results", "High", "1 higher3 results", "1 higher3 results"]);
  expect(screen.queryByRole("link", { name: "All results" })).toBeNull();
  page.unmount();
  fakeApi({ [HOME]: { ...home, changes: [...home.changes, change(7, 1)] } });
  openApp("#/1/dashboard");
  expect(await screen.findByRole("link", { name: "All results" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /^Test 7/ })).toBeNull();
});
