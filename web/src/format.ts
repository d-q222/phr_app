import type { Value } from "./api/client";

const DAY = /^(\d{4})-(\d{2})-(\d{2})(?=$|[T ])/;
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
  const time = /[T ](\d{2}:\d{2})/.exec(String(value))?.[1];
  return `${MONTHS[month - 1]} ${date}, ${year}${time && time !== "00:00" ? ` ${time}` : ""}`;
}

/** Milliseconds for placing a day on an axis. */
export function dayNumber(day: string): number {
  return Date.parse(`${day.slice(0, 10)}T00:00:00Z`);
}

const FLAGGED = new Set(["High", "Low", "Abnormal", "Critical"]);

/** Whether the source itself flagged this result. The app never decides that from the number. */
export function isFlagged(flag: Value | undefined): boolean {
  return FLAGGED.has(String(flag ?? ""));
}
