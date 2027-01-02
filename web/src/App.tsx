import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, send, whenLocked, type Person } from "./api/client";
import { keepChangesHere } from "./api/tryout";
import { EmergencyCard } from "./EmergencyCard";
import { Icon } from "./icons";
import { MAIN_PAGES, PAGES } from "./pages";
import { Family } from "./pages/Family";
import { RecordPage } from "./pages/RecordPage";
import { AppContext, colorOf, KeepTalks, Unlock, useApp, type AppData } from "./people";
import { hrefFor, isAddressEmpty, useRoute } from "./route";
import { messageOf, Notice, PageIcon, placeOf } from "./ui";

const LOCK_AFTER_MS = 15 * 60_000;
const CHECK_EVERY_MS = 60_000;

type Announcement = { message: ReactNode; personId: number | null };

function trackRequests() {
  let asked = 0;
  let answered = 0;
  let replaced = Infinity;
  return {
    ask: () => ++asked,
    isLatest: (turn: number) => turn === asked,
    isNews: (turn: number) => turn > answered && Boolean((answered = turn)),
    isReplacing: () => replaced < Infinity,
    replaceFromNext: () => void (replaced = asked + 1),
    finishReplacing: (turn: number) => {
      if (turn < replaced) return false;
      replaced = Infinity;
      return true;
    },
  };
}

export function App() {
  const [data, setData] = useState<Pick<AppData, "people" | "recordTypes" | "ai" | "demo"> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState<Announcement | null>(null);
  const announce = useCallback((message: ReactNode, personId: number | null = null) => setAnnouncement(message ? { message, personId } : null), []);
  if (announcement && announcement.personId !== null && data && !data.people.some((person) => person.id === announcement.personId && !person.locked))
    setAnnouncement(null);
  const [isReplaced, setIsReplaced] = useState(false);
  const [edition, setEdition] = useState(0);
  const [requests] = useState(trackRequests);

  const loadPeople = useCallback(
    async (inUse: boolean, mayFail = false) => {
      const turn = requests.ask();
      let people;
      try {
        people = await send(api.GET("/api/people", { params: { query: { in_use: inUse } } }));
      } catch (failure) {
        const mustSay = !mayFail || requests.isReplacing();
        if (mustSay && requests.isLatest(turn)) setError(messageOf(failure));
        return;
      }
      if (!requests.isNews(turn)) return;
      setData((current) => current && { ...current, people });
      if (!requests.finishReplacing(turn)) return;
      setIsReplaced(false);
      setEdition((current) => current + 1);
    },
    [requests],
  );
  const startAgain = useCallback(() => {
    requests.replaceFromNext();
    setIsReplaced(true);
    loadPeople(true);
  }, [requests, loadPeople]);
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

  useEffect(() => {
    Promise.all([send(api.GET("/api/people")), send(api.GET("/api/record-types")), send(api.GET("/api/ai")), send(api.GET("/api/health"))]).then(
      ([people, recordTypes, ai, health]) => {
        keepChangesHere(Boolean(health.demo));
        setData({ people, recordTypes, ai, demo: Boolean(health.demo) });
      },
      (failure: unknown) => setError(messageOf(failure)),
    );
    whenLocked(reloadPeople);
    return () => whenLocked(() => {});
  }, [reloadPeople]);

  useLockWhenQuiet(data?.people ?? [], loadPeople);

  const context = useMemo(() => data && { ...data, reloadPeople, recordsReplaced, announce }, [data, reloadPeople, recordsReplaced, announce]);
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
      <KeepTalks key={edition}>
        <Shell announcement={announcement} />
      </KeepTalks>
    </AppContext>
  );
}

function useOtherTabs(hear: (news: unknown) => void): (news: "people" | "replaced") => void {
  const channel = useRef<BroadcastChannel | null>(null);
  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") return;
    const open = (channel.current = new BroadcastChannel("people-changed"));
    open.addEventListener("message", (event) => hear(event.data));
    return () => open.close();
  }, [hear]);
  return useCallback((news) => channel.current?.postMessage(news), []);
}

function useLockWhenQuiet(people: Person[], loadPeople: (inUse: boolean, mayFail: boolean) => void) {
  const isOpen = people.some((person) => person.has_password && !person.locked);
  useEffect(() => {
    if (!isOpen) return;
    let lastUsed = Date.now();
    let lastAsked = Date.now();
    const used = () => {
      const wasQuiet = Date.now() - lastUsed > CHECK_EVERY_MS;
      lastUsed = Date.now();
      if (wasQuiet) ask();
    };
    const ask = () => {
      const inUse = lastUsed > lastAsked;
      lastAsked = Date.now();
      loadPeople(inUse, Date.now() - lastUsed < LOCK_AFTER_MS);
    };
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
    if (route.personId === null && !route.page && isAddressEmpty() && first !== undefined) globalThis.location.replace(hrefFor(first, "dashboard"));
  }, [route, first]);
  useKeepFocus();
  const [lastOpen, setLastOpen] = useState<number | null>(null);
  if (person && person.id !== lastOpen) setLastOpen(person.id);
  const personPage = isAboutPerson && person ? route.page || "dashboard" : "dashboard";

  const page = isAboutPerson ? personPage : route.page;
  const target = person ?? people.find((item) => item.id === lastOpen) ?? people[0];

  return (
    <div className={person ? `app ${colorOf(people, person.id)}` : "app"}>
      <a className="skip" href="#content" onClick={(event) => (event.preventDefault(), document.getElementById("content")?.focus())}>
        Skip to the records
      </a>
      <header className="side">
        <div>
          <p className="app-name">Family Health Record</p>
          {demo && <p className="demo">A fictional family. Try changing a record. Only you see it, until you reload.</p>}
        </div>
        <nav className="people" aria-label="Family members">
          {people.map((item) => (
            <a
              key={item.id}
              className={`tab ${colorOf(people, item.id)}`}
              href={hrefFor(item.id, route.personId === null && item !== person ? "dashboard" : personPage)}
              aria-current={item === person ? "true" : undefined}
            >
              {nameOf(item)}
            </a>
          ))}
          <a className="tab tab-plain" href={hrefFor(null, "family")} aria-current={route.page === "family" ? "true" : undefined}>
            Manage profiles
          </a>
        </nav>
        {target && <PageMenu target={target} isOpen={Boolean(person)} page={page} />}
        {person && !person.locked && <EmergencyCard key={person.id} person={person} />}
      </header>
      <div className="stage">
        <main id="content" tabIndex={-1} data-page={page}>
          {announcement && (
            <div className="announcement no-print">
              {about && <p>For {about.name}</p>}
              {announcement.message}
              <button onClick={() => announce(null)}>Close this message</button>
            </div>
          )}
          <CurrentPage key={person?.id ?? "none"} person={person} page={page} unknownPerson={route.personId !== null && !person} />
        </main>
        <footer>
          <p>This app keeps records. It does not diagnose, and it is not for emergencies. If something feels urgent, call your local emergency number.</p>
          <Colors />
        </footer>
      </div>
    </div>
  );
}

function Colors() {
  const [isDark, setIsDark] = useState(document.documentElement.dataset.colors === "dark");
  function change() {
    const colors = isDark ? "bright" : "dark";
    document.documentElement.dataset.colors = colors;
    localStorage.setItem("colors", colors);
    setIsDark(!isDark);
  }
  return <button onClick={change}>{isDark ? "Use bright colors" : "Use dark colors"}</button>;
}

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

function PageMenu({ target, isOpen, page }: { target: Person; isOpen: boolean; page: string }) {
  const isMain = MAIN_PAGES.some((item) => item.id === page);
  const current = (id: string) => (id === page ? "page" : isOpen && !isMain && id === "all" ? "true" : undefined);
  return (
    <nav className="pages" aria-label={isOpen ? "Pages" : `Pages for ${nameOf(target)}`}>
      {MAIN_PAGES.map((item) => (
        <a key={item.id} href={hrefFor(target.id, item.id)} aria-current={current(item.id)}>
          <Icon name={item.icon} />
          {item.title}
        </a>
      ))}
    </nav>
  );
}

function CurrentPage({ person, page, unknownPerson }: { person?: Person; page: string; unknownPerson: boolean }) {
  const { recordTypes } = useApp();
  const known = PAGES.find((item) => item.id === page);
  if (unknownPerson || (page && !known)) return <Notice tone="problem">There is no such page. Choose a person or a page from the menu.</Notice>;
  if (known && !known.aboutPerson) {
    const Page = known.component;
    return Page ? <Page /> : null;
  }
  if (!person) return <Family />;
  if (person.locked) return <Unlock person={person} />;
  if (!known) return null;
  const isMain = MAIN_PAGES.some((item) => item.id === known.id);
  const type = recordTypes.find((item) => item.table === page);
  const Page = known.personComponent;
  return (
    <PageIcon value={isMain ? undefined : known.icon}>
      {!isMain && (
        <a className="back" href={hrefFor(person.id, "all")}>
          <Icon name="back" />
          All records
        </a>
      )}
      {Page ? <Page person={person} /> : type && <RecordPage key={page} personId={person.id} type={type} intro={known.intro} />}
    </PageIcon>
  );
}
