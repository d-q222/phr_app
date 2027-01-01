import type { ComponentType } from "react";
import type { Person } from "../api/client";
import type { IconName } from "../icons";
import { AllRecords } from "./AllRecords";
import { BodyMap } from "./BodyMap";
import { Chat } from "./Chat";
import { Conditions } from "./Conditions";
import { Family } from "./Family";
import { Files } from "./Files";
import { Healthy } from "./Healthy";
import { Home } from "./Home";
import { Insights } from "./Insights";
import { Labs, Wearables } from "./Measured";
import { Medicines } from "./Medicines";
import { Results } from "./Results";
import { EmergencySnapshot, ProviderSummary } from "./Summaries";
import { Timeline } from "./Timeline";
import { Visits } from "./Visits";

type Page = {
  id: string;
  title: string;
  intro: string;
  icon?: IconName;
  aboutPerson: boolean;
  component?: ComponentType;
  personComponent?: ComponentType<{ person: Person }>;
};
type IndexPage = Page & { icon: IconName };

const about = (id: string, title: string, icon: IconName, intro: string, personComponent?: Page["personComponent"]): IndexPage => ({ id, title, icon, intro, aboutPerson: true, personComponent });
const main = (id: string, title: string, icon: IconName, personComponent: Page["personComponent"]) => about(id, title, icon, "", personComponent);

export const MAIN_PAGES: IndexPage[] = [
  main("dashboard", "Home", "home", Home),
  main("body-map", "Body map", "body", BodyMap),
  main("results", "Results", "results", Results),
  main("medicines", "Medicines", "medicines", Medicines),
  main("visits", "Visits", "visits", Visits),
  main("all", "All records", "records", AllRecords),
];

export const RECORD_GROUPS: { title: string; pages: IndexPage[] }[] = [
  {
    title: "Everything recorded",
    pages: [
      about("health_entries", "Health timeline", "timeline", "Notes, visits, results and medicines, side by side in time.", Timeline),
      about("medications", "Medications", "medicines", "What is taken now and what was taken before."),
      about("allergies", "Allergies", "allergies", "What to avoid and what happened."),
      about("lab_results", "Labs", "labs", "Results as the lab wrote them, with any flag the lab gave.", Labs),
      about("wearable_records", "Wearables", "wearables", "Readings from devices and home measurements.", Wearables),
      about("appointments", "Appointments", "visits", "Visits past and planned."),
      about("reminders", "Reminders", "reminders", "Things to follow up."),
      about("conditions", "Tracked conditions", "conditions", "Conditions someone has told this family member about.", Conditions),
    ],
  },
  {
    title: "Look closer",
    pages: [
      about("chat", "Ask the records", "chat", "Ask in your own words. The answer comes only from the records.", Chat),
      about("insights", "Health insights", "insights", "A written overview of a part of the records.", Insights),
    ],
  },
  {
    title: "Learn",
    pages: [about("healthy", "Stay healthy", "healthy", "Movement, sleep, food and checkups, for this person's age.", Healthy)],
  },
  {
    title: "Print or move",
    pages: [
      about("provider-summary", "Provider summary", "document", "A written summary to bring to a visit.", ProviderSummary),
      about("emergency-snapshot", "Emergency snapshot", "emergency", "Key records on one page.", EmergencySnapshot),
      about("files", "Import and export", "files", "Bring records in, or keep a copy.", Files),
    ],
  },
];

export const PAGES: Page[] = [
  ...MAIN_PAGES,
  ...RECORD_GROUPS.flatMap((group) => group.pages),
  { id: "family", title: "Profiles", intro: "", aboutPerson: false, component: Family },
];
