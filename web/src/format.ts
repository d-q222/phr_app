import type { Value } from "./api/client";

const DAY = /^(\d{4})-(\d{2})-(\d{2})(?=$|[T ])/;
// "08:05", "08:05:30.5", "8:05 PM", then anything the source added, such as an offset.
const CLOCK = /^(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(?:([ap])\.?m\b\.?)?/i;
const PLAIN_TIME = /^(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?\s*(?:Z|[+-]\d{2}:?\d{2})?$/;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Today where the reader is, not in UTC. */
export function today(): string {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((part) => String(part).padStart(2, "0")).join("-");
}

/** The calendar day a value names, or null when its source wrote something else. */
export function dayOf(value: Value | undefined): string | null {
  const match = DAY.exec(String(value ?? ""));
  if (!match) return null;
  const [year, month, day] = match.slice(1).map(Number) as [number, number, number];
  const real = new Date(Date.UTC(year, month - 1, day));
  return real.getUTCMonth() === month - 1 && real.getUTCDate() === day ? match[0] : null;
}

/** "Apr 28, 2026". The day is read as written and never shifted between time zones. */
export function formatDate(value: Value | undefined): string {
  const day = dayOf(value);
  if (!day) return String(value ?? "");
  const [year, month, date] = day.split("-").map(Number) as [number, number, number];
  const rest = String(value).slice(11).trim();
  const time = PLAIN_TIME.exec(rest)?.[1] ?? rest; // "08:05 PM" stays as it was written
  return `${MONTHS[month - 1]} ${date}, ${year}${time && time !== "00:00" ? ` ${time}` : ""}`;
}

/** Milliseconds into the day, or 0 when no time can be read. */
export function clockOf(value: Value | undefined): number {
  const match = CLOCK.exec(String(value ?? "").slice(11).trim());
  if (!match) return 0;
  const [hour, minute, second] = [match[1], match[2], match[3] ?? 0].map(Number) as [number, number, number];
  const half = match[4]?.toLowerCase();
  if (minute > 59 || second > 59 || hour > (half ? 12 : 23) || (half && hour === 0)) return 0;
  const hours = half ? (hour % 12) + (half === "p" ? 12 : 0) : hour;
  return ((hours * 60 + minute) * 60 + second) * 1000;
}

/** Milliseconds for placing a day on an axis. */
export function dayNumber(day: string): number {
  return Date.parse(`${day.slice(0, 10)}T00:00:00Z`);
}

// As in models.py.
const UNFLAGGED = new Set([
  ...["", "normal", "n", "unknown", "negative", "not detected", "within range", "within normal range"],
  ...["active", "completed", "final", "preliminary", "pending", "corrected"],
]);

/** Whether the source itself flagged this result, in its own spelling. The app never decides that from the number. */
export function isFlagged(flag: Value | undefined): boolean {
  return !UNFLAGGED.has(String(flag ?? "").trim().toLowerCase());
}
