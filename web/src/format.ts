import type { Value } from "./api/client";

const DAY = /^(\d{4})-(\d{2})-(\d{2})(?=$|[T ])/;
const CLOCK = /^(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(?:([ap])\.?m\b\.?)?/i;
const PLAIN_TIME = /^(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?\s*(?:Z|[+-]\d{2}:?\d{2})?$/;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function today(): string {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((part) => String(part).padStart(2, "0")).join("-");
}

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

export function clockOf(value: Value | undefined): number {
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
