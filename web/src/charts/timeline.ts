import type { HealthRecord, Value } from "../api/client";
import { isCritical } from "../flags";
import { countOf, dayInWords, dayNumber, dayOf, isFlagged } from "../format";
import { medicationSpans, numberOf, periodLabel, periodStart, type Period, type Span } from "./data";

export type Kind = "note" | "visit" | "result" | "medicine";
export type Happened = { key: string; kind: Kind; day: string; title: string; detail: string; note: string; flag: string; severity: number | null };
export type Stretch = { start: number; end: number; label: string; events: Happened[]; medicines: Span[] };
export type Story = { domain: [number, number]; events: Happened[]; spans: Span[]; stretches: Stretch[]; said: string };
export type Kept = Record<"entries" | "visits" | "labs" | "medicines", HealthRecord[]>;

const MOST_STRETCHES = 24;
const MONTHS: [Period, number][] = [["month", 1], ["quarter", 3], ["year", 12]];
const MONTH_AND_YEAR = new Intl.DateTimeFormat("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
const EXPECTED = new Set(["scheduled", "completed"]);

const join = (parts: (Value | undefined)[], between: string) => parts.map((part) => String(part ?? "").trim()).filter(Boolean).join(between);
const severityOf = (value: Value | undefined) => {
  const number = numberOf(value);
  return number !== null && number >= 1 && number <= 10 ? number : null;
};

export function happenedBy(today: string, { entries, visits, labs, medicines }: Kept): { events: Happened[]; undated: number } {
  const blank = { detail: "", note: "", flag: "", severity: null };
  const all: (Omit<Happened, "day"> & { date: Value | undefined })[] = [
    ...entries.map((row) => ({ ...blank, key: `note ${row.id}`, kind: "note" as const, date: row.entry_date, title: join([row.title], ""), note: join([row.note], ""), severity: severityOf(row.severity) })),
    ...visits.flatMap((row) => {
      const written = join([row.status], "");
      if (written.toLowerCase() === "canceled") return [];
      const status = EXPECTED.has(written.toLowerCase()) ? null : written;
      return { ...blank, key: `visit ${row.id}`, kind: "visit" as const, date: row.appointment_date, title: join([row.title], ""), detail: join([row.provider, status], ", "), note: join([row.notes], "") };
    }),
    ...labs.map((row) => ({ ...blank, key: `result ${row.id}`, kind: "result" as const, date: row.lab_date, title: join([row.test_name], ""), detail: join([row.result_value || row.numeric_value, row.unit], " "), flag: join([row.flag], "") })),
    ...medicines.flatMap((row) => [
      { ...blank, key: `start ${row.id}`, kind: "medicine" as const, date: row.start_date, title: `Started ${join([row.name], "")}`, detail: join([row.dose, row.frequency], ", ") },
      ...(dayOf(row.end_date) ? [{ ...blank, key: `end ${row.id}`, kind: "medicine" as const, date: row.end_date, title: `Last day of ${join([row.name], "")}` }] : []),
    ]),
  ];
  const dated = all.flatMap(({ date, ...event }) => {
    const day = dayOf(date);
    return day ? [{ ...event, day }] : [];
  });
  return { events: dated.filter(({ day }) => day <= today).toSorted((a, b) => a.day.localeCompare(b.day) || a.key.localeCompare(b.key)), undated: all.length - dated.length };
}

const nextStart = (start: number, months: number) => {
  const date = new Date(start);
  return Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + months, 1);
};
const monthOf = (time: number) => new Date(time).getUTCFullYear() * 12 + new Date(time).getUTCMonth();

export function storyOf(today: string, kept: Kept): Story | null {
  const { events } = happenedBy(today, kept);
  const first = events[0];
  if (!first) return null;
  const last = events.at(-1) ?? first;
  const spans = medicationSpans(kept.medicines, today).filter((span) => span.start <= dayNumber(today));
  const until = Math.max(dayNumber(last.day), ...spans.map((span) => Math.min(span.end, dayNumber(today))));
  const length = monthOf(until) - monthOf(dayNumber(first.day)) + 1;
  const [period, months] = MONTHS.find(([, size]) => length / size <= MOST_STRETCHES) ?? ["year", 12];
  const stretches = [...Map.groupBy(events, (event) => periodStart(dayNumber(event.day), period))].map(([start, found]) => {
    const end = nextStart(start, months);
    return { start, end, label: period === "month" ? MONTH_AND_YEAR.format(start) : periodLabel(start, period), events: found, medicines: spans.filter((span) => span.start < end && span.end >= start) };
  });
  const counted = (kind: Kind, one: string) => {
    const count = events.filter((event) => event.kind === kind).length;
    return count ? [countOf(count, one)] : [];
  };
  const counts = [...counted("note", "note"), ...counted("visit", "visit"), ...counted("result", "lab result"), ...(spans.length ? [countOf(spans.length, "medicine")] : [])];
  return {
    domain: [periodStart(dayNumber(first.day), period), nextStart(periodStart(until, period), months)],
    events,
    spans,
    stretches,
    said: `From ${dayInWords(first.day)} to ${dayInWords(new Date(until).toISOString())}: ${counts.join(", ")}.`,
  };
}

const weight = (flag: string) => (isCritical(flag) ? 3 : isFlagged(flag) ? 2 : flag ? 1 : 0);

export const worstFlag = (events: Happened[]) => events.reduce((worst, { flag }) => (weight(flag) > weight(worst) ? flag : worst), "");

export const byDay = (events: Happened[]): [string, Happened[]][] => [...Map.groupBy(events, (event) => event.day)];

export const worstLast = (events: Happened[]) => byDay(events).toSorted(([, a], [, b]) => weight(worstFlag(a)) - weight(worstFlag(b)));
