import { useState, type SyntheticEvent } from "react";
import Markdown from "react-markdown";
import { Notice } from "./ui";

function keepBrackets(this: { data: () => object }) {
  const data = this.data() as { micromarkExtensions?: object[] };
  (data.micromarkExtensions ??= []).push({ disable: { null: ["definition", "labelEnd"] } });
}

export function Report({ children }: { children: string }) {
  return (
    <div className="report">
      <Markdown remarkPlugins={[keepBrackets]} components={{ a: ({ children }) => <>{children}</>, img: ({ alt }) => <>{alt}</> }}>{children}</Markdown>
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

export function DateRange({ range }: { range: ReturnType<typeof useDateRange> }) {
  const input = (label: string, day: Day, set: (day: Day) => void) => {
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
  };
  return (
    <>
      <div className="toolbar">
        {input("Start date", range.from, range.setFrom)}
        {input("End date", range.to, range.setTo)}
      </div>
      {range.isBackwards && <Notice tone="problem">The end date is before the start date.</Notice>}
    </>
  );
}
