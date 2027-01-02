import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { keepChangesHere } from "./api/tryout";
import { fakeApi, openApp, refusal, type Sent } from "./test-app";

const RECORDS = "/api/people/1/records/medications";
const METFORMIN = { id: 7, name: "Metformin", start_date: "2025-01-02", status: "Active", notes: "with food" };

test("the demo keeps a visitor's changes in the page and sends them along with every question", async () => {
  keepChangesHere(false);
  const sent = fakeApi({
    "GET /api/health": { status: "ok", demo: true },
    [`GET ${RECORDS}`]: [METFORMIN],
    "POST /api/try": ({ body }: Sent) => ((body as { ask: { method: string } }).ask.method === "GET" ? [] : undefined),
  });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Metformin/ }));
  await userEvent.click(screen.getByText("Delete"));
  await userEvent.click(screen.getByText("Yes, delete it"));
  expect(await screen.findByText("Metformin deleted.")).toBeInTheDocument();
  expect(await screen.findByText(/Nothing recorded yet/)).toBeInTheDocument();
  const remove = { method: "DELETE", path: `${RECORDS}/${METFORMIN.id}`, body: null };
  const tried = sent.filter((call) => call.path === "/api/try").map((call) => call.body);
  expect(tried[0]).toEqual({ changes: [], ask: remove });
  expect(tried).toContainEqual({ changes: [remove], ask: { method: "GET", path: RECORDS, body: null } });
  expect(sent.some((call) => call.method === "DELETE")).toBe(false);
});

test("a change the demo refuses is not kept", async () => {
  keepChangesHere(false);
  const sent = fakeApi({
    "GET /api/health": { status: "ok", demo: true },
    [`GET ${RECORDS}`]: [METFORMIN],
    "POST /api/try": refusal(422, "The demo keeps 30 changes. Reload the page to start again."),
  });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Metformin/ }));
  await userEvent.click(screen.getByText("Delete"));
  await userEvent.click(screen.getByText("Yes, delete it"));
  expect(await screen.findByText(/The demo keeps 30 changes/)).toBeInTheDocument();
  await userEvent.click(screen.getByText("Delete"));
  await userEvent.click(screen.getByText("Yes, delete it"));
  await screen.findByText(/The demo keeps 30 changes/);
  const tried = sent.filter((call) => call.path === "/api/try").map((call) => (call.body as { changes: unknown[] }).changes);
  expect(tried).toEqual([[], []]);
});

test("a task ticked in the demo is changed there too, and unticking gives back the status it had", async () => {
  keepChangesHere(false);
  const task = { id: 2, title: "Flu shot", due_date: "2026-01-01", status: "Overdue", when: "overdue" };
  const sent = fakeApi({
    "GET /api/health": { status: "ok", demo: true },
    "GET /api/people/1/home": { has_records: true, medicines_now: 0, allergies: 0, folder: null, later_visits: [], left_questions: [], to_do: [task], flags: [], changes: [], days: [] },
    "POST /api/try": {},
  });
  openApp("#/1/dashboard");
  const box = await screen.findByRole("checkbox", { name: /Flu shot/ });
  await userEvent.click(box);
  await userEvent.click(box);
  const asked = sent.filter((call) => call.path === "/api/try").map((call) => (call.body as { ask: { body: unknown } }).ask.body);
  expect(asked).toEqual([{ status: "Completed" }, { status: "Overdue" }]);
});

test.each([true, false])("the note about the fictional family shows only in the demo: %s", async (demo) => {
  keepChangesHere(false);
  fakeApi({ "GET /api/health": { status: "ok", demo }, [`GET ${RECORDS}`]: [METFORMIN] });
  openApp("#/1/medications");
  await screen.findByText("Metformin");
  expect(screen.queryAllByText(/Only you see it, until you reload/)).toHaveLength(demo ? 1 : 0);
});
