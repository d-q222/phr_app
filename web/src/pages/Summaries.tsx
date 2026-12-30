import type { Person } from "../api/client";

export function ProviderSummary({ person }: { person: Person }) {
  return <p>{person.name}</p>;
}
export const EmergencySnapshot = ProviderSummary;
