import type { ComponentType } from "react";
import type { Person } from "../api/client";
import { BodyMap } from "./BodyMap";
import { Chat } from "./Chat";
import { Conditions } from "./Conditions";
import { Dashboard } from "./Dashboard";
import { Family } from "./Family";
import { Files } from "./Files";
import { Insights } from "./Insights";
import { Labs, Wearables } from "./Measured";
import { Settings } from "./Settings";
import { EmergencySnapshot, ProviderSummary } from "./Summaries";

type Page = {
  id: string;
  title: string;
  group: string;
  aboutPerson: boolean;
  component?: ComponentType;
  /** A page of its own for one person. A record page without one uses RecordPage. */
  personComponent?: ComponentType<{ person: Person }>;
};

const about = (id: string, title: string, group: string, personComponent?: Page["personComponent"]): Page => ({ id, title, group, aboutPerson: true, personComponent });

/** Every page, in menu order. */
export const PAGES = [
  about("dashboard", "Dashboard", "Overview", Dashboard),
  about("body-map", "Body map", "Overview", BodyMap),
  about("health_entries", "Health timeline", "Records"),
  about("medications", "Medications", "Records"),
  about("allergies", "Allergies", "Records"),
  about("lab_results", "Labs", "Records", Labs),
  about("appointments", "Appointments", "Records"),
  about("reminders", "Reminders", "Records"),
  about("wearable_records", "Wearables", "Records", Wearables),
  about("conditions", "Tracked conditions", "Records", Conditions),
  about("provider-summary", "Provider summary", "For a visit", ProviderSummary),
  about("emergency-snapshot", "Emergency snapshot", "For a visit", EmergencySnapshot),
  about("insights", "Health insights", "Ask", Insights),
  about("chat", "AI chat", "Ask", Chat),
  about("files", "Import and export", "Manage", Files),
  { id: "family", title: "Profiles", group: "Manage", aboutPerson: false, component: Family },
  { id: "settings", title: "AI settings", group: "Manage", aboutPerson: false, component: Settings },
] satisfies Page[] as Page[];

export type PageId = string;

export const RECORD_INTROS: Record<PageId, string> = {
  health_entries: "Symptoms, observations and other dated notes.",
  medications: "What is taken now and what was taken before.",
  allergies: "What to avoid and what happened.",
  lab_results: "Results as the lab wrote them, with any flag the lab gave.",
  appointments: "Visits past and planned.",
  reminders: "Things to follow up.",
  wearable_records: "Readings from devices and home measurements.",
  conditions: "Conditions someone has told this family member about.",
};
