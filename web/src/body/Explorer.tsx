import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { Flag } from "../flags";
import { countOf, dayInWords } from "../format";
import { Icon } from "../icons";
import { Explain } from "../pages/Explain";
import type { FolderState } from "../pages/folder";
import { hrefFor } from "../route";
import { useLoad } from "../ui";
import { Concerns, type Concern } from "./Concerns";
import { Figure } from "./Figure";
import type { Layer } from "./model";
import type { BodyScene, Hover, PartId, View } from "./scene";
import { Spark } from "./Spark";
import "./body.css";

type Part = Schemas["BodyPart"];
type System = Schemas["BodySystem"];
type Measure = Schemas["Measure"];
export type BodyData = { map: Schemas["BodyMap"]; measures: Measure[]; concerns: Concern[] };

export function useBody(person: Person) {
  const load = useCallback(async (): Promise<BodyData> => {
    const params = { params: { path: { person_id: person.id } } };
    const [map, measures, concerns] = await Promise.all([
      send(api.GET("/api/people/{person_id}/body-map", params)),
      send(api.GET("/api/people/{person_id}/measures", params)),
      send(api.GET("/api/people/{person_id}/concerns", params)),
    ]);
    return { map, measures, concerns };
  }, [person.id]);
  return useLoad(load);
}

const LAYERS: Partial<Record<System["id"], Layer[]>> = { cardiovascular: ["vessels"], hematologic: ["vessels"], musculoskeletal: ["bones", "muscles"] };
const OWN_LAYER: Partial<Record<PartId, Layer>> = { bones: "bones", muscles: "muscles" };
const WHOLE = "general_preventive";

function partsOf(system: System["id"], parts: Part[]): { own: Part[]; linked: Part[] } {
  const own = parts.filter((part) => part.systems.includes(system));
  const linked = parts.filter((part) => part.related_systems.includes(system));
  return own.length ? { own, linked } : { own: linked, linked: [] };
}

type Props = { person: Person; data: BodyData; folder?: FolderState; selected: PartId | null; onSelect: (part: PartId | null) => void; children?: ReactNode };

export function Explorer({ person, data, folder, selected, onSelect, children }: Props) {
  const { systems, parts } = data.map;
  const [system, setSystem] = useState<System["id"] | null>(null);
  const [last, setLast] = useState<PartId | null>(null);
  const shownSystem = systems.find((item) => item.id === system);
  const part = parts.find((item) => item.id === selected);
  const lit = useMemo(() => (system ? new Set(partsOf(system, parts).own.map((item) => item.id)) : null), [system, parts]);
  const view = useMemo<View>(() => {
    const own = selected && OWN_LAYER[selected];
    return {
      selected,
      lit,
      recorded: new Set(parts.filter((item) => item.records).map((item) => item.id)),
      raised: new Set(data.concerns.flatMap((concern) => concern.parts.slice(0, 1))),
      layers: new Set([...((system && LAYERS[system]) ?? []), ...(own ? [own] : [])]),
      reproductive: person.sex === "Female" ? "reproductive_female" : person.sex === "Male" ? "reproductive_male" : "reproductive_organs",
    };
  }, [selected, lit, parts, data.concerns, system, person.sex]);
  const pickSystem = (id: System["id"] | null) => (setSystem(id), onSelect(null));
  const isRaised = (id: System["id"]) => partsOf(id, parts).own.some((item) => view.raised.has(item.id));
  return (
    <div className="explorer">
      <fieldset className="systems" aria-label="Show one system">
        <button aria-pressed={system === null} onClick={() => pickSystem(null)}>
          Whole body
        </button>
        {systems
          .filter((item) => item.id !== WHOLE)
          .map((item) => (
            <button key={item.id} aria-pressed={system === item.id} onClick={() => pickSystem(item.id)}>
              {item.name}
              {isRaised(item.id) && (
                <i>
                  <span className="hidden">, something to raise</span>
                </i>
              )}
            </button>
          ))}
      </fieldset>
      <div className="stage-box">
        <Stage parts={parts} view={view} onSelect={onSelect} />
        <p className="stage-key">
          <span>
            <i className="has" />
            Has records
          </span>
          <span>
            <i className="none" />
            Nothing recorded
          </span>
          {view.raised.size > 0 && (
            <span>
              <i className="raise" />
              Something to raise
            </span>
          )}
        </p>
      </div>
      <div className="explorer-panel">
        {part ? (
          <PartPanel key={part.id} person={person} part={part} data={data} folder={folder} onBack={() => (setLast(part.id), onSelect(null))}>
            {children}
          </PartPanel>
        ) : shownSystem ? (
          <SystemPanel person={person} system={shownSystem} data={data} folder={folder} last={last} onSelect={onSelect} />
        ) : (
          <Overview person={person} data={data} folder={folder} last={last} onSelect={onSelect} />
        )}
      </div>
    </div>
  );
}

const canDraw = () => typeof WebGL2RenderingContext !== "undefined";

function Stage({ parts, view, onSelect }: { parts: Part[]; view: View; onSelect: (part: PartId) => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = useRef<BodyScene | null>(null);
  const latest = useRef({ view, onSelect });
  const [isFlat, setFlat] = useState(() => !canDraw());
  const [isReady, setReady] = useState(false);
  const [hover, setHover] = useState<Hover>(null);
  useEffect(() => {
    latest.current = { view, onSelect };
    scene.current?.show(view).catch(() => undefined);
  }, [view, onSelect]);
  useEffect(() => {
    if (isFlat) return;
    let isGone = false;
    const colors = globalThis.matchMedia("(prefers-color-scheme: dark)");
    const recolor = () => scene.current?.recolor();
    const watch = new MutationObserver(recolor);
    const open = async () => {
      const { createScene } = await import("./scene");
      if (isGone || !canvas.current) return;
      scene.current = createScene(canvas.current, { onPick: (part) => latest.current.onSelect(part), onHover: setHover });
      recolor();
      await scene.current.show(latest.current.view);
      recolor();
      setReady(true);
    };
    open().catch(() => !isGone && setFlat(true));
    colors.addEventListener("change", recolor);
    watch.observe(document.documentElement, { attributeFilter: ["data-colors"] });
    return () => {
      isGone = true;
      colors.removeEventListener("change", recolor);
      watch.disconnect();
      scene.current?.dispose();
      scene.current = null;
    };
  }, [isFlat]);
  const nameOf = (id: PartId) => parts.find((part) => part.id === id)?.name;
  if (isFlat)
    return (
      <div className="stage-3d is-flat">
        <Figure parts={parts} selected={view.selected} lit={view.lit} onSelect={onSelect} />
      </div>
    );
  return (
    <div className="stage-3d" aria-busy={!isReady}>
      <canvas ref={canvas} aria-hidden="true" />
      {!isReady && <p className="stage-note">Drawing the body</p>}
      {hover && (
        <p className="stage-hover" style={{ left: hover.x, top: hover.y }}>
          {nameOf(hover.part)}
        </p>
      )}
      <fieldset className="stage-buttons" aria-label="Move the body">
        <button aria-label="Turn left" onClick={() => scene.current?.turn(-1)}>
          <Icon name="turnLeft" />
        </button>
        <button aria-label="Turn right" onClick={() => scene.current?.turn(1)}>
          <Icon name="turnRight" />
        </button>
        <button aria-label="Closer" onClick={() => scene.current?.zoom(0.8)}>
          <Icon name="plus" />
        </button>
        <button aria-label="Farther" onClick={() => scene.current?.zoom(1.25)}>
          <Icon name="minus" />
        </button>
        <button onClick={() => scene.current?.reset()}>Front</button>
      </fieldset>
    </div>
  );
}

function Raised({ person, concerns, folder, none }: { person: Person; concerns: Concern[]; folder?: FolderState; none: string }) {
  return concerns.length ? <Concerns person={person} concerns={concerns} folder={folder} /> : <p className="quiet">{none}</p>;
}

function Overview({ person, data, folder, last, onSelect }: Pick<Props, "person" | "data" | "folder"> & { last: PartId | null; onSelect: (part: PartId) => void }) {
  return (
    <>
      <h2>Worth raising</h2>
      <p className="quiet small">Things in the records that stand out. They are not a diagnosis. A doctor can say what they mean.</p>
      <Raised person={person} concerns={data.concerns} folder={folder} none="Nothing in the records stands out right now. That does not replace a checkup." />
      <PartList parts={data.map.parts} title="Where the records are" last={last} onSelect={onSelect} />
    </>
  );
}

const FLAGGED = { now: "Flagged by the lab now", earlier: "Flagged earlier" };
const FLAG_ORDER = ["now", "earlier", null];
const takeLostFocus = (element: HTMLElement | null) => void (document.activeElement === document.body && element?.focus());

function PartList({ parts, title, last, onSelect }: { parts: Part[]; title: string; last: PartId | null; onSelect: (part: PartId) => void }) {
  const kept = parts.filter((part) => part.records > 0).toSorted((a, b) => FLAG_ORDER.indexOf(a.flagged) - FLAG_ORDER.indexOf(b.flagged) || b.records - a.records);
  const empty = parts.filter((part) => part.records === 0);
  if (!parts.length) return null;
  return (
    <div>
      <h3>{title}</h3>
      {kept.length > 0 && (
        <ul className="part-list">
          {kept.map((part) => (
            <li key={part.id}>
              <button ref={part.id === last ? takeLostFocus : undefined} onClick={() => onSelect(part.id)}>
                <span>
                  <strong>{part.name}</strong>
                  <small>
                    {countOf(part.records, "record")}
                    {part.latest_date && `, newest ${dayInWords(part.latest_date)}`}
                  </small>
                  {part.flagged && <em className={`is-${part.flagged}`}>{FLAGGED[part.flagged]}</em>}
                </span>
                <Icon name="forward" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {empty.length > 0 && (
        <p className="empty-parts quiet small">
          Nothing recorded for{" "}
          {empty.map((part, index) => (
            <span key={part.id}>
              <button className="link" ref={part.id === last ? takeLostFocus : undefined} onClick={() => onSelect(part.id)}>
                {part.name.toLowerCase()}
              </button>
              {index < empty.length - 1 ? ", " : "."}
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

const touches = (ids: PartId[]) => (item: { parts: PartId[] }) => item.parts.some((id) => ids.includes(id));

function SystemPanel({ person, system, data, folder, last, onSelect }: Pick<Props, "person" | "data" | "folder"> & { system: System; last: PartId | null; onSelect: (part: PartId) => void }) {
  const { own, linked } = partsOf(system.id, data.map.parts);
  const ids = own.map((part) => part.id);
  const concerns = data.concerns.filter(touches(ids));
  const measures = data.measures.filter(touches(ids));
  return (
    <>
      <h2>{system.name}</h2>
      {own.length === 1 && <p>{own[0]?.about}</p>}
      <PartList parts={own} title="Parts of it" last={last} onSelect={onSelect} />
      {concerns.length > 0 && <Raised person={person} concerns={concerns} folder={folder} none="" />}
      <Measures person={person} measures={measures} />
      <PartList parts={linked} title="Also linked to" last={last} onSelect={onSelect} />
    </>
  );
}

function PartPanel({ person, part, data, folder, onBack, children }: Pick<Props, "person" | "data" | "folder" | "children"> & { part: Part; onBack: () => void }) {
  const back = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const button = back.current;
    if (!button) return;
    takeLostFocus(button);
    const { top } = button.getBoundingClientRect();
    if (top < 0 || top > window.innerHeight * 0.7) button.scrollIntoView({ block: "center" });
  }, []);
  const concerns = data.concerns.filter(touches([part.id]));
  return (
    <>
      <button ref={back} className="back link" onClick={onBack}>
        <Icon name="back" />
        All parts
      </button>
      <h2>{part.name}</h2>
      <p>
        {part.about}{" "}
        <a href={part.learn} target="_blank" rel="noreferrer">
          Learn more at MedlinePlus
        </a>
      </p>
      {concerns.length > 0 && <Raised person={person} concerns={concerns} folder={folder} none="" />}
      <Measures person={person} measures={data.measures.filter(touches([part.id]))} />
      {part.records > 0 && <Explain person={person} question={`What do the records say about the ${part.name.toLowerCase()}, and why are they linked to it?`} />}
      {children !== undefined ? children : (
        <p className="more">
          {part.records ? (
            <a href={hrefFor(person.id, "body-map", part.id)}>{part.records === 1 ? "The record" : `All ${part.records} records`} kept for this part</a>
          ) : (
            <span className="quiet">Nothing is recorded for this part yet.</span>
          )}
        </p>
      )}
    </>
  );
}

function Measures({ person, measures }: { person: Person; measures: Measure[] }) {
  if (!measures.length) return null;
  return (
    <ul className="measures">
      {measures.map((measure) => (
        <li key={measure.id}>
          <div className="measure-top">
            <a href={hrefFor(person.id, "results", measure.name)}>{measure.name}</a>
            <span>
              <strong>{measure.latest}</strong> <Flag flag={measure.flag} />
            </span>
          </div>
          <Spark measure={measure} />
          <p>{measure.said}</p>
          <p className="quiet small">
            {measure.about} Newest {dayInWords(measure.date)}.
          </p>
        </li>
      ))}
    </ul>
  );
}
