import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { dayNumber } from "../format";
import { DateAxis, FlagStrip, MedicationTimeline, MonthlyCounts, RangeBands, RecordTrend, SeverityChart, Sparkline, ticksFor, TrendChart, valueScale } from "./Charts";
import { flagHistory, medicationSpans, monthlyCounts, severityPoints, testsOf, trendPoints, valueRanges, type Point } from "./data";
import { ResultChart } from "./ResultChart";

const number = (element: Element, name: string) => Number(element.getAttribute(name));
const between = (at: number, [a, b]: [number, number], [from, to]: [number, number]) => from + ((at - a) / (b - a)) * (to - from);

function centerOf(mark: Element): [number, number] {
  const circle = mark.querySelector("circle");
  if (circle) return [number(circle, "cx"), number(circle, "cy")];
  const [x = NaN, y = NaN] = (mark.querySelector("path")?.getAttribute("d")?.match(/-?[\d.]+/g) ?? []).map(Number);
  const shift = { up: 7, down: -7, diamond: 7, square: 5, cross: 6 }[mark.querySelector("path")?.dataset.shape ?? ""] ?? NaN;
  const across = { square: 5, cross: 2 }[mark.querySelector("path")?.dataset.shape ?? ""] ?? 0;
  return [x + across, y + shift];
}

function expectInside(container: HTMLElement) {
  const svg = container.querySelector("svg[role=img]")!;
  const edges = { x: number(svg, "width"), y: number(svg, "height") };
  const placed = [...svg.querySelectorAll("circle, line, rect, text, polyline, polygon")].flatMap((mark) => [
    ...["x", "x1", "x2", "cx"].map((name) => ["x", mark.getAttribute(name)] as const),
    ...["y", "y1", "y2", "cy"].map((name) => ["y", mark.getAttribute(name)] as const),
    ...(mark.getAttribute("points") ?? "").split(/[ ,]/).map((at, index) => [index % 2 ? "y" : "x", at || null] as const),
  ]);
  const outside = placed.filter(([side, at]) => at !== null && !(Number(at) >= 0 && Number(at) <= edges[side]));
  expect(placed.length).toBeGreaterThan(8);
  expect(outside).toEqual([]);
}

function readOff(container: HTMLElement) {
  const all = (selector: string) => [...container.querySelectorAll(selector)];
  const grid = all(".axis .grid").map((line) => [number(line, "y1"), Number(line.parentElement?.querySelector("text")?.textContent)] as const);
  const dates = all(".axis > text").map((label) => [number(label, "x"), Date.parse(`${label.textContent} UTC`)] as const);
  const [low, high] = [grid[0]!, grid.at(-1)!];
  const [from, to] = [dates[0]!, dates.at(-1)!];
  expect(grid.map(([y]) => y)).toEqual(grid.map(([y]) => y).toSorted((a, b) => b - a));
  expect(to[0]).toBeGreaterThanOrEqual(from[0]);
  expectInside(container);
  const valueAt = (y: number) => between(y, [low[0], high[0]], [low[1], high[1]]);
  const dayAt = (x: number) => new Date(between(x, [from[0], to[0]], [from[1], to[1]]) + 43_200_000).toISOString().slice(0, 10);
  const pairs = (shape: Element) => shape.getAttribute("points")!.split(" ").map((pair) => pair.split(",").map(Number) as [number, number]);
  return { all, grid, dates, valueAt, dayAt, pairs };
}

const lab = (id: number, lab_date: string, numeric_value: number, extra = {}) => ({ id, test_name: "LDL", lab_date, numeric_value, result_value: String(numeric_value), unit: "mg/dL", flag: "Normal", ...extra });
const LABS = [
  lab(1, "2025-01-10", 180, { flag: "High", reference_low: 0, reference_high: 130 }),
  lab(2, "2025-03-01", 40, { flag: "Low", reference_low: 50, reference_high: 130 }),
  lab(3, "2025-12-31", 128, { flag: "", reference_low: 50, reference_high: 100 }),
  lab(4, "2026-04-02", 131.5, { flag: "Critical" }),
  lab(5, "2026-05-02", 99, { flag: "Abnormal" }),
  lab(6, "2026-06-02", 90, { flag: "Unknown" }),
  lab(7, "2026-07-02", 95),
];
const POINTS = trendPoints({ lab_results: LABS });

test("a result is drawn at its own date and value, as read off the axes", () => {
  const { container } = render(<TrendChart points={POINTS} />);
  const { all, valueAt, dayAt, pairs } = readOff(container);
  const marks = all(".point").map(centerOf);
  expect(marks.map(([x, y]) => [dayAt(x), Number(valueAt(y).toFixed(6))])).toEqual(LABS.map((row) => [row.lab_date, row.numeric_value]));
  const [line] = all("polyline.line").map(pairs);
  line!.forEach(([x, y], index) => {
    expect(x).toBeCloseTo(marks[index]![0]);
    expect(y).toBeCloseTo(marks[index]![1]);
  });
  expect(all(".point [data-shape], .point .hollow").map((mark) => mark.getAttribute("data-shape") ?? "hollow")).toEqual(["up", "down", "hollow", "diamond", "square", "cross", "circle"]);
});

test("the shaded range covers what was recorded with each result, and is missing where nothing was", () => {
  const { container } = render(<TrendChart points={POINTS} />);
  const { all, valueAt } = readOff(container);
  const bands = all(".band");
  const marks = all(".point").map((mark) => centerOf(mark)[0]);
  const reach = bands.map((band) => [valueAt(number(band, "y") + number(band, "height")), valueAt(number(band, "y"))].map((value) => Math.round(value)));
  expect(reach).toEqual([
    [0, 130],
    [50, 130],
    [50, 100],
  ]);
  bands.forEach((band, index) => {
    const [from, to] = [number(band, "x"), number(band, "x") + number(band, "width")];
    expect(from).toBeLessThan(marks[index]!);
    expect(to).toBeCloseTo((marks[index]! + marks[index + 1]!) / 2);
  });
  expect(screen.getByText("The shaded band is the reference range recorded with each result.")).toBeInTheDocument();
  expect(screen.getAllByRole("row").map((row) => row.textContent)).toContainEqual(expect.stringContaining("50 to 130"));
});

test("two sources of one record are never joined by a line", () => {
  const home = { id: 1, metric_type: "LDL", timestamp: "2025-02-01", value: 100, unit: "mg/dL" };
  const { container } = render(<TrendChart points={trendPoints({ lab_results: LABS, wearable_records: [home, { ...home, id: 2, timestamp: "2025-04-01" }] })} />);
  const { all, pairs } = readOff(container);
  expect(all("polyline.line").map((line) => pairs(line).length).toSorted()).toEqual([2, 7]);
  expect(screen.getAllByText("Lab results")).toHaveLength(7);
  expect(screen.getAllByText("Wearable records")).toHaveLength(2);
});

test("the numbers on the axis are even steps that hold every value", () => {
  for (const values of [[3.1, 9.7], [0.001, 0.0042], [98, 102], [-5, 5], [120, 80, 100], [1, 1_000_000]]) {
    const ticks = ticksFor(values);
    const steps = ticks.slice(1).map((tick, index) => Number((tick - ticks[index]!).toPrecision(6)));
    expect(new Set(steps).size).toBe(1);
    expect(String(steps[0]!.toExponential()[0])).toMatch(/[125]/);
    expect(ticks[0]).toBeLessThanOrEqual(Math.min(...values));
    expect(ticks.at(-1)).toBeGreaterThanOrEqual(Math.max(...values));
    expect(ticks.length).toBeGreaterThanOrEqual(3);
    expect(ticks.length).toBeLessThanOrEqual(7);
  }
  for (const value of [5, 0, -3]) {
    const ticks = ticksFor([value]);
    expect(ticks[0]).toBeLessThan(value);
    expect(ticks.at(-1)).toBeGreaterThan(value);
  }
});

test("a date is written once on the axis, at the ends it belongs to", () => {
  const axis = (from: string, to: string, right: number) => {
    const { container, unmount } = render(
      <svg>
        <DateAxis domain={[dayNumber(from), dayNumber(to)]} left={0} right={right} y={10} />
      </svg>,
    );
    const labels = [...container.querySelectorAll("text")].map((label) => [label.textContent, number(label, "x"), label.getAttribute("text-anchor")]);
    unmount();
    return labels;
  };
  expect(axis("2026-01-01", "2026-01-31", 300)).toEqual([
    ["Jan 1, 2026", 0, "start"],
    ["Jan 16, 2026", 150, "middle"],
    ["Jan 31, 2026", 300, "end"],
  ]);
  expect(axis("2026-01-01", "2026-01-01", 300)).toEqual([["Jan 1, 2026", 150, "middle"]]);
  expect(axis("2026-01-01", "2026-01-02", 600).map(([label]) => label)).toEqual(["Jan 1, 2026", "Jan 2, 2026"]);
  expect(axis("2020-01-01", "2026-01-01", 5000)).toHaveLength(6);
  expect(axis("2020-01-01", "2026-01-01", 20)).toHaveLength(2);
});

test("the range chart runs from the lowest to the highest with the mean between them", () => {
  const steps = [
    ["2026-01-05", 50],
    ["2026-01-20", 70],
    ["2026-02-03", 62],
    ["2026-02-21", 90],
    ["2026-04-02", 55],
  ].map(([timestamp, value], id) => ({ id, metric_type: "Heart Rate", timestamp: String(timestamp), value: Number(value), unit: "bpm" }));
  const ranges = valueRanges(trendPoints({ wearable_records: steps }), "month");
  const { container } = render(<RangeBands ranges={ranges} period="month" record="Heart Rate" unit="bpm" />);
  const { all, valueAt, pairs } = readOff(container);
  const seen = all(".point").map((mark) => {
    const [line, dot] = [mark.querySelector("line")!, mark.querySelector("circle")!];
    expect(number(line, "x1")).toBe(number(dot, "cx"));
    return [number(line, "y1"), number(dot, "cy"), number(line, "y2")].map((y) => Math.round(valueAt(y)));
  });
  expect(seen).toEqual([
    [50, 60, 70],
    [62, 76, 90],
    [55, 55, 55],
  ]);
  const edge = pairs(all("polygon.band")[0]!).map(([, y]) => Math.round(valueAt(y)));
  expect(edge).toEqual([70, 90, 55, 55, 62, 50]);
  expect(pairs(all("polyline.line")[0]!).map(([, y]) => Math.round(valueAt(y)))).toEqual([60, 76, 55]);
});

test("the height of a month's bar is its count, one kind on top of the other", () => {
  const counts = monthlyCounts({
    lab_results: ["2025-11-02", "2025-11-09", "2025-11-30", "2026-02-01"].map((lab_date, id) => ({ id, lab_date })),
    health_entries: ["2025-11-05", "2026-02-03", "2026-02-04"].map((entry_date, id) => ({ id, entry_date })),
  });
  const { container } = render(<MonthlyCounts counts={counts} />);
  const { all, valueAt } = readOff(container);
  const bars = all("rect[data-say]").map((bar) => ({
    say: (bar as SVGElement).dataset.say,
    from: Math.round(valueAt(number(bar, "y") + number(bar, "height"))),
    to: Math.round(valueAt(number(bar, "y"))),
    x: number(bar, "x"),
    width: number(bar, "width"),
  }));
  expect(bars.map(({ say, from, to }) => [say, from, to])).toEqual([
    ["Nov 2025: 1 health entry", 0, 1],
    ["Nov 2025: 3 lab results", 1, 4],
    ["Feb 2026: 2 health entries", 0, 2],
    ["Feb 2026: 1 lab result", 2, 3],
  ]);
  expect(bars[0]!.x).toBe(bars[1]!.x);
  const months = all(".axis > text").map((label) => [label.textContent, number(label, "x")] as const);
  expect(months.map(([label]) => label)).toEqual(["Nov 2025", "Dec 2025", "Jan 2026", "Feb 2026"]);
  const slot = months[1]![1] - months[0]![1];
  expect(bars[2]!.x - bars[0]!.x).toBeCloseTo(3 * slot);
  expect(bars[0]!.x + bars[0]!.width / 2).toBeCloseTo(months[0]![1] + slot / 2);
  expect(bars[2]!.x + bars[2]!.width).toBeLessThanOrEqual(600);
  expect(all(".chart-legend li").map((item) => item.textContent)).toEqual(["Lab results", "Health entries"]);
});

test("a medicine's bar runs from its first to its last day, and is dashed only without an end", () => {
  const rows = [
    { id: 1, name: "Amoxicillin", start_date: "2026-01-01", end_date: "2026-01-11", status: "Completed" },
    { id: 2, name: "Lisinopril", start_date: "2026-02-10", end_date: null, status: "Active" },
  ];
  const { container } = render(<MedicationTimeline spans={medicationSpans(rows, "2026-04-11")} />);
  const { all, dayAt } = readOff(container);
  const bars = all("rect.span");
  expect(bars.map((bar) => [dayAt(number(bar, "x")), dayAt(number(bar, "x") + number(bar, "width")), bar.classList.contains("span-open")])).toEqual([
    ["2026-01-01", "2026-01-11", false],
    ["2026-02-10", "2026-04-11", true],
  ]);
  const names = all("g[data-say] > text");
  expect(names.map((name) => name.textContent)).toEqual(["Amoxicillin", "Lisinopril"]);
  names.forEach((name, index) => {
    expect(number(bars[index]!, "y")).toBeGreaterThan(number(name, "y"));
    const below = names[index + 1] ?? all(".axis > text")[0]!;
    expect(number(bars[index]!, "y") + number(bars[index]!, "height")).toBeLessThan(number(below, "y") - 10);
  });
  expect(number(all("svg[role=img]")[0]!, "height")).toBeGreaterThan(number(all(".axis > text")[0]!, "y"));
  expect(screen.getByText("A dashed bar has no recorded end date.")).toBeInTheDocument();
});

test("a flag sits on the row of its own record, at its own date", () => {
  const rows = [lab(1, "2026-01-01", 1, { test_name: "Zinc", flag: "Low" }), lab(2, "2026-02-01", 1, { test_name: "Iron", flag: "" }), lab(3, "2026-03-01", 1, { test_name: "Zinc", flag: "High" })];
  const { container } = render(<FlagStrip marks={flagHistory({ lab_results: rows })} />);
  const { all, dayAt } = readOff(container);
  const lines = all("line.grid").map((line) => [line.parentElement?.querySelector("text")?.textContent, number(line, "y1")]);
  const marks = all(".point").map((mark) => centerOf(mark));
  expect(marks.map(([x, y]) => [dayAt(x), lines.find(([, at]) => at === y)?.[0]])).toEqual([
    ["2026-01-01", "Zinc"],
    ["2026-02-01", "Iron"],
    ["2026-03-01", "Zinc"],
  ]);
  expect(all(".chart-legend li").map((item) => item.textContent)).toEqual(["High", "Low", "Not flagged"]);
});

test("severity is drawn on a scale from 1 to 10", () => {
  const entries = [1, 6, 10].map((severity, id) => ({ id, title: "Headache", entry_date: `2026-01-0${id + 1}`, severity }));
  const { container } = render(<SeverityChart entries={severityPoints(entries)} />);
  const { all, valueAt, dayAt } = readOff(container);
  const marks = all(".point").map(centerOf);
  expect(marks.map(([x, y]) => [dayAt(x), Math.round(valueAt(y) * 100) / 100])).toEqual([
    ["2026-01-01", 1],
    ["2026-01-02", 6],
    ["2026-01-03", 10],
  ]);
});

test("a small chart goes up when the values go up and stays level when they do not", () => {
  const heights = (values: number[]) => {
    const points = trendPoints({ lab_results: values.map((value, id) => lab(id, `2026-01-0${id + 1}`, value)) });
    const { container, unmount } = render(<Sparkline title="Diabetes" points={points} />);
    const dots = [...container.querySelectorAll("circle.dot")].map((dot) => [number(dot, "cx"), number(dot, "cy")] as const);
    const tall = number(container.querySelector("svg")!, "height");
    unmount();
    return { dots, tall };
  };
  const { dots, tall } = heights([5, 9, 7]);
  expect(dots.map(([x]) => x)).toEqual([6, 300, 594]);
  expect(dots.map(([, y]) => y)).toEqual([tall - 6, 6, tall / 2]);
  expect(heights([5, 5]).dots.map(([, y]) => y)).toEqual([tall / 2, tall / 2]);
});

test("pointing at a chart reads the mark that is nearest", () => {
  const { container } = render(<TrendChart points={POINTS} />);
  const svg = container.querySelector("svg[role=img]")!;
  const box = (left: number, top: number, size: number) => ({ left, top, right: left + size, bottom: top + size, width: size, height: size }) as DOMRect;
  vi.spyOn(svg, "getBoundingClientRect").mockReturnValue(box(0, 0, 600));
  [...container.querySelectorAll(".point")].forEach((mark, index) => vi.spyOn(mark, "getBoundingClientRect").mockReturnValue(box(index * 20, 100, 30)));
  const reads = (clientX: number, clientY: number) => {
    fireEvent(svg, new MouseEvent("pointermove", { bubbles: true, clientX, clientY }));
    return container.querySelector(".reading")!.textContent;
  };
  expect(reads(2, 110)).toBe("Jan 10, 2025: 180 mg/dL. Source flag: High");
  expect(reads(38, 110)).toBe("Mar 1, 2025: 40 mg/dL. Source flag: Low");
  expect(reads(500, 500)).toBe("Jul 2, 2026: 95 mg/dL. Source flag: Normal");
  const near = container.querySelector(".near")!;
  expect(["x", "y", "width", "height"].map((name) => number(near, name))).toEqual([116, 96, 38, 38]);
});

test("the chart opens on a record whose newest result the source flagged", () => {
  const rows = [lab(1, "2026-01-01", 5, { test_name: "Iron", flag: "High" }), lab(2, "2026-02-01", 5, { test_name: "Iron" }), lab(3, "2026-01-01", 5, { test_name: "Zinc", flag: "Low" })];
  const { unmount } = render(<RecordTrend points={trendPoints({ lab_results: rows })} label="Chart" />);
  expect(screen.getByRole("combobox", { name: "Chart" })).toHaveValue("Zinc");
  fireEvent.change(screen.getByRole("combobox", { name: "Chart" }), { target: { value: "Iron" } });
  expect(screen.getByRole("img", { name: /^Line chart of Iron, mg\/dL: 2 readings from/ })).toBeInTheDocument();
  unmount();
  render(<RecordTrend points={trendPoints({ lab_results: rows.slice(0, 2) })} label="Chart" />);
  expect(screen.getByRole("combobox", { name: "Chart" })).toHaveValue("Iron");
});

function resultChart(points: Point[], rows: object[], chosen: number, pressures: object[] = []) {
  const [found] = testsOf(rows as never, pressures as never);
  const onMove = vi.fn();
  const readings = found!.readings;
  const { container } = render(<ResultChart name={found!.name} unit={found!.unit} readings={readings} chosen={chosen} time={dayNumber(readings[chosen]!.date)} onMove={onMove} />);
  return { container, onMove, readings, points };
}

test("a result page draws every result, its range and the chosen date where they belong", () => {
  const { container } = resultChart(POINTS, LABS, 2);
  const { all, valueAt, dayAt } = readOff(container);
  const marks = all(".point").map(centerOf);
  expect(marks.map(([x, y]) => [dayAt(x), Number(valueAt(y).toFixed(6))])).toEqual(LABS.map((row) => [row.lab_date, row.numeric_value]));
  const halo = all(".halo")[0]!;
  expect([dayAt(number(halo, "cx")), Math.round(valueAt(number(halo, "cy")))]).toEqual(["2025-12-31", 128]);
  expect(dayAt(number(all(".cursor")[0]!, "x1"))).toBe("2025-12-31");
  const bands = all(".band").map((band) => [valueAt(number(band, "y") + number(band, "height")), valueAt(number(band, "y"))].map(Math.round));
  expect(bands).toEqual([
    [0, 130],
    [50, 130],
    [50, 100],
  ]);
});

test("both numbers of a blood pressure are drawn", () => {
  const taken = (id: number, side: string, day: string, value: number) => ({ id, metric_type: `Blood Pressure ${side}`, timestamp: `${day}T08:00:00`, value, unit: "mmHg" });
  const rows = [taken(1, "Systolic", "2026-01-01", 150), taken(2, "Diastolic", "2026-01-01", 95), taken(3, "Systolic", "2026-02-01", 120), taken(4, "Diastolic", "2026-02-01", 80)];
  const { container } = resultChart([], [], 1, rows);
  const { all, valueAt, pairs } = readOff(container);
  expect(all("polyline.line").map((line) => pairs(line).map(([, y]) => Math.round(valueAt(y))))).toEqual([
    [150, 120],
    [95, 80],
  ]);
  expect(all(".halo").map((halo) => Math.round(valueAt(number(halo, "cy"))))).toEqual([120, 80]);
  expect(screen.getAllByRole("button").map((button) => button.getAttribute("aria-pressed"))).toEqual(["false", "true"]);
});

test("touching the chart or pressing an arrow goes to the nearest result", () => {
  const { container, onMove } = resultChart(POINTS, LABS, 2);
  const { all } = readOff(container);
  const places = all(".point").map((mark) => centerOf(mark)[0]);
  const svg = container.querySelector("svg")!;
  places.forEach((place, index) => {
    fireEvent(svg, new MouseEvent("pointerdown", { bubbles: true, clientX: place + 1 }));
    expect(onMove).toHaveBeenLastCalledWith(dayNumber(LABS[index]!.lab_date));
  });
  const slider = screen.getByRole("slider");
  for (const [key, day] of [["ArrowLeft", "2025-03-01"], ["ArrowDown", "2025-03-01"], ["ArrowRight", "2026-04-02"], ["ArrowUp", "2026-04-02"]] as const) {
    fireEvent.keyDown(slider, { key });
    expect(onMove).toHaveBeenLastCalledWith(dayNumber(day));
  }
  onMove.mockClear();
  fireEvent.keyDown(slider, { key: "Tab" });
  expect(onMove).not.toHaveBeenCalled();
});

test("a result with no range, or only one end of it, has no shaded band and says what is known", () => {
  const rows = [lab(1, "2026-01-01", 80, { reference_high: 130 }), lab(2, "2026-02-01", 90, { reference_low: 50 }), lab(3, "2026-03-01", 85)];
  const { container, unmount } = render(<TrendChart points={trendPoints({ lab_results: rows })} />);
  expect(container.querySelector(".band")).toBeNull();
  expect(screen.queryByText(/The shaded band is/)).toBeNull();
  const cells = screen.getAllByRole("row").slice(1).map((row) => row.textContent);
  expect(cells.filter((text) => text.includes("up to 130"))).toHaveLength(1);
  expect(cells.filter((text) => text.includes("from 50"))).toHaveLength(1);
  unmount();
  const second = resultChart([], rows, 0);
  expect(second.container.querySelector(".band")).toBeNull();
});

test("a chart of nothing draws nothing", () => {
  for (const chart of [<TrendChart key="t" points={[]} />, <MedicationTimeline key="m" spans={[]} />, <MonthlyCounts key="c" counts={[]} />, <SeverityChart key="s" entries={[]} />, <Sparkline key="p" title="None" points={[]} />]) {
    const { container, unmount } = render(chart);
    expect(container.querySelector("svg")).toBeNull();
    unmount();
  }
});

test("the chart uses its whole height, from the lowest number on the axis to the highest", () => {
  const y = valueScale([50, 60, 70, 80, 90], 10, 210);
  expect([50, 70, 90].map(y)).toEqual([210, 110, 10]);
});

test("on a result page the shaded range changes halfway between two results and fits the chart", () => {
  const rows = [lab(1, "2026-01-01", 95, { reference_low: 50, reference_high: 130 }), lab(2, "2026-02-01", 96, { reference_low: 60, reference_high: 120 }), lab(3, "2026-03-01", 97), lab(4, "2026-04-01", 98, { reference_low: 70, reference_high: 110 })];
  const { container } = resultChart([], rows, 0);
  const { all, grid, valueAt } = readOff(container);
  const marks = all(".point").map((mark) => centerOf(mark)[0]);
  const halfway = (index: number) => (marks[index]! + marks[index + 1]!) / 2;
  const bands = all(".band").map((band) => [number(band, "x"), number(band, "x") + number(band, "width")] as const);
  expect(bands[0]![0]).toBeLessThan(marks[0]!);
  expect(bands[0]![1]).toBeCloseTo(halfway(0));
  expect(bands[1]![0]).toBeCloseTo(halfway(0));
  expect(bands[1]![1]).toBeCloseTo(halfway(1));
  expect(bands[2]![0]).toBeCloseTo(halfway(2));
  expect(bands[2]![1]).toBeGreaterThan(marks[3]!);
  const reach = all(".band").map((band) => [valueAt(number(band, "y") + number(band, "height")), valueAt(number(band, "y"))].map(Math.round));
  expect(reach).toEqual([
    [50, 130],
    [60, 120],
    [70, 110],
  ]);
  expect(Math.min(...grid.map(([, value]) => value))).toBeLessThanOrEqual(50);
  expect(Math.max(...grid.map(([, value]) => value))).toBeGreaterThanOrEqual(130);
});

test("each blood pressure has a mark for both of its numbers, and a lab result has one", () => {
  const taken = (id: number, side: string, day: string, value: number) => ({ id, metric_type: `Blood Pressure ${side}`, timestamp: day, value, unit: "mmHg" });
  const pressures = [taken(1, "Systolic", "2026-01-01", 150), taken(2, "Diastolic", "2026-01-01", 95), taken(3, "Systolic", "2026-02-01", 120), taken(4, "Diastolic", "2026-02-01", 80)];
  const shapes = (container: HTMLElement) => [...container.querySelectorAll(".point")].map((mark) => mark.querySelectorAll("circle, path").length);
  const both = resultChart([], [], 0, pressures).container;
  const one = resultChart([], LABS.slice(0, 2), 0).container;
  expect(shapes(both)).toEqual([2, 2]);
  expect(shapes(one)).toEqual([1, 1]);
});

test("the table names each flag, says when there is none, and explains flags only for lab results", () => {
  const { unmount } = render(<RecordTrend points={trendPoints({ lab_results: [lab(2, "2026-02-01", 5, { flag: "" }), lab(1, "2026-01-01", 6, { flag: "High" })] })} label="Chart" />);
  expect(screen.getAllByRole("row").slice(1).map((row) => row.textContent)).toEqual(expect.arrayContaining([expect.stringContaining("Not flagged"), expect.stringContaining("High")]));
  const said = screen.getByText(/flag/i, { selector: "p.quiet:not(.small)" }).textContent;
  unmount();
  render(<RecordTrend points={trendPoints({ wearable_records: [{ id: 1, metric_type: "Steps", timestamp: "2026-01-01", value: 5, unit: "steps" }] })} label="Chart" />);
  expect(screen.queryByText(said!)).toBeNull();
});

test("the chart to open first is chosen by the newest result, in whatever order the results arrive", () => {
  const rows = [lab(3, "2026-03-01", 5, { test_name: "Zinc", flag: "Low" }), lab(1, "2026-01-01", 5, { test_name: "Iron", flag: "High" }), lab(4, "2026-04-01", 5, { test_name: "Iron", flag: "Normal" }), lab(2, "2026-01-02", 5, { test_name: "Zinc" })];
  for (const order of [rows, rows.toReversed()]) {
    const { unmount } = render(<RecordTrend points={trendPoints({ lab_results: order })} label="Chart" />);
    expect(screen.getByRole("combobox", { name: "Chart" })).toHaveValue("Zinc");
    unmount();
  }
});
