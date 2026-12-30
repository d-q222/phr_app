import type { Person } from "../api/client";

export function Dashboard({ person }: { person: Person }) {
  return <p>{person.name}</p>;
}
