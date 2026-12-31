import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { applyFilters } from "./pages/RecordPage";
import { formatDate } from "./format";
import { ALEX, fakeApi, LOCKED, MEDICATIONS, openApp, refusal } from "./test-app";

const RECORDS = "/api/people/1/records/medications";
const METFORMIN = { id: 7, name: "Metformin", start_date: "2025-01-02", status: "Active", notes: "with food" };

afterEach(() => vi.unstubAllGlobals());

test("a failed start never reads as an empty record", async () => {
  fakeApi({ "GET /api/people": refusal(500, "broken") });
  openApp("");
  expect(await screen.findByRole("alert")).toHaveTextContent("This does not mean there are none");
});

test("a page that fails to load says so and can be tried again", async () => {
  let works = false;
  fakeApi({ [`GET ${RECORDS}`]: () => (works ? [METFORMIN] : refusal(503, "The database is busy. Try again.")) });
  openApp("#/1/medications");
  expect(await screen.findByRole("alert")).toHaveTextContent("Medications could not be loaded. This does not mean there are none.");
  works = true;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Metformin")).toBeInTheDocument();
});

test("a page chosen while the app opens is not replaced by Home", async () => {
  fakeApi({ [`GET ${RECORDS}`]: [METFORMIN] });
  const listen = globalThis.addEventListener.bind(globalThis);
  const spy = vi.spyOn(globalThis, "addEventListener").mockImplementation((type: string, ...rest: [EventListenerOrEventListenerObject, (boolean | AddEventListenerOptions)?]) => {
    if (type === "hashchange" && !globalThis.location.hash) history.replaceState(null, "", "#/1/medications");
    listen(type, ...rest);
  });
  openApp("");
  expect(await screen.findByText("Metformin")).toBeInTheDocument();
  expect(globalThis.location.hash).toBe("#/1/medications");
  spy.mockRestore();
});

test("a locked profile shows its password form and asks for no records", async () => {
  let people = [ALEX, LOCKED];
  const sent = fakeApi({
    "GET /api/people": () => people,
    "POST /api/people/2/unlock": ({ body }: { body: { password: string } }) => {
      if (body.password !== "right") return refusal(403, "Incorrect password");
      people = [ALEX, { ...LOCKED, name: "Maya Rivera", locked: false }];
      return people[1];
    },
    "GET /api/people/2/records/medications": [],
  });
  openApp("#/2/medications");
  const password = await screen.findByLabelText("Password");
  expect(screen.getByText("Hint: the dog")).toBeInTheDocument();
  expect(sent.some((call) => call.path.includes("/records/"))).toBe(false);
  await userEvent.type(password, "wrong{Enter}");
  expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect password");
  await userEvent.type(screen.getByLabelText("Password"), "right{Enter}");
  expect(await screen.findByRole("heading", { name: "Medications" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Maya Rivera" })).toBeInTheDocument();
});

test("records leave the screen when the server says the profile is locked", async () => {
  let isLocked = false;
  fakeApi({
    "GET /api/people": () => [{ ...ALEX, has_password: true, ...(isLocked && { name: "Protected profile", locked: true }) }],
    [`GET ${RECORDS}`]: [METFORMIN],
    [`PATCH ${RECORDS}/7`]: () => {
      isLocked = true;
      return refusal(423, "This profile is locked");
    },
  });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Metformin/ }));
  await userEvent.type(screen.getByLabelText("Notes"), "!");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByLabelText("Password")).toBeInTheDocument();
  expect(screen.queryByText("Metformin")).toBeNull();
});

test("switching person never shows one person's records under another's name", async () => {
  let release = () => {};
  const slow = new Promise<void>((resolve) => (release = resolve));
  fakeApi({
    "GET /api/people": [ALEX, { ...ALEX, id: 3, name: "Bob" }],
    "GET /api/people/3/records/medications": [],
    [`GET ${RECORDS}`]: [METFORMIN],
  });
  const answer = globalThis.fetch;
  vi.stubGlobal("fetch", async (request: Request) => {
    if (request.url.endsWith(RECORDS)) await slow;
    return answer(request);
  });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("link", { name: "Bob" }));
  expect(await screen.findByText(/Nothing recorded yet/)).toBeInTheDocument();
  release();
  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(screen.queryByText("Metformin")).toBeNull();
});

test("editing sends only what changed", async () => {
  const sent = fakeApi({ [`GET ${RECORDS}`]: [{ ...METFORMIN, start_date: "last spring", status: "maybe" }], [`PATCH ${RECORDS}/7`]: METFORMIN });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Metformin/ }));
  const dialog = within(document.querySelector("dialog")!);
  expect(dialog.getByLabelText("Start date")).toHaveValue("last spring");
  expect(dialog.getByLabelText("Medication status")).toHaveValue("maybe");
  await userEvent.type(dialog.getByLabelText("Notes"), " daily");
  await userEvent.click(dialog.getByText("Save changes"));
  expect(await screen.findByText("Changes saved.")).toBeInTheDocument();
  expect(sent.find((call) => call.method === "PATCH")?.body).toEqual({ notes: "with food daily" });
});

test("a refused form shows each problem beside its field and keeps what was typed", async () => {
  fakeApi({ [`GET ${RECORDS}`]: [], [`POST ${RECORDS}`]: refusal(422, [{ field: "name", message: "Medication name is required." }]) });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: "Add medication" }));
  const dialog = within(document.querySelector("dialog")!);
  await userEvent.type(dialog.getByLabelText("Notes"), "blue pill");
  await userEvent.click(dialog.getByText("Add medication", { selector: "button" }));
  await waitFor(() => expect(dialog.getByLabelText(/Medication name/)).toHaveAccessibleDescription("Medication name is required."));
  expect(dialog.getByLabelText("Notes")).toHaveValue("blue pill");
});

test("deleting asks first", async () => {
  const sent = fakeApi({ [`GET ${RECORDS}`]: [METFORMIN], [`DELETE ${RECORDS}/7`]: undefined });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Metformin/ }));
  await userEvent.click(screen.getByText("Delete"));
  expect(sent.some((call) => call.method === "DELETE")).toBe(false);
  await userEvent.click(screen.getByText("Yes, delete it"));
  expect(await screen.findByText("Metformin deleted.")).toBeInTheDocument();
});

test("the demo offers no way to save", async () => {
  fakeApi({ "GET /api/health": { status: "ok", demo: true }, [`GET ${RECORDS}`]: [METFORMIN] });
  openApp("#/1/medications");
  expect(await screen.findByText("Metformin")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Add|Edit/ })).toBeNull();
});

test("a date filter keeps records whose date cannot be read", () => {
  const rows = [METFORMIN, { ...METFORMIN, id: 8, start_date: "last spring" }];
  const kept = applyFilters(MEDICATIONS, rows, { search: "", choice: "", from: "2026-01-01", to: "" });
  expect(kept.map((row) => row.id)).toEqual([8]);
});

test("dates are read as written", () => {
  expect(formatDate("2026-04-28")).toBe("Apr 28, 2026");
  expect(formatDate("2026-01-03T23:30:00-08:00")).toBe("Jan 3, 2026 23:30");
  expect(formatDate("2026-02-30")).toBe("2026-02-30");
  expect(formatDate("sometime last year")).toBe("sometime last year");
});
