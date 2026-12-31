import { useState, type SyntheticEvent } from "react";
import Markdown, { type Components } from "react-markdown";
import { daysBefore, today } from "./format";
import { Notice } from "./ui";

function keepBrackets(this: { data: () => object }) {
  const data = this.data() as { micromarkExtensions?: object[] };
  (data.micromarkExtensions ??= []).push({ disable: { null: ["definition", "labelEnd"] } });
}

const COMPONENTS: Components = { a: ({ children }) => <>{children}</>, img: ({ alt }) => <>{alt}</> };

export function Report({ children }: { children: string }) {
  return (
    <div className="report">
      <Markdown remarkPlugins={[keepBrackets]} components={COMPONENTS}>{children}</Markdown>
    </div>
  );
}

type Day = { value: string; partial: boolean };
const NO_DAY: Day = { value: "", partial: false };
const CHOOSE = "Choose dates";
const PERIODS: Record<string, number> = { "Last 30 days": 30, "Last 3 months": 91, "Last 12 months": 365 };
const AHEAD = "From today on";
const ALWAYS = "Any time";

export function useDateRange() {
  const [period, setPeriod] = useState(ALWAYS);
  const [from, setFrom] = useState(NO_DAY);
  const [to, setTo] = useState(NO_DAY);
  const days = PERIODS[period];
  const isBackwards = Boolean(from.value && to.value && from.value > to.value);
  const isPartial = [from, to].some((day) => day.partial || (day.value !== "" && day.value < "1000"));
  const ready = period !== CHOOSE || (!isBackwards && !isPartial);
  const limits = days ? [daysBefore(days), today()] : period === AHEAD ? [today(), ""] : period === CHOOSE && ready ? [from.value, to.value] : ["", ""];
  const [start, end] = limits.map((day) => day || null) as [string | null, string | null];
  const clear = () => (setPeriod(ALWAYS), setFrom(NO_DAY), setTo(NO_DAY));
  return { period, setPeriod, from, to, setFrom, setTo, isBackwards, ready, start, end, clear };
}

type Range = ReturnType<typeof useDateRange>;

function DayInput({ label, day, set }: { label: string; day: Day; set: (day: Day) => void }) {
  const read = (event: SyntheticEvent<HTMLInputElement>) => {
    const { value, validity } = event.currentTarget;
    set({ value, partial: validity.badInput });
  };
  return (
    <label className="day-input">
      {label}
      <input type="date" value={day.value} onChange={read} onKeyUp={read} onBlur={read} />
    </label>
  );
}

export function Period({ range, hasAhead }: { range: Range; hasAhead?: boolean }) {
  return (
    <>
      <select aria-label="Dates" className={range.period === ALWAYS ? undefined : "is-set"} value={range.period} onChange={(event) => range.setPeriod(event.target.value)}>
        {[ALWAYS, ...(hasAhead ? [AHEAD] : []), ...Object.keys(PERIODS), CHOOSE].map((name) => (
          <option key={name}>{name}</option>
        ))}
      </select>
      {range.period === CHOOSE && (
        <>
          <DayInput label="From" day={range.from} set={range.setFrom} />
          <DayInput label="To" day={range.to} set={range.setTo} />
          {range.isBackwards && <Notice tone="problem">The last day is before the first.</Notice>}
        </>
      )}
    </>
  );
}
