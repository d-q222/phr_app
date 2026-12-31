import { useState, type SyntheticEvent } from "react";
import Markdown, { type Components } from "react-markdown";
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

export function useDateRange() {
  const [from, setFrom] = useState(NO_DAY);
  const [to, setTo] = useState(NO_DAY);
  const isBackwards = Boolean(from.value && to.value && from.value > to.value);
  const isPartial = [from, to].some((day) => day.partial || (day.value !== "" && day.value < "1000"));
  return { from, to, setFrom, setTo, isBackwards, ready: !isBackwards && !isPartial, start: from.value || null, end: to.value || null };
}

function DayInput({ label, day, set }: { label: string; day: Day; set: (day: Day) => void }) {
  const read = (event: SyntheticEvent<HTMLInputElement>) => {
    const { value, validity } = event.currentTarget;
    set({ value, partial: validity.badInput });
  };
  return (
    <label>
      {label}
      <input type="date" value={day.value} onChange={read} onKeyUp={read} onBlur={read} />
    </label>
  );
}

export function DateRange({ range }: { range: ReturnType<typeof useDateRange> }) {
  return (
    <>
      <div className="toolbar">
        <DayInput label="Start date" day={range.from} set={range.setFrom} />
        <DayInput label="End date" day={range.to} set={range.setTo} />
      </div>
      {range.isBackwards && <Notice tone="problem">The end date is before the start date.</Notice>}
    </>
  );
}
