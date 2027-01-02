import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import type { RecordType } from "../api/client";
import { ALEX, fakeApi, openApp, refusal, type Sent } from "../test-app";

afterEach(() => vi.unstubAllGlobals());

const HOME = "GET /api/people/1/home";
const EMPTY = { has_records: true, medicines_now: 0, allergies: 0, folder: null, later_visits: [], left_questions: [], to_do: [], flags: [], changes: [], days: [] };
const task = (id: number, when: string, more = {}) => ({ id, title: `Task ${id}`, due_date: "2024-01-05", status: "Upcoming", when, ...more });
const field = (name: string, label: string, kind: "text" | "date" | "choice", options: string[] = []) => ({ name, label, kind, options, required: false, starts_today: false });
const REMINDERS: RecordType = { table: "reminders", title: "Reminders", singular: "reminder", order_by: "due_date", newest_first: false, fields: [field("title", "Reminder", "text"), field("due_date", "Due date", "date"), field("status", "Reminder status", "choice", ["Upcoming", "Completed"])] };
const VISIT = { id: 5, title: "Cardiology consult", provider: "Dr. Patel", location: "Main clinic", appointment_date: "2999-03-01", status: "Scheduled", notes: null as string | null };
const FOLDER = { visit: VISIT, days_away: 40, since: "2026-09-01", since_last_visit: false, sheets: [], questions: [] as object[], suggestions: [] };

test("the to-do list shows four, says how many more there are, and how each is due", async () => {
  const items = [task(1, "overdue"), task(2, "ahead"), task(3, "undated", { due_date: "after Easter" }), task(4, "ahead"), task(5, "ahead"), task(6, "ahead")];
  fakeApi({ [HOME]: { ...EMPTY, to_do: items } });
  const page = openApp("#/1/dashboard");
  const list = within(await screen.findByRole("region", { name: "To do" }));
  expect(list.getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Task 1Overdue since January 5, 2024", "Task 2Due January 5, 2024", "Task 3Due date could not be read: after Easter", "Task 4Due January 5, 2024"]);
  expect([...document.querySelectorAll(".tasks small")].map((line) => line.classList.contains("is-late"))).toEqual([true, false, true, false]);
  expect(list.getByRole("link", { name: "2 more reminders" })).toHaveAttribute("href", "#/1/reminders");
  expect(list.queryByText("Nothing is waiting.")).toBeNull();
  page.unmount();
  fakeApi({ [HOME]: EMPTY });
  openApp("#/1/dashboard");
  expect(await screen.findByText("Nothing is waiting.")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /more reminders/ })).toBeNull();
});

test("ticking a task completes it, and unticking gives back the status it had", async () => {
  const sent = fakeApi({ [HOME]: { ...EMPTY, to_do: [task(1, "overdue", { status: "Overdue" }), task(2, "ahead")] }, "PATCH /api/people/1/records/reminders/1": {} });
  openApp("#/1/dashboard");
  const box = await screen.findByRole("checkbox", { name: /Task 1/ });
  await userEvent.click(box);
  expect(screen.getByRole("checkbox", { name: "Task 1Done" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: /Task 2/ })).not.toBeChecked();
  await userEvent.click(box);
  expect(box).not.toBeChecked();
  expect(sent.filter((call) => call.method === "PATCH").map((call) => call.body)).toEqual([{ status: "Completed" }, { status: "Overdue" }]);
});

test("a question left from a visit is saved once with its answer, and a failure can be tried again", async () => {
  const PATCH = "PATCH /api/people/1/records/reminders/9";
  let answer: (response: Response) => void = () => undefined;
  let home: object = { ...EMPTY, left_questions: [{ visit: { ...VISIT, appointment_date: "2026-01-05" }, questions: [{ id: 9, text: "Is my LDL fine?" }] }, { visit: null, questions: [{ id: 8, text: "Do I need a scan?" }] }] };
  const sent = fakeApi({ [HOME]: () => home, [PATCH]: () => new Promise<Response>((resolve) => (answer = resolve)) });
  openApp("#/1/dashboard");
  const open = within(await screen.findByRole("region", { name: "Questions still open" }));
  expect(open.getByText(/^Questions for Dr\. Patel, January 5/)).toBeInTheDocument();
  expect(open.getByText(/a visit that is no longer booked/)).toBeInTheDocument();
  const row = within(open.getByRole("heading", { name: "Is my LDL fine?" }).closest("li")!);
  expect(row.queryByRole("alert")).toBeNull();
  const button = row.getByRole("button", { name: "Mark as asked" });
  await userEvent.type(row.getByRole("textbox"), " Yes, it is. ");
  expect(button).toHaveTextContent("Save the answer");
  await userEvent.click(button);
  expect(button).toBeDisabled();
  await act(async () => answer(refusal(503, "The database is busy.")));
  expect(await row.findByRole("alert")).toHaveTextContent("The database is busy.");
  expect(button).toBeEnabled();
  expect(row.getByRole("textbox")).toHaveValue(" Yes, it is. ");
  await userEvent.click(button);
  home = EMPTY;
  await act(async () => answer(Response.json({})));
  await waitFor(() => expect(screen.queryByRole("region", { name: "Questions still open" })).toBeNull());
  expect(sent.filter((call) => call.method === "PATCH").map((call) => call.body)).toEqual([{ status: "Completed", notes: "Yes, it is." }, { status: "Completed", notes: "Yes, it is." }]);
});

test("a question of one's own needs words, and comes back when it could not be saved", async () => {
  let works = false;
  const visits = { "GET /api/people/1/records/appointments": [VISIT], "GET /api/people/1/visits/5": FOLDER };
  const sent = fakeApi({ ...visits, "POST /api/people/1/visits/5/questions": ({ body }: Sent) => (works ? { ...FOLDER, questions: [{ id: 1, text: (body as { text: string }).text }] } : refusal(503, "The database is busy.")) });
  openApp("#/1/visits/5");
  const box = await screen.findByRole("textbox", { name: "Your own question" });
  const add = screen.getByRole("button", { name: "Add question" });
  expect(add).toBeDisabled();
  await userEvent.type(box, "   ");
  expect(add).toBeDisabled();
  fireEvent.submit(box.closest("form")!);
  await userEvent.type(box, "Why am I tired?  ");
  await userEvent.click(add);
  expect(await screen.findByRole("alert")).toHaveTextContent("The database is busy.");
  expect(box).toHaveValue("Why am I tired?");
  expect(screen.queryByText("Added to the folder.")).toBeNull();
  works = true;
  await userEvent.click(add);
  expect(await screen.findByText("Added to the folder.")).toBeInTheDocument();
  expect(box).toHaveValue("");
  expect(within(screen.getByRole("region", { name: "Questions to ask" })).getByRole("listitem")).toHaveTextContent("Why am I tired?");
  expect(sent.filter((call) => call.method === "POST").map((call) => call.body)).toEqual([{ text: "Why am I tired?" }, { text: "Why am I tired?" }]);
});

test("only an open reminder can be completed or dismissed", async () => {
  const rows = ["Upcoming", "Overdue", "Completed", "Dismissed"].map((status, id) => task(id, "ahead", { status, title: status }));
  const sent = fakeApi({ "GET /api/record-types": [REMINDERS], "GET /api/people/1/records/reminders": rows, "PATCH /api/people/1/records/reminders/0": {}, "PATCH /api/people/1/records/reminders/1": {} });
  openApp("#/1/reminders");
  await screen.findByRole("button", { name: /^Edit Upcoming/ });
  const offered = screen.getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("button").map((button) => button.textContent));
  expect(offered).toEqual([["Mark complete", "Dismiss", "Edit"], ["Mark complete", "Dismiss", "Edit"], ["Edit"], ["Edit"]]);
  await userEvent.click(screen.getAllByRole("button", { name: "Mark complete" })[0]!);
  expect(await screen.findByText("Upcoming marked completed.")).toBeInTheDocument();
  await userEvent.click(screen.getAllByRole("button", { name: "Dismiss" })[1]!);
  expect(await screen.findByText("Overdue marked dismissed.")).toBeInTheDocument();
  expect(sent.filter((call) => call.method === "PATCH").map((call) => [call.path.at(-1), call.body])).toEqual([["0", { status: "Completed" }], ["1", { status: "Dismissed" }]]);
});

test("a list with no records offers no filters, and one filtered to nothing says so", async () => {
  fakeApi({ "GET /api/record-types": [REMINDERS], "GET /api/people/1/records/reminders": [] });
  const page = openApp("#/1/reminders");
  expect(await screen.findByText("Nothing recorded yet. Add the first reminder above.")).toBeInTheDocument();
  expect(screen.queryByRole("searchbox")).toBeNull();
  expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
  page.unmount();
  fakeApi({ "GET /api/record-types": [REMINDERS], "GET /api/people/1/records/reminders": [task(1, "ahead"), task(2, "ahead")] });
  openApp("#/1/reminders");
  const search = await screen.findByRole("searchbox");
  expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
  await userEvent.type(search, "task 1");
  expect(screen.getByText(/^1 of 2 shown/)).toBeInTheDocument();
  await userEvent.type(search, "23");
  expect(screen.getByText(/^Nothing matches these filters/)).toBeInTheDocument();
  expect(screen.queryByText(/Nothing recorded yet/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(screen.getAllByRole("row")).toHaveLength(3);
});

test("a visit says where it is and what to bring only when that is recorded", async () => {
  const visits = (visit: object) => ({ "GET /api/people/1/records/appointments": [visit], "GET /api/people/1/visits/5": { ...FOLDER, visit } });
  const front = () => document.querySelector(".folder-words")!;
  fakeApi(visits({ ...VISIT, notes: "Bring the log" }));
  const full = openApp("#/1/visits/5");
  await screen.findByText(/That is in 40 days\./);
  expect(front()).toHaveTextContent("Cardiology consult, Main clinic. That is in 40 days.Your note Bring the log");
  full.unmount();
  fakeApi(visits({ ...VISIT, provider: null, location: null }));
  const bare = openApp("#/1/visits/5");
  await screen.findByText("That is in 40 days.");
  expect(front()).not.toHaveTextContent("Your note");
  expect(front().querySelector("p")!.textContent).toBe("That is in 40 days.");
  bare.unmount();
  fakeApi(visits({ ...VISIT, status: "Canceled" }));
  openApp("#/1/visits/5");
  await screen.findByText(/was canceled/);
  expect(screen.queryByText(/That is in/)).toBeNull();
});

test("a past visit can be edited from the list and a coming one is opened", async () => {
  const rows = [VISIT, { ...VISIT, id: 6, title: "Eye exam", appointment_date: "2999-04-02" }, { ...VISIT, id: 7, title: "Flu shot", appointment_date: "2020-01-02", status: "Completed", notes: "Left arm" }, { ...VISIT, id: 8, title: "Skin check", appointment_date: "2020-02-03", status: "Canceled" }];
  fakeApi({ "GET /api/people/1/records/appointments": rows, "GET /api/people/1/visits/5": FOLDER });
  openApp("#/1/visits");
  const coming = within((await screen.findByRole("heading", { name: "Coming up" })).closest("section")!);
  expect(coming.getByRole("link", { name: "Eye exam" })).toHaveAttribute("href", "#/1/visits/6");
  expect(coming.queryByRole("button", { name: /^Edit/ })).toBeNull();
  const past = screen.getAllByRole("button", { name: /^Edit (Flu shot|Skin check), / }).map((button) => button.closest("li")!);
  expect(past.map((row) => row.querySelector("p")!.textContent)).toEqual(["February 3, 2020, Dr. Patel, Canceled", "January 2, 2020, Dr. Patel"]);
  expect(past.map((row) => row.querySelector(".leaf")!.textContent)).toEqual(["Feb3", "Jan2"]);
  expect(past.every((row) => within(row).queryByRole("link") === null)).toBe(true);
});

test("a concern whose question was already put in a folder says so and links to the visits", async () => {
  const concern = (id: string, asked: boolean) => ({ id, urgency: "visit", title: `Concern ${id}`, seen: "Seen.", why: "Because.", ask: `What about ${id}?`, asked, parts: ["heart"], learn: "https://medlineplus.gov/", records: [] });
  fakeApi({ "GET /api/people": [ALEX], [HOME]: EMPTY, "GET /api/people/1/concerns": [concern("a", true), concern("b", false)] });
  openApp("#/1/dashboard");
  const asked = (await screen.findByRole("heading", { name: "Concern a" })).closest("li")!;
  const open = screen.getByRole("heading", { name: "Concern b" }).closest("li")!;
  expect(within(asked).getByRole("link", { name: "in the visit folder" })).toHaveAttribute("href", "#/1/visits");
  expect(within(open).queryByRole("link", { name: "in the visit folder" })).toBeNull();
});
