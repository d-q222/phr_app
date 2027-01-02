import createClient from "openapi-fetch";
import type { components, paths } from "./schema";
import { fetchFromApp } from "./tryout";

export type Schemas = components["schemas"];
export type Person = Schemas["PersonOut"];
export type RecordType = Schemas["RecordType"];
export type Field = Schemas["Field"];
export type Problem = { field: string | null; message: string };
export type Value = string | number | null;
export type HealthRecord = Record<string, Value>;

export const api = createClient<paths>({
  baseUrl: globalThis.location?.origin ?? "",
  fetch: fetchFromApp,
});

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

export function whenLocked(listener: () => void) {
  onLocked = listener;
}

function errorFrom(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return new ApiError(status, detail);
  if (Array.isArray(detail)) {
    const problems = detail.map((item) => ({ field: item.field ?? null, message: String(item.message ?? item.msg) }));
    return new ApiError(status, problems.map((problem) => problem.message).join(" "), problems);
  }
  return new ApiError(status, UNEXPLAINED);
}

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

export async function download(path: string): Promise<void> {
  let response: Response;
  try {
    response = await fetchFromApp(new Request(new URL(path, globalThis.location.origin)));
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

export async function upload<T = Schemas["Imported"]>(path: string, file: File): Promise<T> {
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
