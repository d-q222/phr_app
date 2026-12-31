import { useSyncExternalStore } from "react";

export type Route = { personId: number | null; page: string; detail: string };

function read(): string {
  return globalThis.location.hash;
}

function decode(text: string): string {
  try {
    return decodeURIComponent(text);
  } catch {
    return "";
  }
}

function subscribe(listener: () => void) {
  globalThis.addEventListener("hashchange", listener);
  return () => globalThis.removeEventListener("hashchange", listener);
}

export function useRoute(): Route {
  const [first = "", second = "", third = ""] = useSyncExternalStore(subscribe, read).replace(/^#\/?/, "").split("/");
  return /^\d+$/.test(first) ? { personId: Number(first), page: second || "dashboard", detail: decode(third) } : { personId: null, page: first, detail: "" };
}

export function isAddressEmpty(): boolean {
  return /^#?\/?$/.test(read());
}

export function hrefFor(personId: number | null, page: string, detail: string | number = ""): string {
  if (personId === null) return `#/${page}`;
  return `#/${personId}/${page}${detail === "" ? "" : `/${encodeURIComponent(detail)}`}`;
}

export function goTo(personId: number | null, page: string, detail: string | number = "") {
  globalThis.location.hash = hrefFor(personId, page, detail);
}
