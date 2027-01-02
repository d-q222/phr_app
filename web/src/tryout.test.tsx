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
    "POST /api/try": ({ body }: Sent) => ((body as { then: { method: string } }).then.method === "GET" ? [] : undefined),
  });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Metformin/ }));
  await userEvent.click(screen.getByText("Delete"));
  await userEvent.click(screen.getByText("Yes, delete it"));
  expect(await screen.findByText("Metformin deleted.")).toBeInTheDocument();
  expect(await screen.findByText(/Nothing recorded yet/)).toBeInTheDocument();
  const remove = { method: "DELETE", path: `${RECORDS}/${METFORMIN.id}`, body: null };
  const tried = sent.filter((call) => call.path === "/api/try").map((call) => call.body);
  expect(tried[0]).toEqual({ changes: [], then: remove });
  expect(tried).toContainEqual({ changes: [remove], then: { method: "GET", path: RECORDS, body: null } });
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
