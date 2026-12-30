import { useSyncExternalStore } from "react";

export type Route = { personId: number | null; page: string };

/** Addresses look like `#/2/lab_results`, or `#/family` for pages about no one person. */
function read(): string {
  return globalThis.location.hash;
}

function subscribe(listener: () => void) {
  globalThis.addEventListener("hashchange", listener);
  return () => globalThis.removeEventListener("hashchange", listener);
}

export function useRoute(): Route {
  const [first = "", second = ""] = useSyncExternalStore(subscribe, read).replace(/^#\/?/, "").split("/");
  return /^\d+$/.test(first) ? { personId: Number(first), page: second || "dashboard" } : { personId: null, page: first };
}

export function hrefFor(personId: number | null, page: string): string {
  return personId === null ? `#/${page}` : `#/${personId}/${page}`;
}

export function goTo(personId: number | null, page: string) {
  globalThis.location.hash = hrefFor(personId, page);
}
