import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, send, whenLocked, type Person } from "./api/client";
import { PAGES, RECORD_INTROS, type PageId } from "./pages";
import { RecordPage } from "./pages/RecordPage";
import { AppContext, colorOf, Unlock, useApp, type AppData } from "./people";
import { goTo, hrefFor, useRoute } from "./route";
import { messageOf, Notice, placeOf } from "./ui";

const LOCK_AFTER_MS = 15 * 60_000;
const CHECK_EVERY_MS = 60_000;

type Announcement = { message: ReactNode; personId: number | null };

export function App() {
  const [data, setData] = useState<Pick<AppData, "people" | "recordTypes" | "ai" | "demo"> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState<Announcement | null>(null);
  const announce = useCallback((message: ReactNode, personId: number | null = null) => setAnnouncement(message ? { message, personId } : null), []);
  if (announcement && announcement.personId !== null && data && !data.people.some((person) => person.id === announcement.personId && !person.locked))
    setAnnouncement(null); // what is said about someone goes when their profile locks, like the rest of their record
  /** While every record is being replaced nothing is shown, since the ids on a page now mean something else. */
  const [isReplaced, setIsReplaced] = useState(false);
  const [edition, setEdition] = useState(0); // and every page starts afresh, however fast the new list comes
  const replaced = useRef(Infinity);

  const asked = useRef(0);
  const answered = useRef(0);
  /** Failing to ask clears the screen, unless nothing suggests that a profile was locked. */
  const loadPeople = useCallback((inUse: boolean, mayFail = false) => {
    const turn = ++asked.current;
    // Older news than what is on the screen is dropped. A newer question that failed is no news.
    const isNews = () => turn > answered.current && Boolean((answered.current = turn));
    send(api.GET("/api/people", { params: { query: { in_use: inUse } } })).then(
      (people) => {
        if (!isNews()) return;
        setData((current) => current && { ...current, people });
        if (turn < replaced.current) return;
        replaced.current = Infinity;
        setIsReplaced(false);
        setEdition((current) => current + 1);
      },
      (failure: unknown) => {
        const mustSay = !mayFail || replaced.current < Infinity;
        if (mustSay && turn === asked.current) setError(messageOf(failure));
      },
    );
  }, []);
  const startAgain = useCallback(() => {
    replaced.current = asked.current + 1;
    setIsReplaced(true);
    loadPeople(true);
  }, [loadPeople]);
  const hear = useCallback(
    (news: unknown) => {
      if (news !== "replaced") return loadPeople(false);
      startAgain();
      announce("Everything was replaced from a backup in another window, so this page was opened again.");
    },
    [loadPeople, startAgain, announce],
  );
  const tellOtherTabs = useOtherTabs(hear);
  const reloadPeople = useCallback(() => {
    loadPeople(true);
    tellOtherTabs("people");
  }, [loadPeople, tellOtherTabs]);
  const recordsReplaced = useCallback(() => {
    startAgain();
    tellOtherTabs("replaced");
  }, [startAgain, tellOtherTabs]);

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

  useLockWhenQuiet(data?.people ?? [], loadPeople);

  const context = useMemo(() => data && { ...data, reloadPeople, recordsReplaced, reloadAi, announce }, [data, reloadPeople, recordsReplaced, reloadAi, announce]);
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
  if (!context || isReplaced) return <main className="start quiet">Loading</main>;
  return (
    <AppContext value={context}>
      <Shell key={edition} announcement={announcement} />
    </AppContext>
  );
}

/** Two tabs show the same records, so locking, unlocking or importing in one is seen by the other at once. */
function useOtherTabs(hear: (news: unknown) => void): (news: "people" | "replaced") => void {
  const channel = useRef<BroadcastChannel | null>(null);
  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") return;
    const open = (channel.current = new BroadcastChannel("people-changed"));
    open.onmessage = (event) => hear(event.data);
    return () => open.close();
  }, [hear]);
  return useCallback((news) => channel.current?.postMessage(news), []);
}

/**
 * The server locks a profile after 15 quiet minutes. Someone reading or typing keeps it open. Once
 * they stop, this only looks, so that the records also leave the screen when the lock falls.
 */
function useLockWhenQuiet(people: Person[], loadPeople: (inUse: boolean, mayFail: boolean) => void) {
  const isOpen = people.some((person) => person.has_password && !person.locked);
  useEffect(() => {
    if (!isOpen) return;
    let lastUsed = Date.now();
    let lastAsked = Date.now();
    const used = () => {
      const wasQuiet = Date.now() - lastUsed > CHECK_EVERY_MS;
      lastUsed = Date.now();
      if (wasQuiet) ask(); // the lock may be seconds away
    };
    const ask = () => {
      const inUse = lastUsed > lastAsked;
      lastAsked = Date.now();
      loadPeople(inUse, Date.now() - lastUsed < LOCK_AFTER_MS);
    };
    // Timers stop while a computer sleeps, so coming back asks at once.
    const returned = () => Date.now() - lastAsked > CHECK_EVERY_MS && ask();
    const events = ["pointerdown", "keydown", "wheel"] as const;
    globalThis.addEventListener("focus", returned);
    events.forEach((name) => globalThis.addEventListener(name, used, { passive: true }));
    const timer = globalThis.setInterval(ask, CHECK_EVERY_MS);
    return () => {
      globalThis.removeEventListener("focus", returned);
      events.forEach((name) => globalThis.removeEventListener(name, used));
      globalThis.clearInterval(timer);
    };
  }, [isOpen, loadPeople]);
}

function Shell({ announcement }: { announcement: Announcement | null }) {
  const { people, demo, announce } = useApp();
  const route = useRoute();
  const isAboutPerson = route.personId !== null || !route.page;
  const person = people.find((item) => item.id === route.personId) ?? (isAboutPerson && route.personId === null ? people[0] : undefined);
  const about = people.find((item) => item.id === announcement?.personId);
  const first = people[0]?.id;
  useEffect(() => {
    // The list can change order, so an address that names nobody would drift from person to person.
    if (route.personId === null && !route.page && first !== undefined) globalThis.location.replace(hrefFor(first, "dashboard"));
  }, [route, first]);
  useKeepFocus();
  // "AI settings" is about nobody. The menu still leads back to whoever was open, never to the first person.
  const [lastOpen, setLastOpen] = useState<number | null>(null);
  if (person && person.id !== lastOpen) setLastOpen(person.id);
  const personPage = isAboutPerson && person ? route.page || "dashboard" : "dashboard";

  return (
    <div className={person ? `app ${colorOf(people, person.id)}` : "app"}>
      <a className="skip" href="#content" onClick={(event) => (event.preventDefault(), document.getElementById("content")?.focus())}>
        Skip to the records
      </a>
      <header className="top">
        <p className="app-name">Family Health Record</p>
        {demo && <p className="demo">Demo with a fictional family. Nothing can be saved.</p>}
      </header>
      <nav className="people" aria-label="Family members">
        {people.map((item) => (
          <a key={item.id} className={`tab ${colorOf(people, item.id)}`} href={hrefFor(item.id, item === person ? personPage : route.personId === null ? "dashboard" : personPage)} aria-current={item === person ? "true" : undefined}>
            {nameOf(item)}
          </a>
        ))}
        <a className="tab tab-plain" href={hrefFor(null, "family")} aria-current={route.page === "family" ? "true" : undefined}>
          Manage profiles
        </a>
      </nav>
      <div className="folder">
        <PageMenu target={person ?? people.find((item) => item.id === lastOpen) ?? people[0]} isOpen={Boolean(person)} page={isAboutPerson ? personPage : route.page} />
        <main id="content" tabIndex={-1}>
          {announcement && (
            <div className="announcement">
              {about && <p>For {about.name}</p>}
              {announcement.message}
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

/** When the button in use leaves the page, go on from where it was, and not from the top of the window. */
function useKeepFocus() {
  useEffect(() => {
    let last: Element | null = null;
    let findPlace = placeOf(null);
    const remember = () => {
      last = document.activeElement;
      findPlace = placeOf(last);
    };
    const watcher = new MutationObserver(() => {
      if (last && !last.isConnected && document.activeElement === document.body) findPlace()?.focus({ preventScroll: true });
    });
    document.addEventListener("focusin", remember);
    watcher.observe(document.body, { childList: true, subtree: true });
    return () => {
      document.removeEventListener("focusin", remember);
      watcher.disconnect();
    };
  }, []);
}

const nameOf = (person: Person) => (person.locked ? `Locked profile ${person.id}` : person.name);

function PageMenu({ target, isOpen, page }: { target?: Person; isOpen: boolean; page: string }) {
  const groups = [...new Set(PAGES.map((item) => item.group))];
  const choices = PAGES.filter((item) => !item.aboutPerson || target);
  const href = (item: (typeof PAGES)[number]) => hrefFor(item.aboutPerson && target ? target.id : null, item.id);
  return (
    <>
      <nav className="pages" aria-label="Pages">
        {target && !isOpen && <p className="quiet">For {nameOf(target)}</p>}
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
        Page{target && !isOpen && ` for ${nameOf(target)}`}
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
