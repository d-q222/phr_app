import type { Person } from "../api/client";

export function Insights({ person }: { person: Person }) {
  return <p>{person.name}</p>;
}
