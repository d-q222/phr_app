import { render } from "@testing-library/react";
import { vi } from "vitest";
import type { Person, RecordType } from "./api/client";
import { App } from "./App";

export const ALEX: Person = { id: 1, name: "Alex Rivera", relationship: "Self", has_password: false, locked: false };
export const LOCKED: Person = { id: 2, name: "Protected profile", has_password: true, locked: true, password_hint: "the dog" };

export const MEDICATIONS: RecordType = {
  table: "medications",
  title: "Medications",
  singular: "medication",
  order_by: "name",
  newest_first: false,
  fields: [
    { name: "name", label: "Medication name", kind: "text", options: [], required: true, starts_today: false },
    { name: "start_date", label: "Start date", kind: "date", options: [], required: false, starts_today: true },
    { name: "status", label: "Medication status", kind: "choice", options: ["Active", "Stopped"], required: false, starts_today: false },
    { name: "notes", label: "Notes", kind: "textarea", options: [], required: false, starts_today: false },
  ],
};

export const AI = {
  replay: false,
  model: "small-model",
  problem: null as string | null,
  privacy_notice: "Nothing leaves this computer.",
  example_questions: ["What are my allergies?"],
};

export const ANSWER = {
  text: "Penicillin is recorded as an allergy.",
  written_by: "model",
  left_out: 0,
  sources: [{ table: "allergies", id: 1, label: "Penicillin" }],
  problem: null as string | null,
};

export type Sent = { method: string; path: string; body: unknown };
type Answer = unknown | ((sent: Sent) => unknown);

/**
 * Stand in for the API. Keys look like "GET /api/people". A value is the JSON to answer with, a
 * Response, or a function of what was sent. An address with no answer fails the test loudly.
 */
export function fakeApi(answers: Record<string, Answer>): Sent[] {
  const all: Record<string, Answer> = {
    "GET /api/people": [ALEX],
    "GET /api/record-types": [MEDICATIONS],
    "GET /api/ai": AI,
    "GET /api/health": { status: "ok", demo: false },
    ...answers,
  };
  const sent: Sent[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request | string, init?: RequestInit) => {
      const request = typeof input === "string" ? new Request(new URL(input, "http://localhost"), init) : input;
      const text = await request.text();
      const { pathname, search } = new URL(request.url);
      const call: Sent = { method: request.method, path: pathname + search, body: text && text.startsWith("{") ? JSON.parse(text) : text };
      sent.push(call);
      const key = `${request.method} ${pathname}`;
      if (!(key in all)) throw new Error(`No answer for ${key}`);
      const answer = all[key];
      const value = typeof answer === "function" ? (answer as (sent: Sent) => unknown)(call) : answer;
      if (value instanceof Response) return value.clone();
      return value === undefined ? new Response(null, { status: 204 }) : Response.json(value);
    }),
  );
  return sent;
}

export function refusal(status: number, detail: unknown): Response {
  return Response.json({ detail }, { status });
}

/** Open the whole app at one address. */
export function openApp(address: string) {
  globalThis.location.hash = address;
  return render(<App />);
}
