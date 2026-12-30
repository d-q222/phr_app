import type { Person } from "../api/client";

export function Labs({ person }: { person: Person }) {
  return <p>{person.name}</p>;
}
export const Wearables = Labs;
