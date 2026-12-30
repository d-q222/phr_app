import { render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";

function respond(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } })));
}

afterEach(() => vi.unstubAllGlobals());

test("lists the profiles the API returns", async () => {
  respond(200, [{ id: 1, name: "Alex Rivera", relationship: "Self" }]);
  render(<App />);
  expect(await screen.findByText("Alex Rivera, Self")).toBeInTheDocument();
});

test("a failed load never reads as an empty record", async () => {
  respond(500, { detail: "broken" });
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent("This does not mean there are none");
  expect(screen.queryByRole("listitem")).toBeNull();
});
