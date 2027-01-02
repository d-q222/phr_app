import { fireEvent, render } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { Spark } from "./Spark";

const points = (values: [string, number][]) => values.map(([date, value]) => ({ date, value, text: `${value} mg/dL`, flag: "" }));
const measure = (values: [string, number][], low: number | null = null, high: number | null = null) =>
  ({ id: "ldl", kind: "lab", name: "LDL", unit: "mg/dL", latest: "", date: values.at(-1)![0], flag: "", low, high, place: null, direction: null, said: "", about: null, learn: null, parts: [], points: points(values) }) as unknown as Parameters<typeof Spark>[0]["measure"];

const YEAR: [string, number][] = [["2025-01-01", 100], ["2025-01-31", 200], ["2025-03-02", 150]];

function draw(...given: Parameters<typeof measure>) {
  const { container } = render(<Spark measure={measure(...given)} />);
  const number = (element: Element, name: string) => Number(element.getAttribute(name));
  const dots = [...container.querySelectorAll(".spark-dot")].map((dot) => [number(dot, "cx"), number(dot, "cy")] as const);
  const range = container.querySelector(".spark-range");
  const now = container.querySelector(".spark-now");
  return { container, dots, now: now && [number(now, "cx"), number(now, "cy")], range: range && [number(range, "y"), number(range, "y") + number(range, "height")], words: container.textContent };
}

test("results are placed by date and size, and the newest one is marked and read out", () => {
  const { dots, now, words, container } = draw(YEAR);
  expect(dots).toEqual([
    [9, 63],
    [160, 9],
    [311, 36],
  ]);
  expect(now).toEqual(dots[2]);
  expect(words).toBe("150 mg/dL March 2, 2025");
  expect(container.querySelector("path")!.getAttribute("d")).toBe("M9.0 63.0L160.0 9.0L311.0 36.0");
});

test("the recorded range is shaded between its two limits, and to the edge where there is only one", () => {
  const between = draw(YEAR, 120, 180);
  const [lowest, highest] = [between.dots[0]![1], between.dots[1]![1]];
  const placeOf = (value: number) => lowest - ((value - 100) / 100) * (lowest - highest);
  expect(between.range?.[0]).toBeCloseTo(placeOf(180));
  expect(between.range?.[1]).toBeCloseTo(placeOf(120));
  const upTo = draw(YEAR, null, 180).range!;
  expect(upTo[0]).toBeCloseTo(placeOf(180));
  expect(upTo[1]).toBe(72);
  const from = draw(YEAR, 120, null).range!;
  expect(from[0]).toBe(0);
  expect(from[1]).toBeCloseTo(placeOf(120));
  expect(draw(YEAR).range).toBeNull();
});

test("a result outside the range is drawn outside the shaded part, above it or below it", () => {
  const above = draw(YEAR, 0, 90);
  expect(above.dots.every(([, y]) => y < (above.range?.[0] ?? 0))).toBe(true);
  const below = draw(YEAR, 210, 300);
  expect(below.dots.every(([, y]) => y > (below.range?.[1] ?? 72))).toBe(true);
});

test("pointing reads the nearest result, and leaving goes back to the newest", () => {
  const { container } = draw(YEAR);
  const svg = container.querySelector("svg")!;
  vi.spyOn(svg, "getBoundingClientRect").mockReturnValue({ left: 100, width: 640 } as DOMRect);
  const reads = (clientX: number) => {
    fireEvent(svg, new MouseEvent("pointermove", { bubbles: true, clientX }));
    return container.querySelector("figcaption")!.textContent;
  };
  expect([110, 400, 440, 735].map(reads)).toEqual(["100 mg/dL January 1, 2025", "200 mg/dL January 31, 2025", "200 mg/dL January 31, 2025", "150 mg/dL March 2, 2025"]);
  reads(110);
  fireEvent.pointerLeave(svg);
  expect(container.querySelector("figcaption")).toHaveTextContent("150 mg/dL March 2, 2025");
});

test("one result, or results from one day, are not drawn as a line", () => {
  expect(draw(YEAR.slice(0, 1)).words).toBe("Newest January 1, 2025");
  expect(draw([["2025-01-01", 1], ["2025-01-01", 2]]).container.querySelector("svg")).toBeNull();
});

test("equal results are drawn level and inside the picture", () => {
  const { dots } = draw([["2025-01-01", 5], ["2025-02-01", 5]]);
  expect(dots[0]![1]).toBe(dots[1]![1]);
  expect(dots[0]![1]).toBeGreaterThan(0);
  expect(dots[0]![1]).toBeLessThan(72);
});

test("a range close to the results fits in the picture, and one far away does not flatten them", () => {
  const near = draw(YEAR, 100, 300);
  expect(near.range?.[0]).toBe(9);
  expect(near.dots[1]![1]).toBeCloseTo(36);
  const nearBelow = draw(YEAR, 0, 200);
  expect(nearBelow.range?.[1]).toBe(63);
  const far = draw(YEAR, 100, 900);
  expect(far.dots.map(([, y]) => y)).toEqual([63, 9, 36]);
  const level: [string, number][] = [["2025-01-01", 100], ["2025-03-02", 100]];
  expect(draw(level, 0, 200).dots[0]![1]).toBeCloseTo(36);
  expect(draw(level, 0, 2000).dots[0]![1]).toBeCloseTo(9);
});
