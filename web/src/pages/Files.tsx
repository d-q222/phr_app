import { useState, type MouseEvent, type ReactNode } from "react";
import { download, upload, type Person, type Schemas } from "../api/client";
import { formatDate, keyed } from "../format";
import { Icon } from "../icons";
import { useApp } from "../people";
import { Dialog, isLocked, LateFailure, messageOf, Notice, PageTitle, useIsShown } from "../ui";
import "./app-pages.css";

const EVERYONE_LOCKED = "Unlock every locked profile first. This covers everyone's records.";

type Result = Schemas["Imported"] & Partial<Schemas["HealthRecordImported"] & Schemas["AppleHealthImported"]>;

function Outcome({ result }: { result: Result }) {
  const { patient, already_there: alreadyThere = 0, first_day: first, last_day: last } = result;
  const counts = result.counts && Object.entries(result.counts);
  const nothing = counts !== null && counts !== undefined && counts.every(([, count]) => count === 0);
  return (
    <Notice tone={nothing && !alreadyThere ? "problem" : "good"}>
      {patient && <p>{`The file is for ${patient}.`}</p>}
      <p>{nothing ? (alreadyThere ? "Everything this app can read in the file is already here." : "Nothing was imported.") : counts ? "Import finished." : "Backup restored."}</p>
      {!nothing && counts && (
        <ul>
          {counts.filter(([, count]) => count > 0).map(([name, count]) => (
            <li key={name}>
              {name.replaceAll("_", " ")}: {count}
            </li>
          ))}
        </ul>
      )}
      {!nothing && first && last && <p>{`Readings from ${formatDate(first)} to ${formatDate(last)}.`}</p>}
      {!nothing && alreadyThere > 0 && <p>{`Already here, so not added again: ${alreadyThere}`}</p>}
      {result.skipped.length > 0 && (
        <>
          <p>Skipped: {result.skipped.length}</p>
          <ul>
            {keyed(result.skipped, String).map(([key, reason]) => (
              <li key={key}>{reason}</li>
            ))}
          </ul>
        </>
      )}
    </Notice>
  );
}

type ImporterProps = { title: string; children?: ReactNode; button: string; accept: string; path: string; replaceable?: boolean; blocked?: boolean; personId?: number; sample?: string };

function Importer({ title, button, accept, path, replaceable, blocked, personId, sample, children }: ImporterProps) {
  const { reloadPeople, recordsReplaced, announce } = useApp();
  const [file, setFile] = useState<File | null>(null);
  const [round, setRound] = useState(0);
  const [replace, setReplace] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [failure, setFailure] = useState<ReactNode>(null);
  const isShown = useIsShown();
  const heading = `${title[0]?.toUpperCase()}${title.slice(1)}`;

  async function run() {
    if (!file) return;
    setConfirming(false);
    setBusy(true);
    setResult(null);
    setFailure(null);
    try {
      const imported = await upload(replace ? `${path}?clear_existing=true` : path, file);
      if (replaceable || !isShown()) announce(<Outcome result={imported} />, personId);
      else setResult(imported);
      setFile(null);
      setReplace(false);
      setRound(round + 1);
      if (replace) recordsReplaced();
      else reloadPeople();
    } catch (error) {
      const what = <LateFailure error={error} personId={personId} sure="The import failed." unsure="The import may have worked. Look at the records before you import this file again." />;
      if (isShown() && !isLocked(error)) setFailure(what);
      else announce(what, isLocked(error) ? null : personId);
    }
    setBusy(false);
  }

  return (
    <div className="importer" role="group" aria-label={heading}>
      <h3>{heading}</h3>
      {children}
      {result && <Outcome result={result} />}
      {failure}
      <label>
        Choose a file
        <input key={round} type="file" accept={accept} disabled={blocked || busy} onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
      </label>
      {replaceable && (
        <label className="check">
          <input type="checkbox" checked={replace} disabled={blocked || busy} onChange={(event) => setReplace(event.target.checked)} />
          Replace everything already here
        </label>
      )}
      <button disabled={blocked || busy || !file} onClick={() => (replace ? setConfirming(true) : run())}>
        {busy ? "Importing" : button}
      </button>
      {sample && (
        <a className="small" href={sample} download>
          {`Download sample ${title}`}
        </a>
      )}
      {confirming && (
        <Dialog title="Replace everything already here?" onClose={() => setConfirming(false)}>
          <p>Every profile and all of their records in this app are deleted, then the file is imported. Anything not in the file is lost. It cannot be undone.</p>
          <p className="spaced">
            Export a backup first:{" "}
            <Download href="/api/export/backup">Export JSON backup for everyone</Download>
          </p>
          <div className="dialog-buttons">
            <button onClick={() => setConfirming(false)}>Keep my records</button>
            <button className="danger" onClick={run}>
              Delete everything and import
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}

function Download({ href, children }: { href: string; children: ReactNode }) {
  const [error, setError] = useState<string | null>(null);
  function save(event: MouseEvent) {
    event.preventDefault();
    setError(null);
    download(href).catch((failure: unknown) => setError(messageOf(failure)));
  }
  return (
    <>
      <a href={href} download onClick={save}>
        {children}
      </a>
      {error && <Notice tone="problem">Nothing was exported. {error}</Notice>}
    </>
  );
}

function Exports({ base, who }: { base: string; who: string }) {
  const links: [href: string, label: string, about: string][] = [
    [`${base}/backup`, `Export JSON backup for ${who}`, "To restore in this app"],
    [`${base}/fhir?version=R4`, `Export FHIR R4 for ${who}`, "For most hospitals and health apps"],
    [`${base}/fhir?version=R5`, `Export FHIR R5 for ${who}`, "The newer format"],
  ];
  return (
    <ul className="importer downloads">
      {links.map(([href, label, about]) => (
        <li key={href}>
          <Icon name="document" />
          <div>
            <Download href={href}>{label}</Download>
            <p className="quiet small">{about}</p>
          </div>
        </li>
      ))}
    </ul>
  );
}

export function Files({ person }: { person: Person }) {
  const { people, demo } = useApp();
  const locked = people.some((item) => item.locked);
  return (
    <>
      <PageTitle title="Import and export">Bring records in, or save a copy. Exported files are not encrypted.</PageTitle>
      {!demo && (
        <section aria-label="Bring records in">
          <h2>Bring in records for {person.name}</h2>
          <Importer title="hospital or clinic records" button="Import records" accept=".xml,.json,.zip,.smart-health-card" path={`/api/people/${person.id}/import/health-record`} personId={person.id}>
            <p>Most hospitals and clinics let you download your record. Sign in to the patient portal and look for “Download my record”, “Export” or “Health summary”. Choose the zip, XML or JSON file it gives you.</p>
            <p className="quiet small">Brings results, vital signs, medicines, allergies, problems, vaccines, procedures and visits. SMART Health Cards work too. A file with someone else’s birth date is refused.</p>
          </Importer>
          <Importer title="Apple Health" button="Import Apple Health" accept=".zip,.xml" path={`/api/people/${person.id}/import/apple-health`} personId={person.id}>
            <p>On the iPhone, open Health, tap your picture, then “Export All Health Data”. Send the zip to this computer and choose it here.</p>
            <p className="quiet small">
              Brings steps, active minutes, sleep, heart rate, oxygen, weight and blood pressure, from an Apple Watch or any device that saves to Apple Health, and hospital records kept there. The file does not say whose it is, so check that it belongs to {person.name}.
              You can import a newer export later. Only what is new is added.
            </p>
          </Importer>
        </section>
      )}
      {!demo && (
        <section aria-label="Import a spreadsheet">
          <h2>Import a spreadsheet for {person.name}</h2>
          <Importer title="labs CSV" button="Import labs" accept=".csv,text/csv" path={`/api/people/${person.id}/import/labs`} sample="/api/samples/labs" personId={person.id} />
          <Importer title="wearables CSV" button="Import wearables" accept=".csv,text/csv" path={`/api/people/${person.id}/import/wearables`} sample="/api/samples/wearables" personId={person.id} />
        </section>
      )}
      <section aria-label="Export">
        <h2>Save a copy</h2>
        <Exports base={`/api/people/${person.id}/export`} who={person.name} />
        {locked ? (
          <p className="importer quiet">{EVERYONE_LOCKED}</p>
        ) : (
          <Exports base="/api/export" who="everyone" />
        )}
      </section>
      {!demo && (
        <section aria-label="Import for everyone">
          <h2>Import FHIR or a backup</h2>
          <p>These can add or change any profile.</p>
          {locked && <p className="quiet">{EVERYONE_LOCKED}</p>}
          <Importer title="FHIR bundle" button="Import FHIR bundle" accept=".json,application/json" path="/api/import/fhir" replaceable blocked={locked} />
          <Importer title="JSON backup" button="Restore backup" accept=".json,application/json" path="/api/import/backup" replaceable blocked={locked} />
        </section>
      )}
    </>
  );
}
