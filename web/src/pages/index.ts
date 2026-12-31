import type { ComponentType } from "react";
import type { Person } from "../api/client";
import type { IconName } from "../icons";
import { AllRecords } from "./AllRecords";
import { BodyMap } from "./BodyMap";
import { Chat } from "./Chat";
import { Conditions } from "./Conditions";
import { Family } from "./Family";
import { Files } from "./Files";
import { Home } from "./Home";
import { Insights } from "./Insights";
import { Labs, Wearables } from "./Measured";
import { Medicines } from "./Medicines";
import { Results } from "./Results";
import { EmergencySnapshot, ProviderSummary } from "./Summaries";
import { Visits } from "./Visits";

type Page = {
  id: string;
  title: string;
  intro: string;
  aboutPerson: boolean;
  component?: ComponentType;
  personComponent?: ComponentType<{ person: Person }>;
};
type MainPage = Page & { icon: IconName };

const about = (id: string, title: string, intro: string, personComponent?: Page["personComponent"]): Page => ({ id, title, intro, aboutPerson: true, personComponent });
const main = (id: string, title: string, icon: IconName, personComponent: Page["personComponent"]): MainPage => ({ ...about(id, title, "", personComponent), icon });

export const MAIN_PAGES: MainPage[] = [
  main("dashboard", "Home", "home", Home),
  main("results", "Results", "results", Results),
  main("medicines", "Medicines", "medicines", Medicines),
  main("visits", "Visits", "visits", Visits),
  main("all", "All records", "records", AllRecords),
];

export const RECORD_GROUPS: { title: string; pages: Page[] }[] = [
  {
    title: "Everything recorded",
    pages: [
      about("health_entries", "Health timeline", "Symptoms, observations and other dated notes."),
      about("medications", "Medications", "What is taken now and what was taken before."),
      about("allergies", "Allergies", "What to avoid and what happened."),
      about("lab_results", "Labs", "Results as the lab wrote them, with any flag the lab gave.", Labs),
      about("wearable_records", "Wearables", "Readings from devices and home measurements.", Wearables),
      about("appointments", "Appointments", "Visits past and planned."),
      about("reminders", "Reminders", "Things to follow up."),
      about("conditions", "Tracked conditions", "Conditions someone has told this family member about.", Conditions),
    ],
  },
  {
    title: "Look closer",
    pages: [
      about("chat", "Ask the records", "Ask in your own words. The answer comes only from the records.", Chat),
      about("insights", "Health insights", "A written overview of a part of the records.", Insights),
      about("body-map", "Body map", "Records grouped by the part of the body.", BodyMap),
    ],
  },
  {
    title: "Print or move",
    pages: [
      about("provider-summary", "Provider summary", "A written summary to bring to a visit.", ProviderSummary),
      about("emergency-snapshot", "Emergency snapshot", "Key records on one page.", EmergencySnapshot),
      about("files", "Import and export", "Bring records in, or keep a copy.", Files),
    ],
  },
];

export const PAGES: Page[] = [
  ...MAIN_PAGES,
  ...RECORD_GROUPS.flatMap((group) => group.pages),
  { id: "family", title: "Profiles", intro: "", aboutPerson: false, component: Family },
];
