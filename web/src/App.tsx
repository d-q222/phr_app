import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, send, whenLocked, type Person } from "./api/client";
import { PAGES, RECORD_INTROS, type PageId } from "./pages";
import { RecordPage } from "./pages/RecordPage";
import { AppContext, colourOf, Unlock, useApp, type AppData } from "./people";
import { goTo, hrefFor, useRoute } from "./route";
import { messageOf, Notice } from "./ui";

const LOCK_AFTER_MS = 15 * 60_000;
const CHECK_EVERY_MS = 60_000;

export function App() {
  const [data, setData] = useState<Pick<AppData, "people" | "recordTypes" | "ai" | "demo"> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [announcement, announce] = useState<ReactNode>(null);

  const reloadPeople = useCallback(() => {
    send(api.GET("/api/people")).then(
      (people) => setData((current) => current && { ...current, people }),
      (failure: unknown) => setError(messageOf(failure)),
    );
  }, []);

  const reloadAi = useCallback(async () => {
    const ai = await send(api.GET("/api/ai"));
    setData((current) => current && { ...current, ai });
  }, []);

  useEffect(() => {
    Promise.all([send(api.GET("/api/people")), send(api.GET("/api/record-types")), send(api.GET("/api/ai")), send(api.GET("/api/health"))]).then(
      ([people, recordTypes, ai, health]) => setData({ people, recordTypes, ai, demo: Boolean(health.demo) }),
      (failure: unknown) => setError(messageOf(failure)),
    );
    whenLocked(reloadPeople);
    return () => whenLocked(() => {});
  }, [reloadPeople]);

  useLockWhenQuiet(data?.people ?? [], reloadPeople);

  const context = useMemo(() => data && { ...data, reloadPeople, reloadAi, announce }, [data, reloadPeople, reloadAi]);
  if (error)
    return (
      <main className="start">
        <Notice tone="problem">
          Records could not be loaded. This does not mean there are none. {error}{" "}
          <button className="link" onClick={() => globalThis.location.reload()}>
            Try again
          </button>
        </Notice>
      </main>
    );
  if (!context) return <main className="start quiet">Loading</main>;
  return (
    <AppContext value={context}>
      <Shell announcement={announcement} />
    </AppContext>
  );
}

/**
 * The server locks a profile after 15 quiet minutes. While someone is reading or typing this keeps it
 * open; once they stop, it asks again so the records also leave the screen.
 */
function useLockWhenQuiet(people: Person[], reloadPeople: () => void) {
  const isOpen = people.some((person) => person.has_password && !person.locked);
  useEffect(() => {
    if (!isOpen) return;
    let lastUsed = Date.now();
    let lastAsked = Date.now();
    const used = () => (lastUsed = Date.now());
    const events = ["pointerdown", "keydown", "wheel"] as const;
    events.forEach((name) => globalThis.addEventListener(name, used, { passive: true }));
    const timer = globalThis.setInterval(() => {
      if (lastUsed > lastAsked || Date.now() - lastAsked > LOCK_AFTER_MS + CHECK_EVERY_MS / 2) {
        lastAsked = Date.now();
        reloadPeople();
      }
    }, CHECK_EVERY_MS);
    return () => {
      events.forEach((name) => globalThis.removeEventListener(name, used));
      globalThis.clearInterval(timer);
    };
  }, [isOpen, reloadPeople]);
}

function Shell({ announcement }: { announcement: ReactNode }) {
  const { people, demo, announce } = useApp();
  const route = useRoute();
  const isAboutPerson = route.personId !== null || !route.page;
  const person = people.find((item) => item.id === route.personId) ?? (isAboutPerson && route.personId === null ? people[0] : undefined);
  const personPage = isAboutPerson && person ? route.page || "dashboard" : "dashboard";

  return (
    <div className={person ? `app ${colourOf(people, person.id)}` : "app"}>
      <a className="skip" href="#content" onClick={(event) => (event.preventDefault(), document.getElementById("content")?.focus())}>
        Skip to the records
      </a>
      <header className="top">
        <p className="app-name">Family Health Record</p>
        {demo && <p className="demo">Demo with a fictional family. Nothing can be saved.</p>}
      </header>
      <nav className="people" aria-label="Family members">
        {people.map((item) => (
          <a key={item.id} className={`tab ${colourOf(people, item.id)}`} href={hrefFor(item.id, item === person ? personPage : route.personId === null ? "dashboard" : personPage)} aria-current={item === person ? "true" : undefined}>
            {item.locked ? `Locked profile ${item.id}` : item.name}
          </a>
        ))}
        <a className="tab tab-plain" href={hrefFor(null, "family")} aria-current={route.page === "family" ? "true" : undefined}>
          Manage profiles
        </a>
      </nav>
      <div className="folder">
        <PageMenu person={person} page={isAboutPerson ? personPage : route.page} />
        <main id="content" tabIndex={-1}>
          {announcement && (
            <div className="announcement">
              {announcement}
              <button onClick={() => announce(null)}>Close this message</button>
            </div>
          )}
          <CurrentPage key={person?.id ?? "none"} person={person} page={isAboutPerson ? personPage : route.page} unknownPerson={route.personId !== null && !person} />
        </main>
      </div>
      <footer>
        This app keeps records. It does not diagnose, and it is not for emergencies. If something feels urgent, call your local emergency number.
      </footer>
    </div>
  );
}

function PageMenu({ person, page }: { person?: Person; page: string }) {
  const { people } = useApp();
  const groups = [...new Set(PAGES.map((item) => item.group))];
  const target = person ?? people[0];
  const choices = PAGES.filter((item) => !item.aboutPerson || target);
  const href = (item: (typeof PAGES)[number]) => hrefFor(item.aboutPerson && target ? target.id : null, item.id);
  return (
    <>
      <nav className="pages" aria-label="Pages">
        {groups.map((group) => (
          <div key={group}>
            <h2>{group}</h2>
            <ul>
              {choices
                .filter((item) => item.group === group)
                .map((item) => (
                  <li key={item.id}>
                    <a href={href(item)} aria-current={item.id === page ? "page" : undefined}>
                      {item.title}
                    </a>
                  </li>
                ))}
            </ul>
          </div>
        ))}
      </nav>
      <label className="page-picker">
        Page
        <select
          value={page}
          onChange={(event) => {
            const chosen = PAGES.find((item) => item.id === event.target.value)!;
            goTo(chosen.aboutPerson && target ? target.id : null, chosen.id);
          }}
        >
          {choices.map((item) => (
            <option key={item.id} value={item.id}>
              {item.title}
            </option>
          ))}
        </select>
      </label>
    </>
  );
}

function CurrentPage({ person, page, unknownPerson }: { person?: Person; page: string; unknownPerson: boolean }) {
  const { recordTypes } = useApp();
  const known = PAGES.find((item) => item.id === page);
  if (unknownPerson || (page && !known)) return <Notice tone="problem">There is no such page. Choose a person or a page from the menu.</Notice>;
  if (known && !known.aboutPerson) {
    const Page = known.component!;
    return <Page />;
  }
  if (!person) {
    const Family = PAGES.find((item) => item.id === "family")!.component!;
    return <Family />;
  }
  if (person.locked) return <Unlock person={person} />;
  if (known?.personComponent) {
    const Page = known.personComponent;
    return <Page person={person} />;
  }
  const type = recordTypes.find((item) => item.table === page)!;
  return <RecordPage key={page} personId={person.id} type={type} intro={RECORD_INTROS[page as PageId] ?? ""} />;
}
