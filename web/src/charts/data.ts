import type { HealthRecord, Value } from "../api/client";
import { countOf, dayInWords, dayNumber, dayOf, formatDate, isFlagged, timeOf } from "../format";

export type Records = Record<string, HealthRecord[]>;

const DATE_FIELDS: Record<string, string> = {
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
  flag: string;
  table: string;
  id: number;
  low: number | null;
  high: number | null;
};

const NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)(e[+-]?\d+)?$/i;

export function numberOf(value: Value | undefined): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  const text = String(value ?? "").trim();
  return NUMBER.test(text) && Number.isFinite(Number(text)) ? Number(text) : null;
}

const text = (value: Value | undefined) => String(value ?? "").trim();

const inOrder = (a: Point, b: Point) => a.time - b.time || a.table.localeCompare(b.table) || a.id - b.id;

function underOneName<T extends { record: string }>(oldestFirst: T[]): T[] {
  const newest = new Map(oldestFirst.map((item) => [item.record.toLowerCase(), item.record]));
  return oldestFirst.map((item) => ({ ...item, record: newest.get(item.record.toLowerCase()) ?? item.record }));
}

export function trendPoints(records: Records): Point[] {
  const points: Point[] = [];
  for (const [table, rows] of Object.entries(records)) {
    const valueField = VALUE_FIELDS[table];
    const dateField = DATE_FIELDS[table];
    const nameField = NAME_FIELDS[table];
    if (!valueField || !dateField || !nameField) continue;
    for (const row of rows) {
      const date = row[dateField];
      const time = timeOf(date);
      const value = numberOf(row[valueField]);
      if (time === null || value === null) continue;
      points.push({
        date: String(date),
        time,
        value,
        record: text(row[nameField]),
        unit: text(row.unit),
        flag: table === "lab_results" ? text(row.flag) : "",
        table,
        id: numberOf(row.id) ?? 0,
        low: numberOf(row.reference_low),
        high: numberOf(row.reference_high),
      });
    }
  }
  return underOneName(points.toSorted(inOrder));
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

export function latestDay(records: Records): string | null {
  const days = Object.entries(records).flatMap(([table, rows]) => rows.map((row) => dayOf(row[DATE_FIELDS[table] ?? ""])));
  return days.filter((day) => day !== null).toSorted().at(-1) ?? null;
}

export type Series = [Point, ...Point[]];

export function bySeries(points: Point[]): Series[] {
  const groups = new Map<string, Series>();
  for (const point of points) {
    const key = JSON.stringify([point.record, point.unit]);
    const group = groups.get(key);
    if (group) group.push(point);
    else groups.set(key, [point]);
  }
  return [...groups].toSorted(([a], [b]) => (a < b ? -1 : 1)).map(([, group]) => group);
}

export type Mark = { record: string; date: string; time: number; flag: string };

export function flagHistory(records: Records): Mark[] {
  const marks: Mark[] = [];
  for (const [table, rows] of Object.entries(records)) {
    const dateField = DATE_FIELDS[table];
    const nameField = NAME_FIELDS[table];
    if (!dateField || !nameField) continue;
    for (const row of rows) {
      const date = row[dateField];
      const time = timeOf(date);
      if (time === null) continue;
      marks.push({ record: text(row[nameField]), date: String(date), time, flag: table === "lab_results" ? text(row.flag) : "" });
    }
  }
  return underOneName(marks.toSorted((a, b) => a.time - b.time || a.record.localeCompare(b.record)));
}

export type MonthCount = { month: string; type: string; count: number };

export function monthlyCounts(records: Records): MonthCount[] {
  const counts = new Map<string, MonthCount>();
  for (const [table, rows] of Object.entries(records)) {
    const field = DATE_FIELDS[table];
    const type = TABLE_LABELS[table];
    if (!field || !type) continue;
    for (const row of rows) {
      const month = dayOf(row[field])?.slice(0, 7);
      if (!month) continue;
      const found = counts.get(`${month} ${type}`);
      if (found) found.count += 1;
      else counts.set(`${month} ${type}`, { month, type, count: 1 });
    }
  }
  return [...counts.values()].toSorted((a, b) => a.month.localeCompare(b.month) || a.type.localeCompare(b.type));
}

export type FirstLatest = { record: string; unit: string; first: Point; latest: Point; change: number | null; results: number };

function roundLike(value: number, readings: number[], extra = 0): number {
  const places = Math.max(2, ...readings.map((reading) => (String(reading).split(".")[1]?.length ?? 0) + extra));
  if (Math.abs(value) < Math.max(...readings.map(Math.abs)) * 1e-9) return 0;
  const rounded = Number(value.toFixed(Math.min(places, 12)));
  return Math.abs(rounded - value) > Math.abs(value) * 0.05 ? Number(value.toPrecision(3)) : rounded;
}

export function firstLatest(points: Point[]): FirstLatest[] {
  const names = [...new Set(points.map((point) => point.record))].toSorted();
  return names.flatMap((record) => {
    const group = points.filter((point) => point.record === record).toSorted(inOrder);
    const first = group[0];
    const latest = group.at(-1);
    if (!first || !latest) return [];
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

export function periodStart(time: number, period: Period): number {
  const date = new Date(time);
  const month = date.getUTCMonth();
  return Date.UTC(date.getUTCFullYear(), period === "month" ? month : period === "quarter" ? month - (month % 3) : 0, 1);
}

export function periodLabel(time: number, period: Period): string {
  const date = new Date(periodStart(time, period));
  const year = date.getUTCFullYear();
  const month = date.getUTCMonth();
  if (period === "year") return String(year);
  if (period === "month") return `${MONTH_NAMES[month]} ${year}`;
  return `${MONTH_NAMES[month]} to ${MONTH_NAMES[month + 2]} ${year}`;
}

export type Range = { start: number; minimum: number; maximum: number; average: number };

export function valueRanges(points: Point[], period: Period): Range[] {
  const buckets = new Map<number, number[]>();
  for (const point of points) {
    const start = periodStart(point.time, period);
    buckets.set(start, [...(buckets.get(start) ?? []), point.value]);
  }
  return [...buckets]
    .toSorted(([a], [b]) => a - b)
    .map(([start, values]) => ({
      start,
      minimum: Math.min(...values),
      maximum: Math.max(...values),
      average: roundLike(values.reduce((sum, value) => sum + value, 0) / values.length, values, 1),
    }));
}

export function rangePeriod(points: Point[]): Period | null {
  return PERIODS.find((period) => valueRanges(points, period).length < points.length) ?? null;
}

export function seriesWithRange(points: Point[]): Series[] {
  return bySeries(points)
    .filter((series) => rangePeriod(series) !== null)
    .toSorted((a, b) => b.length - a.length);
}

export type Span = { name: string; start: number; end: number; status: string; openEnded: boolean; startLabel: string; endLabel: string };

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
  return spans.toSorted((a, b) => a.start - b.start || a.name.localeCompare(b.name));
}

export type Severity = { date: string; time: number; severity: number; title: string; bodyPart: string; note: string };

export function severityPoints(rows: HealthRecord[]): Severity[] {
  const points: Severity[] = [];
  for (const row of rows) {
    const time = timeOf(row.entry_date);
    const severity = numberOf(row.severity);
    if (time === null || severity === null || !Number.isInteger(severity) || severity < 1 || severity > 10) continue;
    points.push({ date: String(row.entry_date), time, severity, title: text(row.title), bodyPart: text(row.body_part), note: text(row.note) });
  }
  return points.toSorted((a, b) => a.time - b.time);
}

export function uncharted(rows: HealthRecord[]): number {
  return rows.filter((row) => text(row.severity)).length - severityPoints(rows).length;
}

export const normalName = (value: Value | undefined) =>
  text(value)
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();

export function headlinePoints(condition: { headline_table?: string | null; headline_record?: string | null; records: Records }): Point[] {
  const table = condition.headline_table;
  if (!table) return [];
  const wanted = normalName(condition.headline_record);
  return trendPoints({ [table]: condition.records[table] ?? [] }).filter((point) => normalName(point.record) === wanted);
}

export function timeDomain(times: number[]): [number, number] | undefined {
  return times.length ? [times.reduce((a, b) => Math.min(a, b)), times.reduce((a, b) => Math.max(a, b))] : undefined;
}

export type Reading = Point & { text: string; note: string; lower: number | null };
export type Test = { name: string; title: string; table: "lab_results" | "wearable_records"; unit: string; flag: string; latest: HealthRecord; latestText: string; latestDate: Value; readings: Reading[]; others: number; rows: HealthRecord[] };

const SYSTOLIC = "Blood Pressure Systolic";
const DIASTOLIC = "Blood Pressure Diastolic";
const PRESSURE = "Blood pressure";

function joinPressure(rows: HealthRecord[]): HealthRecord[] {
  const measured = rows.filter((row) => numberOf(row.value) !== null);
  const pairs = [...Map.groupBy(measured, (row) => `${text(row.timestamp)} ${text(row.unit)}`).values()].flatMap((taken) => {
    const [upper, lower] = [SYSTOLIC, DIASTOLIC].map((metric) => taken.filter((row) => row.metric_type === metric));
    return upper?.length === 1 && lower?.length === 1 ? [[upper[0], lower[0]] as const] : [];
  });
  const lowerOf = new Map(pairs);
  const paired = new Set(lowerOf.values());
  return rows.flatMap((row): HealthRecord[] => {
    if (paired.has(row)) return [];
    const pair = lowerOf.get(row);
    return pair ? [{ ...row, metric_type: PRESSURE, lower: pair.value ?? null, result_value: `${row.value}/${pair.value}` }] : [row];
  });
}

function testOf(table: Test["table"], rows: HealthRecord[]): Test | null {
  const dateField = DATE_FIELDS[table] ?? "";
  const ordered = rows.toSorted((a, b) => (timeOf(a[dateField]) ?? -Infinity) - (timeOf(b[dateField]) ?? -Infinity) || Number(a.id) - Number(b.id));
  const latest = ordered.at(-1);
  if (!latest) return null;
  const textOf = (row: HealthRecord) => text(row.result_value) || text(row.numeric_value ?? row.value);
  const unit = text(latest.unit);
  const byId = new Map(ordered.map((row) => [row.id, row]));
  const points = trendPoints({ [table]: ordered });
  const readings = points.flatMap((point) => {
    const row = byId.get(point.id) ?? {};
    return point.unit === unit ? [{ ...point, text: textOf(row), note: text(row.notes), lower: numberOf(row.lower) }] : [];
  });
  const name = text(latest[NAME_FIELDS[table] ?? ""]);
  return {
    name,
    title: name,
    table,
    unit,
    flag: table === "lab_results" ? text(latest.flag) : "",
    latest,
    latestText: textOf(latest),
    latestDate: latest[dateField] ?? null,
    readings,
    others: ordered.length - readings.length,
    rows: ordered.toReversed(),
  };
}

export const atHome = (name: string) => `${name}, at home`;

export function testsOf(labs: HealthRecord[], wearables: HealthRecord[]): Test[] {
  const tests = ([["lab_results", labs], ["wearable_records", joinPressure(wearables)]] as const).flatMap(([table, rows]) => {
    const groups = new Map<string, HealthRecord[]>();
    for (const row of rows) {
      const name = text(row[NAME_FIELDS[table] ?? ""]).toLowerCase();
      groups.set(name, [...(groups.get(name) ?? []), row]);
    }
    return [...groups.values()].flatMap((group) => testOf(table, group) ?? []).toSorted((a, b) => a.name.localeCompare(b.name));
  });
  const fromLabs = new Set(tests.filter((test) => test.table === "lab_results").map((test) => test.name.toLowerCase()));
  for (const test of tests) if (test.table === "wearable_records" && fromLabs.has(test.name.toLowerCase())) test.title = atHome(test.name);
  return tests;
}

function comparedWith(now: Reading, then: Reading): string {
  if (numberOf(now.text) !== now.value || numberOf(then.text) !== then.value) return `It was ${then.text} on ${dayInWords(then.date)}`;
  const change = roundLike(now.value - then.value, [now.value, then.value]);
  const by = change === 0 ? "The same as" : `${Math.abs(change).toLocaleString("en-US")} ${change < 0 ? "lower" : "higher"} than`;
  return `${by} on ${dayInWords(then.date)}`;
}

export function changeWords(readings: Reading[], index: number): string {
  const now = readings[index];
  const first = readings[0];
  const before = readings[index - 1];
  if (!now || !first) return "";
  if (!before) return readings.length > 1 ? "The first result in the record." : "The only result in the record.";
  const parts = [comparedWith(now, before), ...(index > 1 ? [comparedWith(now, first)] : [])];
  return parts.map((part) => `${part}.`).join(" ");
}

export function readingAt(readings: Reading[], time: number): number {
  return Math.max(0, readings.findLastIndex((reading) => dayNumber(reading.date) <= time));
}

export type Happening = { time: number; date: string; text: string };
const NEAR = 14 * 86_400_000;

export function happeningsNear(medicines: HealthRecord[], entries: HealthRecord[], time: number): Happening[] {
  const all = [
    ...medicines.flatMap((row) => [
      { date: row.start_date, text: `Started ${text(row.name)}` },
      { date: row.end_date, text: `Last day of ${text(row.name)}` },
    ]),
    ...entries.map((row) => ({ date: row.entry_date, text: text(row.title) })),
  ];
  return all
    .flatMap(({ date, text: what }) => {
      const day = dayOf(date);
      return day && Math.abs(dayNumber(day) - time) <= NEAR ? [{ time: dayNumber(day), date: day, text: what }] : [];
    })
    .toSorted((a, b) => a.time - b.time || a.text.localeCompare(b.text));
}

const withUnit = ({ value, unit }: Point) => `${value.toLocaleString("en-US")}${unit && ` ${unit}`}`;

function rangeWords({ value, low, high }: Point): string {
  if (low === null && high === null) return "";
  const range = low === null ? `up to ${high}` : high === null ? `from ${low}` : `${low} to ${high}`;
  const place = low !== null && value < low ? "Below" : high !== null && value > high ? "Above" : "Inside";
  return ` ${place} the range recorded with it, ${range}.`;
}

export function trendWords(points: Point[]): string {
  const now = points.at(-1);
  const before = points.at(-2);
  if (!now) return "";
  const change = before ? roundLike(now.value - before.value, [now.value, before.value]) : 0;
  const compared = !before ? "" : change === 0 ? `, the same as on ${dayInWords(before.date)}` : `, ${change < 0 ? "down" : "up"} from ${withUnit(before)} on ${dayInWords(before.date)}`;
  const flagged = isFlagged(now.flag) ? ` The source flagged it ${now.flag}.` : "";
  return `Newest: ${withUnit(now)} on ${dayInWords(now.date)}${compared}.${rangeWords(now)}${flagged}`;
}

export function spanWords(spans: Span[]): string {
  const open = spans.filter((span) => span.openEnded).length;
  return `${countOf(spans.length, "medicine")} recorded. ${open === 0 ? "No end date is missing" : countOf(open, "has no end date", "have no end date")}.`;
}

export function flagWords(marks: Mark[]): string {
  const flagged = marks.filter((mark) => isFlagged(mark.flag));
  const newest = flagged.at(-1);
  if (!newest) return "The source flagged none of these records. That is not the same as every result being fine.";
  return `The source flagged ${flagged.length} of ${countOf(marks.length, "record")}. The newest is ${newest.record}, ${newest.flag}, on ${dayInWords(newest.date)}.`;
}

export function countWords(counts: MonthCount[]): string {
  const months = new Map<string, number>();
  for (const { month, count } of counts) months.set(month, (months.get(month) ?? 0) + count);
  const totals = [...months.values()];
  return `${countOf(totals.reduce((sum, count) => sum + count, 0), "record")} in all, and never more than ${Math.max(...totals)} in one month.`;
}

export function spreadWords(ranges: Range[], period: Period): string {
  const widest = ranges.toSorted((a, b) => b.maximum - b.minimum - (a.maximum - a.minimum))[0];
  if (!widest || widest.maximum === widest.minimum) return `The readings did not change within any ${period}.`;
  return `The widest spread in one ${period} was from ${widest.minimum} to ${widest.maximum}, in ${periodLabel(widest.start, period)}.`;
}

export function severityWords(entries: Severity[]): string {
  const newest = entries.at(-1);
  if (!newest) return "";
  const worst = entries.toSorted((a, b) => b.severity - a.severity)[0];
  const highest = worst && worst.severity > newest.severity ? ` The highest was ${worst.severity}, on ${dayInWords(worst.date)}.` : entries.length > 1 ? " None was rated higher." : "";
  return `Newest: ${newest.title}, ${newest.severity} of 10, on ${dayInWords(newest.date)}.${highest}`;
}
