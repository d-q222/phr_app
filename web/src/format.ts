import type { HealthRecord, Value } from "./api/client";

const DAY = /^(\d{4})-(\d{2})-(\d{2})(?=$|[T ])/;
const CLOCK = /^(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(?:([ap])\.?m\b\.?)?/i;
const PLAIN_TIME = /^(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?\s*(?:Z|[+-]\d{2}:?\d{2})?$/;
const inWords = (value: string, options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-US", { timeZone: "UTC", ...options }).format(dayNumber(value));

export function dayInWords(value: Value | undefined): string {
  const day = dayOf(value);
  if (!day) return String(value ?? "");
  return inWords(day, { month: "long", day: "numeric", ...(day.slice(0, 4) !== today().slice(0, 4) && { year: "numeric" }) });
}

export function weekdayOf(day: string): string {
  return inWords(day, { weekday: "long" });
}

export function daysFromNow(count: number): string {
  if (count === 0) return "today";
  if (count === 1) return "tomorrow";
  return count > 0 ? `in ${count} days` : count === -1 ? "yesterday" : `${-count} days ago`;
}

export function whenIs(day: string, daysAway: number): string {
  if (daysAway === 0 || daysAway === 1) return daysFromNow(daysAway);
  return daysAway > 0 && daysAway < 7 ? `on ${weekdayOf(day)}` : `on ${dayInWords(day)}`;
}

export const grouped = (value: string) => (/^\d{4,}$/.test(value) ? Number(value).toLocaleString("en-US") : value);

export const countOf = (count: number, one: string, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function today(): string {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((part) => String(part).padStart(2, "0")).join("-");
}

export const daysBefore = (count: number) => new Date(dayNumber(today()) - count * 86_400_000).toISOString().slice(0, 10);

export function dayOf(value: Value | undefined): string | null {
  const match = DAY.exec(String(value ?? ""));
  if (!match) return null;
  const [year, month, day] = match.slice(1).map(Number) as [number, number, number];
  const real = new Date(Date.UTC(year, month - 1, day));
  return real.getUTCMonth() === month - 1 && real.getUTCDate() === day ? match[0] : null;
}

export function formatDate(value: Value | undefined): string {
  const day = dayOf(value);
  if (!day) return String(value ?? "");
  const [year, month, date] = day.split("-").map(Number) as [number, number, number];
  const rest = String(value).slice(11).trim();
  const time = PLAIN_TIME.exec(rest)?.[1] ?? rest;
  return `${MONTHS[month - 1]} ${date}, ${year}${time && time !== "00:00" ? ` ${time}` : ""}`;
}

function clockOf(value: Value | undefined): number {
  const match = CLOCK.exec(String(value ?? "").slice(11).trim());
  if (!match) return 0;
  const [hour, minute, second] = [match[1], match[2], match[3] ?? 0].map(Number) as [number, number, number];
  const half = match[4]?.toLowerCase();
  if (minute > 59 || second > 59 || hour > (half ? 12 : 23) || (half && hour === 0)) return 0;
  const hours = half ? (hour % 12) + (half === "p" ? 12 : 0) : hour;
  return ((hours * 60 + minute) * 60 + second) * 1000;
}

export function dayNumber(day: string): number {
  return Date.parse(`${day.slice(0, 10)}T00:00:00Z`);
}

const UNFLAGGED = new Set([
  "", "normal", "n", "unknown", "negative", "not detected", "within range", "within normal range",
  "active", "completed", "final", "preliminary", "pending", "corrected",
  "neg",
  "nd",
  "nr",
  "non-reactive",
  "nonreactive",
  "s",
  "susceptible",
  "u",
  "d",
]);

export function keyed<T>(items: T[], textOf: (item: T) => string): [string, T][] {
  const seen = new Map<string, number>();
  return items.map((item) => {
    const text = textOf(item);
    const position = seen.get(text) ?? 0;
    seen.set(text, position + 1);
    return [`${position} ${text}`, item];
  });
}

export function isFlagged(flag: Value | undefined): boolean {
  return !UNFLAGGED.has(String(flag ?? "").trim().toLowerCase());
}

const BOUNDS = ["<", "", ">"];

function amountIn(value: string | number): { number: number; bound: number } | null {
  const [, bound = "", sign, digits = ""] = /^\s*([<>])?[=~\s]*([+−-])?(\d[\d,]*(?:\.\d+)?|\.\d+)/.exec(String(value).replace("≤", "<").replace("≥", ">")) ?? [];
  if (!digits) return null;
  const isGrouped = /^\d{1,3}(,\d{3})+(\.|$)/.test(digits);
  const size = Number(isGrouped ? digits.replaceAll(",", "") : digits.replace(",", ".").replaceAll(",", ""));
  return { number: sign === "-" || sign === "−" ? -size : size, bound: BOUNDS.indexOf(bound) };
}

export function timeOf(value: Value | undefined): number | null {
  const day = dayOf(value);
  return day === null ? null : dayNumber(day) + clockOf(value);
}

export function compareValues(a: string | number, b: string | number): number {
  const [left, right] = [amountIn(a), amountIn(b)];
  if (left && right && (left.number !== right.number || left.bound !== right.bound)) return left.number - right.number || left.bound - right.bound;
  if (!left !== !right) return left ? -1 : 1;
  return String(a).localeCompare(String(b), undefined, { sensitivity: "base", numeric: true });
}

export function rangeOf({ reference_low: low = null, reference_high: high = null }: HealthRecord): string | null {
  if (low === null && high === null) return null;
  return low === null ? `up to ${high}` : high === null ? `from ${low}` : `${low} to ${high}`;
}

export function resultOf({ result_value: written, numeric_value: number = null, unit }: HealthRecord): string {
  const text = String(written ?? "").trim();
  if (!text && number === null) return "";
  const isSame = !text || number === null || Number(text.replace(/^[<>≤≥=~\s]+/, "").replaceAll(",", "")) === Number(number);
  const value = `${text || number}\u00A0${unit ?? ""}`.trim();
  return isSame ? value : `${value} (${number} as a number)`;
}
