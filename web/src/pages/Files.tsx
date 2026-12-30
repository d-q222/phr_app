import type { Person } from "../api/client";

export function Files({ person }: { person: Person }) {
  return <p>{person.name}</p>;
}
