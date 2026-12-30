import { useState, type MouseEvent, type ReactNode } from "react";
import { download, upload, type Person, type Schemas } from "../api/client";
import { useApp } from "../people";
import { Dialog, isLocked, LateFailure, messageOf, Notice, PageTitle, useIsShown } from "../ui";
import "./app-pages.css";

const EVERYONE_LOCKED = "Unlock every locked profile first. This covers everyone's records.";

function Outcome({ result }: { result: Schemas["Imported"] }) {
  const counts = result.counts && Object.entries(result.counts);
  const nothing = counts !== null && counts !== undefined && counts.every(([, count]) => count === 0);
  return (
    <Notice tone={nothing ? "problem" : "good"}>
      <p>{nothing ? "Nothing was imported." : counts ? "Import finished." : "Backup restored."}</p>
      {!nothing && counts && (
        <ul>
          {counts.map(([name, count]) => (
            <li key={name}>
              {name.replaceAll("_", " ")}: {count}
            </li>
          ))}
        </ul>
      )}
      {result.skipped.length > 0 && (
        <>
          <p>Skipped: {result.skipped.length}</p>
          <ul>
            {result.skipped.map((reason, index) => (
              <li key={index}>{reason}</li>
            ))}
          </ul>
        </>
      )}
    </Notice>
  );
}

type ImporterProps = { title: string; button: string; accept: string; path: string; replaceable?: boolean; blocked?: boolean; personId?: number };

function Importer({ title, button, accept, path, replaceable, blocked, personId }: ImporterProps) {
  const { reloadPeople, recordsReplaced, announce } = useApp();
  const [file, setFile] = useState<File | null>(null);
  const [round, setRound] = useState(0);
  const [replace, setReplace] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Schemas["Imported"] | null>(null);
  const [failure, setFailure] = useState<ReactNode>(null);
  const isShown = useIsShown();

  async function run() {
    setConfirming(false);
    setBusy(true);
    setResult(null);
    setFailure(null);
    try {
      const imported = await upload(replace ? `${path}?clear_existing=true` : path, file!);
      // This may replace or lock the open profile and take this page away, so the result goes above it.
      if (replaceable || !isShown()) announce(<Outcome result={imported} />, personId);
      else setResult(imported);
      // A new input, so the same file cannot be imported twice by another click.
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
    <div className="importer" role="group" aria-label={title}>
      <h3>{title}</h3>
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
  const links = [
    [`${base}/fhir?version=R4`, `Export FHIR R4 for ${who}`],
    [`${base}/fhir?version=R5`, `Export FHIR R5 for ${who}`],
    [`${base}/backup`, `Export JSON backup for ${who}`],
  ];
  return (
    <ul className="downloads">
      {links.map(([href, label]) => (
        <li key={href}>
          <Download href={href!}>{label}</Download>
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
        <section aria-label="Import CSV">
          <h2>Import CSV for {person.name}</h2>
          <Importer title="Labs CSV" button="Import labs" accept=".csv,text/csv" path={`/api/people/${person.id}/import/labs`} personId={person.id} />
          <Importer title="Wearables CSV" button="Import wearables" accept=".csv,text/csv" path={`/api/people/${person.id}/import/wearables`} personId={person.id} />
        </section>
      )}
      <section aria-label="Sample files">
        <h2>Sample CSV files</h2>
        <ul className="downloads">
          <li>
            <a href="/api/samples/labs" download>
              Download sample labs CSV
            </a>
          </li>
          <li>
            <a href="/api/samples/wearables" download>
              Download sample wearables CSV
            </a>
          </li>
        </ul>
      </section>
      <section aria-label="Export">
        <h2>Export</h2>
        <Exports base={`/api/people/${person.id}/export`} who={person.name} />
        {locked ? (
          <>
            <p className="quiet">{EVERYONE_LOCKED}</p>
            <p className="examples">
              <button disabled>Export FHIR R4 for everyone</button>
              <button disabled>Export FHIR R5 for everyone</button>
              <button disabled>Export JSON backup for everyone</button>
            </p>
          </>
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
