import { useCallback } from "react";
import { api, send, type HealthRecord, type Person } from "../api/client";
import { formatDate } from "../format";
import { hrefFor } from "../route";
import { Load, PageTitle, Table, useLoad, type Column } from "../ui";
import "./app-pages.css";

const column = (name: string, label: string, kind?: string): Column => ({ name, label, kind });

const REMINDERS = [column("due_date", "Due date", "date"), column("title", "Title"), column("reminder_type", "Type"), column("notes", "Notes")];
const ALLERGIES = [column("allergen", "Allergen"), column("reaction", "Reaction"), column("severity", "Severity"), column("notes", "Notes")];
const MEDICATIONS = [column("name", "Medication"), column("dose", "Dose"), column("frequency", "Frequency"), column("start_date", "Start date", "date")];
const LABS = [column("test_name", "Test"), column("result", "Result"), column("unit", "Unit"), column("flag", "Lab flag"), column("lab_date", "Lab date", "date")];
const APPOINTMENTS = [column("appointment_date", "Date", "date"), column("title", "Title"), column("provider", "Provider"), column("location", "Location"), column("status", "Status")];
const ENTRIES = [column("entry_date", "Date", "date"), column("title", "Title"), column("body_system", "Body system"), column("severity", "Severity")];
const WEARABLES = [
  column("metric_type", "Metric"),
  column("latest", "Latest"),
  column("unit", "Unit"),
  column("latest_timestamp", "Latest reading", "timestamp"),
  column("average", "Average of all readings"),
  column("count", "Readings"),
];
const CONDITIONS = [column("condition_name", "Condition"), column("source", "Source"), column("noted_date", "Noted date", "date")];

function Section({ person, page, title, children }: { person: Person; page: string; title: string; children: React.ReactNode }) {
  return (
    <section aria-label={title}>
      <h2>
        <a href={hrefFor(person.id, page)}>{title}</a>
      </h2>
      {children}
    </section>
  );
}

function Rows({ columns, rows, none }: { columns: Column[]; rows: HealthRecord[]; none: string }) {
  return rows.length ? <Table columns={columns} rows={rows} /> : <p className="quiet">{none}</p>;
}

export function Dashboard({ person }: { person: Person }) {
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/dashboard", { params: { path: { person_id: person.id } } })), [person.id]);
  const dashboard = useLoad(load);
  const facts = [
    ["Date of birth", formatDate(person.date_of_birth)],
    ["Sex", person.sex],
    ["Relationship", person.relationship],
    ["Emergency contact", person.emergency_contact],
  ];
  return (
    <>
      <PageTitle title={person.name} />
      <dl className="facts">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd className={value ? undefined : "blank"}>{value || "Not recorded"}</dd>
          </div>
        ))}
      </dl>
      {person.notes && <p className="person-notes">{person.notes}</p>}
      <Load from={dashboard} what="Records">
        {(data) => (
          <>
            <Section person={person} page="reminders" title="Reminders">
              {data.overdue_reminders.length > 0 && (
                <div className="overdue">
                  <h3>Overdue</h3>
                  <Table columns={REMINDERS} rows={data.overdue_reminders} />
                </div>
              )}
              {data.due_soon_reminders.length > 0 && (
                <>
                  <h3>Due soon</h3>
                  <Table columns={REMINDERS} rows={data.due_soon_reminders} />
                </>
              )}
              {data.undated_reminders.length > 0 && (
                <>
                  <h3>Due date could not be read</h3>
                  <Table columns={REMINDERS} rows={data.undated_reminders} />
                </>
              )}
              {data.overdue_reminders.length + data.due_soon_reminders.length + data.undated_reminders.length === 0 && <p className="quiet">None overdue or due soon.</p>}
            </Section>
            <Section person={person} page="allergies" title="Allergies">
              <div className={data.allergies.length ? "allergy-list" : undefined}>
                <Rows columns={ALLERGIES} rows={data.allergies} none="No allergies recorded." />
              </div>
            </Section>
            <Section person={person} page="medications" title="Active medications">
              <Rows columns={MEDICATIONS} rows={data.active_medications} none="No active medications recorded." />
            </Section>
            <Section person={person} page="lab_results" title="Latest labs">
              <Rows columns={LABS} rows={data.latest_labs.map((lab) => ({ ...lab, result: lab.result_value || (lab.numeric_value ?? null) }))} none="No lab results recorded." />
            </Section>
            <Section person={person} page="appointments" title="Upcoming appointments">
              <Rows columns={APPOINTMENTS} rows={data.upcoming_appointments} none="No upcoming appointments recorded." />
            </Section>
            <Section person={person} page="health_entries" title="Recent timeline entries">
              <Rows columns={ENTRIES} rows={data.recent_entries} none="No timeline entries recorded." />
            </Section>
            <Section person={person} page="wearable_records" title="Wearable summary">
              <Rows columns={WEARABLES} rows={data.wearable_summary} none="No wearable readings to summarize." />
            </Section>
            <Section person={person} page="conditions" title="Tracked conditions">
              <Rows columns={CONDITIONS} rows={data.conditions} none="No tracked conditions recorded." />
            </Section>
          </>
        )}
      </Load>
    </>
  );
}
