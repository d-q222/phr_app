import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { storyOf, type Kept } from "./timeline";
import { TimelineChart } from "./TimelineChart";

const NOTHING: Kept = { entries: [], visits: [], labs: [], medicines: [] };
const note = (id: number, entry_date: string, severity: number | null = null) => ({ id, title: `Note ${id}`, entry_date, severity });
const medicine = (id: number, start_date: string, end_date: string | null) => ({ id, name: `Medicine ${id}`, start_date, end_date, status: "Active" });

function draw(kept: Partial<Kept>, label?: string) {
  const story = storyOf("2026-06-30", { ...NOTHING, ...kept })!;
  const chosen = story.stretches.find((item) => item.label === label) ?? story.stretches.at(-1)!;
  const { container } = render(<TimelineChart story={story} chosen={chosen} onChoose={() => undefined} />);
  const number = (element: Element, name: string) => Number(element.getAttribute(name));
  const all = (selector: string) => [...container.querySelectorAll(selector)];
  const band = all(".band")[0]!;
  const ends = (element: Element): [number, number] => [number(element, "x"), number(element, "x") + number(element, "width")];
  return { all, number, ends, band: ends(band), bottom: number(band, "height"), height: number(all("svg")[0]!, "height"), text: container.textContent ?? "" };
}

const inside = (at: number, [from, to]: [number, number]) => at > from && at < to;

test("every mark is drawn inside its own month", () => {
  const months = ["January 2026", "February 2026", "March 2026"];
  const days = ["2026-01-01", "2026-02-28", "2026-03-31"];
  const kept = {
    entries: days.map((day, id) => note(id, day)),
    visits: days.map((day, id) => ({ id, title: "Checkup", appointment_date: day, status: "Completed" })),
    labs: days.map((day, id) => ({ id, test_name: "LDL", lab_date: day, flag: "Normal" })),
  };
  months.forEach((month, index) => {
    const { all, number, band, ends } = draw(kept, month);
    const notes = all("circle.dot");
    const visits = all("rect.dot");
    const labs = all("circle.mark");
    expect([notes.length, visits.length, labs.length]).toEqual([3, 3, 3]);
    for (const group of [notes.map((mark) => number(mark, "cx")), visits.map((mark) => (ends(mark)[0] + ends(mark)[1]) / 2), labs.map((mark) => number(mark, "cx"))]) {
      expect(group.map((at) => inside(at, band))).toEqual(months.map((_, other) => other === index));
    }
  });
});

test("each kind has its own named row, and a kind with nothing has none", () => {
  const { all, number } = draw({ entries: [note(1, "2026-01-02")], labs: [{ id: 1, test_name: "LDL", lab_date: "2026-01-02", flag: "Normal" }] });
  const names = all("svg > g > text").filter((label) => ["Notes", "Visits", "Lab results"].includes(label.textContent ?? ""));
  expect(names.map((label) => label.textContent)).toEqual(["Notes", "Lab results"]);
  const rows = [number(all("circle.dot")[0]!, "cy"), number(all("circle.mark")[0]!, "cy")];
  names.forEach((label, row) => expect(rows[row]! - number(label, "y")).toBeGreaterThan(8));
  expect(rows[1]! - rows[0]!).toBeGreaterThan(24);
});

test("a more severe note is a bigger dot, and the words say so only when a severity is written", () => {
  const { all, number, text } = draw({ entries: [note(1, "2026-01-02", 2), note(2, "2026-02-02", 9), note(3, "2026-03-02")] });
  const [mild, severe, plain] = all("circle.dot").map((dot) => number(dot, "r"));
  expect(severe).toBeGreaterThan(mild!);
  expect(mild).toBeGreaterThan(plain!);
  expect(plain).toBeGreaterThan(3);
  expect(text).toContain("A bigger dot is a note with a higher severity.");
  expect(draw({ entries: [note(1, "2026-01-02")] }).text).not.toContain("bigger dot");
});

test("a medicine is drawn over the time it was recorded, and its name never covers another", () => {
  const medicines = [medicine(1, "2026-01-01", "2026-02-28"), medicine(2, "2026-06-01", "2026-06-30")];
  const { all, number, ends, band, bottom, height, text } = draw({ medicines, entries: [note(1, "2026-02-10")] }, "February 2026");
  const [early, late] = all(".span").map(ends) as [[number, number], [number, number]];
  expect(early[0]).toBeLessThan(band[0]);
  expect(Math.abs(early[1] - band[1])).toBeLessThan(1);
  expect(late[1]).toBeLessThanOrEqual(600);
  expect(late[0]).toBeGreaterThan(300);
  const [first, second] = all("text.quiet-text") as [Element, Element];
  expect([first.getAttribute("text-anchor"), second.getAttribute("text-anchor")]).toEqual(["start", "end"]);
  expect(number(first, "x")).toBeGreaterThan(early[0]);
  expect(number(second, "x")).toBeLessThan(late[0]);
  const tops = all(".span").map((bar) => number(bar, "y"));
  expect(number(first, "y")).toBeLessThan(tops[0]!);
  expect(tops[1]! - tops[0]!).toBeGreaterThan(20);
  const heading = screen.getByText("Medicines", { selector: "text" });
  expect(number(first, "y") - number(heading, "y")).toBeGreaterThan(14);
  expect(tops[1]! + 12).toBeLessThan(bottom);
  expect(height).toBeGreaterThan(bottom + 18);
  expect(text).not.toContain("A dashed medicine");
  expect(text).not.toContain("newest medicines");
});

test("with many medicines the eight newest are drawn, oldest first, and the rest are mentioned", () => {
  const many = Array.from({ length: 9 }, (_, index) => medicine(index + 1, `2026-01-0${index + 1}`, index === 8 ? null : `2026-0${Math.min(6, 1 + index)}-20`));
  const names = (drawing: ReturnType<typeof draw>) => drawing.all("text.quiet-text").map((label) => label.textContent);
  const all = draw({ medicines: many });
  expect(names(all)).toEqual([2, 3, 4, 5, 6, 7, 8, 9].map((id) => `Medicine ${id}`));
  expect(all.text).toContain("Only the 8 newest medicines are drawn.");
  expect(all.text).toContain("A dashed medicine has no end date recorded.");
  const sameEnd = Array.from({ length: 9 }, (_, index) => medicine(index + 1, `2026-01-0${index + 1}`, "2026-06-20"));
  expect(names(draw({ medicines: sameEnd }))).toEqual([2, 3, 4, 5, 6, 7, 8, 9].map((id) => `Medicine ${id}`));
  expect(draw({ medicines: many.slice(1) }).text).not.toContain("newest medicines");
});

test("one month alone has no slider", () => {
  draw({ entries: [note(1, "2026-01-02")] });
  expect(screen.queryByRole("slider")).toBeNull();
});
