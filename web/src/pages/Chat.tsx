import type { Person } from "../api/client";

export function Chat({ person }: { person: Person }) {
  return <p>{person.name}</p>;
}
