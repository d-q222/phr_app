import { useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, send, type Field, type Person, type Problem } from "../api/client";
import { formatDate } from "../format";
import { colorOf, useApp } from "../people";
import { hrefFor } from "../route";
import { Dialog, messageOf, Notice, PageTitle, LateFailure, useIsLate } from "../ui";
import { FieldInput, unfinishedDates } from "./RecordForm";
import "./app-pages.css";

const field = (name: string, label: string, kind: Field["kind"] = "text", required = false): Field => ({ name, label, kind, required, options: [], starts_today: false });
const FIELDS = [
  field("name", "Name", "text", true),
  field("date_of_birth", "Date of birth", "date"),
  field("sex", "Sex"),
  field("relationship", "Relationship"),
  field("emergency_contact", "Emergency contact"),
  field("notes", "Notes", "textarea"),
] as const;
type Key = "name" | "date_of_birth" | "sex" | "relationship" | "emergency_contact" | "notes";

function problemsOf(error: unknown): Problem[] {
  return error instanceof ApiError && error.problems.length ? error.problems : [{ field: null, message: messageOf(error) }];
}

function useSubmit(onDone: () => void) {
  const [problems, setProblems] = useState<Problem[]>([]);
  const [busy, setBusy] = useState(false);
  const isLate = useIsLate();
  const { announce } = useApp();
  async function submit(action: () => Promise<unknown>) {
    setBusy(true);
    setProblems([]);
    try {
      await action();
      onDone();
    } catch (error) {
      if (isLate(error)) announce(<LateFailure error={error} sure="A change to a profile was not saved." unsure="A change to a profile may not have been saved." />);
      setProblems(problemsOf(error));
      setBusy(false);
    }
  }
  const general = problems.filter((problem) => problem.field === null);
  const notice = general.length > 0 && <Notice tone="problem">{general.map((problem) => problem.message).join(" ")}</Notice>;
  return { busy, submit, setProblems, notice, problemFor: (name: string) => problems.find((problem) => problem.field === name)?.message };
}

function PersonForm({ person, onDone, onCancel }: { person: Person | null; onDone: (message: string) => void; onCancel?: () => void }) {
  const [original] = useState(() => Object.fromEntries(FIELDS.map((item) => [item.name, person?.[item.name as Key] ?? ""])) as Record<Key, string>);
  const [form, setForm] = useState(original);
  const [secret, setSecret] = useState<Secret | null>(null);
  const { busy, submit, setProblems, notice, problemFor } = useSubmit(() => {
    onDone(person ? "Changes saved." : secret ? "Profile added and locked. Open it with its password." : "Profile added.");
    if (!person) setForm(original);
    setSecret(null);
  });

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const problems = [...unfinishedDates(event.currentTarget), ...(secret ? problemsWith(secret) : [])];
    if (problems.length) return setProblems(problems);
    const changed = Object.fromEntries(
      Object.entries(form).filter(([name, value]) => value !== original[name as Key]).map(([name, value]) => [name, value || null]),
    );
    void submit(() =>
      send(
        person
          ? api.PATCH("/api/people/{person_id}", { params: { path: { person_id: person.id } }, body: changed })
          : api.POST("/api/people", { body: { ...changed, name: form.name, password: secret && { password: secret.password, hint: secret.hint || null } } }),
      ),
    );
  }

  return (
    <form onSubmit={save} noValidate>
      {notice}
      <div className="fields">
        {FIELDS.map((item) => (
          <FieldInput
            key={item.name}
            field={item}
            original={original[item.name as Key]}
            value={form[item.name as Key]}
            problem={problemFor(item.name)}
            onChange={(value) => setForm({ ...form, [item.name]: value })}
          />
        ))}
      </div>
      {!person && (
        <>
          <label className="check spaced">
            <input type="checkbox" checked={secret !== null} onChange={(event) => setSecret(event.target.checked ? NO_SECRET : null)} />
            Protect this profile with a password
          </label>
          {secret && (
            <>
              <p className="quiet">The profile locks as soon as it is added. {PASSWORD_LIMITS} Anyone can read the hint.</p>
              <SecretFields secret={secret} onChange={setSecret} problemFor={problemFor} />
            </>
          )}
        </>
      )}
      <div className="dialog-buttons">
        <button className="primary" disabled={busy}>
          {person ? "Save changes" : "Add profile"}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}

type Secret = { password: string; again: string; hint: string };
const NO_SECRET: Secret = { password: "", again: "", hint: "" };
const SECRET_FIELDS = [
  { name: "password", label: "New password", type: "password", longest: 1000 },
  { name: "again", label: "New password again", type: "password", longest: 1000 },
  { name: "hint", label: "Password hint", type: "text", longest: 500 },
] as const;

function problemsWith({ password, again }: Secret): Problem[] {
  if (!password) return [{ field: "password", message: "Password cannot be blank." }];
  return password === again ? [] : [{ field: "again", message: "The two passwords do not match." }];
}

function SecretFields({ secret, onChange, problemFor }: { secret: Secret; onChange: (secret: Secret) => void; problemFor: (name: string) => string | undefined }) {
  return (
    <div className="fields spaced">
      {SECRET_FIELDS.map(({ name, label, type, longest }) => (
        <div key={name} className="field">
          <label>
            <span>{label}</span>
            <input
              type={type}
              autoComplete={type === "password" ? "new-password" : "off"}
              maxLength={longest}
              value={secret[name]}
              aria-invalid={Boolean(problemFor(name))}
              aria-describedby={problemFor(name) ? `${name}-problem` : undefined}
              onChange={(event) => onChange({ ...secret, [name]: event.target.value })}
            />
          </label>
          {problemFor(name) && (
            <p className="problem" id={`${name}-problem`}>
              {problemFor(name)}
            </p>
          )}
        </div>
      ))}
    </div>
  );
}

const PASSWORD_LIMITS = "A forgotten password cannot be recovered. The password does not encrypt the database file.";

function PasswordForm({ person, onDone, onCancel }: { person: Person; onDone: (message: string) => void; onCancel: () => void }) {
  const [secret, setSecret] = useState(NO_SECRET);
  const { busy, submit, setProblems, notice, problemFor } = useSubmit(() => onDone("Password saved. The profile is now locked."));

  function save(event: FormEvent) {
    event.preventDefault();
    const problems = problemsWith(secret);
    if (problems.length) return setProblems(problems);
    void submit(() =>
      send(api.PUT("/api/people/{person_id}/password", { params: { path: { person_id: person.id } }, body: { password: secret.password, hint: secret.hint || null } })),
    );
  }

  return (
    <form onSubmit={save} noValidate>
      <p>Saving locks this profile at once. {PASSWORD_LIMITS}</p>
      {notice}
      <SecretFields secret={secret} onChange={setSecret} problemFor={problemFor} />
      <p className="quiet">Anyone can read the hint. Leaving it blank removes any earlier hint.</p>
      <div className="dialog-buttons">
        <button className="primary" disabled={busy}>
          Save password and lock
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Confirm({ children, yes, no, action, onDone, onCancel }: { children: ReactNode; yes: string; no: string; action: () => Promise<unknown>; onDone: () => void; onCancel: () => void }) {
  const { busy, submit, notice } = useSubmit(onDone);
  return (
    <>
      {notice}
      {children}
      <div className="dialog-buttons">
        <button onClick={onCancel}>{no}</button>
        <button className="danger" disabled={busy} onClick={() => submit(action)}>
          {yes}
        </button>
      </div>
    </>
  );
}

type Open = { kind: "add" } | { kind: "edit" | "password" | "remove-password" | "delete"; person: Person };

const pathOf = (person: Person) => ({ params: { path: { person_id: person.id } } });

export function Family() {
  const { people, demo, reloadPeople, announce } = useApp();
  const [asked, setOpen] = useState<Open | null>(null);
  const open = asked && ("person" in asked ? people.some((person) => person.id === asked.person.id && !person.locked) : true) ? asked : null;
  if (asked && !open) setOpen(null);
  const isLate = useIsLate();
  const [notice, setNotice] = useState<{ tone: "good" | "problem"; text: string } | null>(null);
  const close = () => setOpen(null);

  function done(text: string, form: Open | null = null) {
    setOpen((current) => (current === form ? null : current));
    setNotice({ tone: "good", text });
    reloadPeople();
  }

  async function lock(person: Person) {
    try {
      await send(api.POST("/api/people/{person_id}/lock", { params: { path: { person_id: person.id } } }));
      done("The profile is locked.");
    } catch (error) {
      if (isLate(error)) announce(<Notice tone="problem">The profile may still be open. {messageOf(error)}</Notice>, person.id);
      else setNotice({ tone: "problem", text: messageOf(error) });
    }
  }

  if (people.length === 0 && !demo)
    return (
      <>
        <PageTitle title="Welcome">Keep your family's health records on this computer. Start by adding the first profile.</PageTitle>
        <PersonForm person={null} onDone={done} />
      </>
    );

  return (
    <>
      <PageTitle title="Profiles">{demo ? "The demo's fictional family. Profiles cannot be changed." : "Everyone whose records are kept here."}</PageTitle>
      {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
      {!demo && (
        <button className="primary" onClick={() => setOpen({ kind: "add" })}>
          Add a profile
        </button>
      )}
      <ul className="profiles">
        {people.map((person) => {
          const name = person.locked ? `Locked profile ${person.id}` : person.name;
          return (
            <li key={person.id} aria-label={name} className={colorOf(people, person.id)}>
              <h2>{name}</h2>
              {!person.locked && (
                <p className="quiet">
                  {[person.relationship, person.date_of_birth && `Born ${formatDate(person.date_of_birth)}`, person.has_password && "Has a password"]
                    .filter(Boolean)
                    .join(". ")}
                </p>
              )}
              <div className="profile-actions">
                <a className="button primary" href={hrefFor(person.id, "dashboard")}>
                  Open
                </a>
                {!person.locked && !demo && (
                  <>
                    <button onClick={() => setOpen({ kind: "edit", person })}>Edit</button>
                    <button onClick={() => setOpen({ kind: "password", person })}>{person.has_password ? "Change password" : "Set password"}</button>
                    {person.has_password && (
                      <>
                        <button onClick={() => setOpen({ kind: "remove-password", person })}>Remove password</button>
                        <button onClick={() => lock(person)}>Lock now</button>
                      </>
                    )}
                    <button className="danger" onClick={() => setOpen({ kind: "delete", person })}>
                      Delete
                    </button>
                  </>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {open?.kind === "add" && (
        <Dialog title="Add a profile" onClose={close}>
          <PersonForm person={null} onDone={(text) => done(text, open)} onCancel={close} />
        </Dialog>
      )}
      {open?.kind === "edit" && (
        <Dialog title={`Edit ${open.person.name}`} onClose={close}>
          <PersonForm person={open.person} onDone={(text) => done(text, open)} onCancel={close} />
        </Dialog>
      )}
      {open?.kind === "password" && (
        <Dialog title={`Password for ${open.person.name}`} onClose={close}>
          <PasswordForm person={open.person} onDone={(text) => done(text, open)} onCancel={close} />
        </Dialog>
      )}
      {open?.kind === "remove-password" && (
        <Dialog title={`Remove the password for ${open.person.name}?`} onClose={close}>
          <Confirm
            yes="Remove password"
            no="Keep password"
            action={() => send(api.DELETE("/api/people/{person_id}/password", pathOf(open.person)))}
            onDone={() => done(`Password removed for ${open.person.name}.`, open)}
            onCancel={close}
          >
            <p>Anyone using this app will be able to read these records.</p>
          </Confirm>
        </Dialog>
      )}
      {open?.kind === "delete" && (
        <Dialog title={`Delete ${open.person.name}?`} onClose={close}>
          <Confirm
            yes={`Delete ${open.person.name} and all records`}
            no="Keep profile"
            action={() => send(api.DELETE("/api/people/{person_id}", pathOf(open.person)))}
            onDone={() => done(`${open.person.name} and all their records were deleted.`, open)}
            onCancel={close}
          >
            <p>This deletes {open.person.name}'s profile and all of their records. It cannot be undone.</p>
          </Confirm>
        </Dialog>
      )}
    </>
  );
}
