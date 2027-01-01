import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { fakeApi, openApp } from "../test-app";
import { readShapes } from "./model";

const part = (id: string, name: string, systems: string[], related: string[] = [], records = 1) => ({ id, name, about: `About the ${id}.`, learn: "https://medlineplus.gov/", systems, related_systems: related, records, latest_date: null, flagged: null });
const concern = (id: string, urgency: string, title: string, parts: string[]) => ({ id, urgency, title, seen: `${title} was seen.`, why: `Why ${title} matters.`, ask: `What about ${title}?`, asked: false, parts, learn: "https://medlineplus.gov/", records: [] });
const measure = (name: string, parts: string[], place: string | null) => ({
  id: name,
  kind: "lab",
  name,
  unit: "mg/dL",
  latest: "106 mg/dL",
  date: "2026-12-01",
  flag: "High",
  low: 0,
  high: 100,
  place,
  direction: "down",
  said: `${name} said so.`,
  about: null,
  learn: null,
  parts,
  points: [
    { date: "2026-06-01", value: 146, text: "146", flag: "High" },
    { date: "2026-12-01", value: 106, text: "106", flag: "High" },
  ],
});

const ANSWERS = {
  "GET /api/people/1/body-map": {
    systems: [
      { id: "cardiovascular", name: "Heart and blood vessels" },
      { id: "renal_urinary", name: "Kidneys and bladder" },
      { id: "hematologic", name: "Blood" },
      { id: "general_preventive", name: "Whole body" },
    ],
    parts: [part("heart", "Heart", ["cardiovascular"], ["renal_urinary"]), part("kidneys", "Kidneys", ["renal_urinary"]), part("bones", "Bones", ["musculoskeletal"], ["hematologic"], 0)],
  },
  "GET /api/people/1/measures": [measure("LDL", ["heart"], "above"), measure("Creatinine", ["kidneys"], "inside")],
  "GET /api/people/1/concerns": [concern("a", "now", "Chest pain", ["heart"]), concern("b", "visit", "Potassium", ["kidneys"])],
};
const FOLDER = { visit: { id: 5, title: "Consult", appointment_date: "2030-03-01", status: "Scheduled" }, days_away: 40, since: "2026-01-01", since_last_visit: false, sheets: [], questions: [], suggestions: [] };
const HOME = { has_records: true, folder: FOLDER, later_visits: [], left_questions: [], to_do: [], flags: [], changes: [], days: [] };
const ASK = "POST /api/people/1/visits/5/questions";

test("a system narrows the concerns and results to its own parts, and names what it is linked to", async () => {
  fakeApi({ ...ANSWERS, "GET /api/people/1/home": { ...HOME, folder: null } });
  openApp("#/1/dashboard");
  expect(await screen.findByRole("heading", { name: "Chest pain" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Potassium" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Kidneys and bladder, something to raise" }));
  expect(screen.queryByRole("heading", { name: "Chest pain" })).toBeNull();
  expect(screen.getByRole("heading", { name: "Potassium" })).toBeInTheDocument();
  expect(screen.getByText("Creatinine said so.")).toBeInTheDocument();
  expect(screen.queryByText("LDL said so.")).toBeNull();
  expect(within(screen.getByRole("heading", { name: "Also linked to" }).parentElement!).getByRole("button", { name: /Heart/ })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Blood" }));
  expect(screen.getByRole("button", { name: "bones" })).toBeInTheDocument();
});

test("an urgent concern says what to do without a click, and a question goes into the folder", async () => {
  const sent = fakeApi({ ...ANSWERS, "GET /api/people/1/home": HOME, [ASK]: { ...FOLDER, questions: [{ id: 9, text: "What about Chest pain?" }] } });
  openApp("#/1/dashboard");
  const urgent = (await screen.findByRole("heading", { name: "Chest pain" })).closest("li")!;
  expect(urgent).toHaveTextContent("Act on this now");
  expect(within(urgent).getByText("Why Chest pain matters.").closest("details")).toBeNull();
  await userEvent.click(within(urgent).getByRole("button", { name: "Put the question in the visit folder" }));
  expect(await within(urgent).findByRole("link", { name: "in the visit folder" })).toHaveAttribute("href", "#/1/visits/5");
  expect(sent.find((call) => call.method === "POST")?.body).toEqual({ text: "What about Chest pain?" });
  expect(screen.getAllByRole("button", { name: "Put the question in the visit folder" })).toHaveLength(1);
});

test("home folds the list of parts until one is opened, and the body map keeps it open", async () => {
  fakeApi({ ...ANSWERS, "GET /api/people/1/home": HOME });
  const fold = async () => (await screen.findByRole("heading", { name: "Where the records are" })).closest("details")!;
  const home = openApp("#/1/dashboard");
  expect(await fold()).not.toHaveAttribute("open");
  await userEvent.click(within(await fold()).getByRole("button", { name: /Kidneys/ }));
  expect(screen.getByRole("link", { name: "The record kept for this part" })).toHaveAttribute("href", "#/1/body-map/kidneys");
  await userEvent.click(screen.getByRole("button", { name: "All parts" }));
  expect(await fold()).toHaveAttribute("open");
  home.unmount();
  openApp("#/1/body-map");
  expect(await fold()).toHaveAttribute("open");
});

test("concerns that fail to load never read as nothing to raise", async () => {
  fakeApi({ ...ANSWERS, "GET /api/people/1/home": HOME, "GET /api/people/1/concerns": Response.json({ detail: "Busy." }, { status: 503 }) });
  openApp("#/1/dashboard");
  expect(await screen.findByRole("alert")).toHaveTextContent("could not be loaded. This does not mean there are none.");
  expect(screen.queryByText(/Nothing in the records stands out/)).toBeNull();
});

test("a shape file is read back in meters, standing up and facing forward", () => {
  const head = new TextEncoder().encode(JSON.stringify([{ name: "one", at: [0, 0, 0], span: 1000, points: 9, corners: 3, wide: false }]).padEnd(100));
  const points = new Uint16Array([0, 0, 65_535, 65_535, 0, 0, 0, 65_535, 0]);
  const file = new Uint8Array(4 + head.length + 20 + 6);
  new DataView(file.buffer).setUint32(0, head.length, true);
  file.set(head, 4);
  file.set(new Uint8Array(points.buffer), 4 + head.length);
  file.set(new Uint8Array(new Uint16Array([0, 1, 2]).buffer), 4 + head.length + 20);
  const [shape] = readShapes(file.buffer);
  expect(shape?.name).toBe("one");
  expect([...(shape?.positions ?? [])].map((value) => value + 0)).toEqual([0, 1, 0, 1, 0, 0, 0, 0, -1]);
  expect([...(shape?.corners ?? [])]).toEqual([0, 1, 2]);
});
