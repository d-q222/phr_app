import type { Person } from "../api/client";

export function Conditions({ person }: { person: Person }) {
  return <p>{person.name}</p>;
}
