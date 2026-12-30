import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Person = Schemas["PersonOut"];
export type RecordType = Schemas["RecordType"];
export type Field = Schemas["Field"];
/** One reason a form was refused. With no field, it is about the whole form. */
export type Problem = { field: string | null; message: string };
export type Value = string | number | null;
export type HealthRecord = Record<string, Value>;

export const api = createClient<paths>({
  baseUrl: globalThis.location?.origin ?? "",
  // Looked up per call so tests can replace it.
  fetch: (request) => globalThis.fetch(request),
});

/** A refused or failed request, in words a person can act on. */
export class ApiError extends Error {
  readonly status: number;
  readonly problems: Problem[];

  constructor(status: number, message: string, problems: Problem[] = []) {
    super(message);
    this.status = status;
    this.problems = problems;
  }
}

export const UNEXPLAINED = "Something went wrong. Check what was saved before you try again.";
const UNREACHABLE = "The app could not be reached. Check that it is still running, then try again.";
let onLocked = () => {};

/** Called whenever the server says a profile is locked, so its records leave the screen at once. */
export function whenLocked(listener: () => void) {
  onLocked = listener;
}

export function errorFrom(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return new ApiError(status, detail);
  if (Array.isArray(detail)) {
    const problems = detail.map((item) => ({ field: item.field ?? null, message: String(item.message ?? item.msg) }));
    return new ApiError(status, problems.map((problem) => problem.message).join(" "), problems);
  }
  return new ApiError(status, UNEXPLAINED);
}

/** Wait for a request and return its data, or throw an ApiError. */
export async function send<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  let result;
  try {
    result = await request;
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }
  if (result.response.ok) return result.data as T;
  if (result.response.status === 423) onLocked();
  throw errorFrom(result.response.status, result.error);
}

/** Save a file the server makes. A plain link would say nothing when the server refuses. */
export async function download(path: string): Promise<void> {
  let response: Response;
  try {
    response = await globalThis.fetch(path);
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }
  if (response.status === 423) onLocked();
  if (!response.ok) throw errorFrom(response.status, await response.json().catch(() => undefined));
  const name = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "")?.[1];
  saveFile(name ?? "download", await response.blob());
}

export function saveFile(name: string, content: Blob) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(content);
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

/** Send a chosen file as the request body. */
export async function upload(path: string, file: File): Promise<Schemas["Imported"]> {
  let response: Response;
  try {
    response = await globalThis.fetch(path, { method: "POST", body: file });
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }
  const body = await response.json().catch(() => undefined);
  if (response.ok) return body;
  if (response.status === 423) onLocked();
  throw errorFrom(response.status, body);
}
