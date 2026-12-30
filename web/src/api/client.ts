import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Person = components["schemas"]["PersonOut"];

export const api = createClient<paths>({ baseUrl: globalThis.location?.origin ?? "" });
