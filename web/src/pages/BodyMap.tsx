import type { Person } from "../api/client";

export function BodyMap({ person }: { person: Person }) {
  return <p>{person.name}</p>;
}
