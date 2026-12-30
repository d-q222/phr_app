// What the charts draw. Nothing here interprets a number.
import type { HealthRecord, Value } from "../api/client";
import { clockOf, dayNumber, dayOf, formatDate } from "../format";

export type Records = Record<string, HealthRecord[]>;

export const DATE_FIELDS: Record<string, string> = {
  lab_results: "lab_date",
  medications: "start_date",
  wearable_records: "timestamp",
  health_entries: "entry_date",
};
const NAME_FIELDS: Record<string, string> = {
  lab_results: "test_name",
  medications: "name",
  wearable_records: "metric_type",
  health_entries: "title",
};
export const TABLE_LABELS: Record<string, string> = {
  lab_results: "Lab results",
  medications: "Medications",
  wearable_records: "Wearable records",
  health_entries: "Health entries",
};
const VALUE_FIELDS: Record<string, string> = { lab_results: "numeric_value", wearable_records: "value" };

export type Point = {
  date: string;
  time: number;
  value: number;
  record: string;
  unit: string;
  /** Empty when the source gave none. That is an absence, never "normal". */
  flag: string;
  table: string;
  id: number;
  low: number | null;
  high: number | null;
};

const NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)(e[+-]?\d+)?$/i;

/** A finite number, or null. An empty value is not zero. */
export function numberOf(value: Value | undefined): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  const text = String(value ?? "").trim();
  return NUMBER.test(text) && Number.isFinite(Number(text)) ? Number(text) : null;
}

/** The wall clock as written. An offset is dropped, not applied, so a reading never changes day. */
export function timeOf(value: Value | undefined): number | null {
  const day = dayOf(value);
  return day === null ? null : dayNumber(day) + clockOf(value);
}

const text = (value: Value | undefined) => String(value ?? "").trim();

// The row id breaks ties because the API lists newest rows first, which would swap "first" and "latest".
const inOrder = (a: Point, b: Point) => a.time - b.time || a.table.localeCompare(b.table) || a.id - b.id;

export function trendPoints(records: Records): Point[] {
  const points: Point[] = [];
  for (const [table, rows] of Object.entries(records)) {
    const valueField = VALUE_FIELDS[table];
    if (!valueField) continue;
    for (const row of rows) {
      const date = row[DATE_FIELDS[table]!];
      const time = timeOf(date);
      const value = numberOf(row[valueField]);
      if (time === null || value === null) continue;
      points.push({
        date: String(date),
        time,
        value,
        record: text(row[NAME_FIELDS[table]!]),
        unit: text(row.unit),
        flag: table === "lab_results" ? text(row.flag) : "",
        table,
        id: numberOf(row.id) ?? 0,
        low: numberOf(row.reference_low),
        high: numberOf(row.reference_high),
      });
    }
  }
  return points.sort(inOrder);
}

export function missingNumbers(table: string, rows: HealthRecord[]): number {
  const field = VALUE_FIELDS[table];
  return field ? rows.filter((row) => numberOf(row[field]) === null).length : 0;
}

export function undatedCount(records: Records): number {
  return Object.entries(records).reduce((count, [table, rows]) => {
    const field = DATE_FIELDS[table];
    return field ? count + rows.filter((row) => !dayOf(row[field])).length : count;
  }, 0);
}

/** The latest day across every linked record, not only the numeric ones. */
export function latestDay(records: Records): string | null {
  const days = Object.entries(records).flatMap(([table, rows]) => rows.map((row) => dayOf(row[DATE_FIELDS[table] ?? ""])));
  return days.filter((day) => day !== null).sort().at(-1) ?? null;
}

/** One group per record name and unit: different units never share a line or a scale. */
export function bySeries(points: Point[]): Point[][] {
  const groups = new Map<string, Point[]>();
  for (const point of points) {
    const key = JSON.stringify([point.record, point.unit]);
    groups.set(key, [...(groups.get(key) ?? []), point]);
  }
  return [...groups.keys()].sort().map((key) => groups.get(key)!);
}

export type Mark = { record: string; date: string; time: number; flag: string };

export function flagHistory(records: Records): Mark[] {
  const marks: Mark[] = [];
  for (const [table, rows] of Object.entries(records)) {
    if (!DATE_FIELDS[table]) continue;
    for (const row of rows) {
      const date = row[DATE_FIELDS[table]];
      const time = timeOf(date);
      if (time === null) continue;
      marks.push({ record: text(row[NAME_FIELDS[table]!]), date: String(date), time, flag: table === "lab_results" ? text(row.flag) : "" });
    }
  }
  return marks.sort((a, b) => a.time - b.time || a.record.localeCompare(b.record));
}

export type MonthCount = { month: string; type: string; count: number };

export function monthlyCounts(records: Records): MonthCount[] {
  const counts = new Map<string, MonthCount>();
  for (const [table, rows] of Object.entries(records)) {
    const field = DATE_FIELDS[table];
    if (!field) continue;
    for (const row of rows) {
      const month = dayOf(row[field])?.slice(0, 7);
      if (!month) continue;
      const type = TABLE_LABELS[table]!;
      const found = counts.get(`${month} ${type}`);
      if (found) found.count += 1;
      else counts.set(`${month} ${type}`, { month, type, count: 1 });
    }
  }
  return [...counts.values()].sort((a, b) => a.month.localeCompare(b.month) || a.type.localeCompare(b.type));
}

export type FirstLatest = { record: string; unit: string; first: Point; latest: Point; change: number | null; results: number };

/** Round no more coarsely than the readings were written, so a mean never leaves their range. */
function roundLike(value: number, readings: number[], extra = 0): number {
  const places = Math.max(2, ...readings.map((reading) => (String(reading).split(".")[1]?.length ?? 0) + extra));
  if (Math.abs(value) < Math.max(...readings.map(Math.abs)) * 1e-9) return 0; // what is left of adding decimals
  const rounded = Number(value.toFixed(Math.min(places, 12)));
  return Math.abs(rounded - value) > Math.abs(value) * 0.05 ? Number(value.toPrecision(3)) : rounded;
}

export function firstLatest(points: Point[]): FirstLatest[] {
  const names = [...new Set(points.map((point) => point.record))].sort();
  return names.map((record) => {
    const group = points.filter((point) => point.record === record).sort(inOrder);
    const first = group[0]!;
    const latest = group.at(-1)!;
    // A blank unit counts as its own: a bare 232 is no more comparable with 93 kg than 232 lb is.
    const comparable = new Set(group.map((point) => point.unit)).size <= 1;
    return {
      record,
      unit: comparable ? latest.unit : "Mixed units",
      first,
      latest,
      change: comparable ? roundLike(latest.value - first.value, [latest.value, first.value]) : null,
      results: group.length,
    };
  });
}

export type Period = "month" | "quarter" | "year";
const PERIODS: Period[] = ["month", "quarter", "year"];
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function periodStart(time: number, period: Period): number {
  const date = new Date(time);
  const month = date.getUTCMonth();
  return Date.UTC(date.getUTCFullYear(), period === "month" ? month : period === "quarter" ? month - (month % 3) : 0, 1);
}

export function periodLabel(time: number, period: Period): string {
  const date = new Date(periodStart(time, period)); // an axis mark can fall anywhere in its period
  const year = date.getUTCFullYear();
  const month = date.getUTCMonth();
  if (period === "year") return String(year);
  if (period === "month") return `${MONTH_NAMES[month]} ${year}`;
  return `${MONTH_NAMES[month]} to ${MONTH_NAMES[month + 2]} ${year}`;
}

export type Range = { start: number; minimum: number; maximum: number; average: number };

/** Lowest, highest and mean per period, for the points of one series. */
export function valueRanges(points: Point[], period: Period): Range[] {
  const buckets = new Map<number, number[]>();
  for (const point of points) {
    const start = periodStart(point.time, period);
    buckets.set(start, [...(buckets.get(start) ?? []), point.value]);
  }
  return [...buckets]
    .sort(([a], [b]) => a - b)
    .map(([start, values]) => ({
      start,
      minimum: Math.min(...values),
      maximum: Math.max(...values),
      average: roundLike(values.reduce((sum, value) => sum + value, 0) / values.length, values, 1),
    }));
}

/** The finest period holding two or more readings, so a sparse series still shows a spread. */
export function rangePeriod(points: Point[]): Period | null {
  return PERIODS.find((period) => valueRanges(points, period).length < points.length) ?? null;
}

/** The series with a spread to show, densest first. */
export function seriesWithRange(points: Point[]): Point[][] {
  return bySeries(points)
    .filter((series) => rangePeriod(series) !== null)
    .sort((a, b) => b.length - a.length);
}

export type Span = { name: string; start: number; end: number; status: string; openEnded: boolean; startLabel: string; endLabel: string };

/** `asOf` is only where an open bar stops being drawn. It is never shown as a recorded end. */
export function medicationSpans(rows: HealthRecord[], asOf: string): Span[] {
  const spans: Span[] = [];
  for (const row of rows) {
    const start = timeOf(row.start_date);
    if (start === null) continue;
    const end = timeOf(row.end_date);
    spans.push({
      name: text(row.name),
      start,
      end: Math.max(start, end ?? dayNumber(asOf)),
      status: text(row.status) || "Not recorded",
      openEnded: end === null,
      startLabel: formatDate(row.start_date),
      endLabel: end !== null ? formatDate(row.end_date) : text(row.end_date) ? `End date could not be read: ${text(row.end_date)}` : "No end date recorded",
    });
  }
  return spans.sort((a, b) => a.start - b.start || a.name.localeCompare(b.name));
}

export type Severity = { date: string; time: number; severity: number; title: string; bodyPart: string; note: string };

/** Entries with a readable date and a whole severity on the 1 to 10 scale the form uses. */
export function severityPoints(rows: HealthRecord[]): Severity[] {
  const points: Severity[] = [];
  for (const row of rows) {
    const time = timeOf(row.entry_date);
    const severity = numberOf(row.severity);
    if (time === null || severity === null || !Number.isInteger(severity) || severity < 1 || severity > 10) continue;
    points.push({ date: String(row.entry_date), time, severity, title: text(row.title), bodyPart: text(row.body_part), note: text(row.note) });
  }
  return points.sort((a, b) => a.time - b.time);
}

/** Rows with a severity written down that the chart cannot place. */
export function uncharted(rows: HealthRecord[]): number {
  return rows.filter((row) => text(row.severity)).length - severityPoints(rows).length;
}

/** Case, spacing and punctuation aside, as condition_config.py matches names. */
const normalName = (value: Value | undefined) =>
  text(value)
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();

/** The one measurement commonly followed for a condition. */
export function headlinePoints(condition: { headline_table?: string | null; headline_record?: string | null; records: Records }): Point[] {
  const table = condition.headline_table;
  if (!table) return [];
  const wanted = normalName(condition.headline_record);
  return trendPoints({ [table]: condition.records[table] ?? [] }).filter((point) => normalName(point.record) === wanted);
}

/** The first and last moment across everything drawn together, or undefined when there is none. */
export function timeDomain(times: number[]): [number, number] | undefined {
  return times.length ? [times.reduce((a, b) => Math.min(a, b)), times.reduce((a, b) => Math.max(a, b))] : undefined;
}
