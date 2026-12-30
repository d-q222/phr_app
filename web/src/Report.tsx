import { useState, type SyntheticEvent } from "react";
import Markdown from "react-markdown";
import { Notice } from "./ui";

/** "[Latex]: rash" in a note and "Metoprolol [ER](succinate)" are what someone wrote, not links. */
function keepBrackets(this: { data: () => object }) {
  const data = this.data() as { micromarkExtensions?: object[] };
  (data.micromarkExtensions ??= []).push({ disable: { null: ["definition", "labelEnd"] } });
}

/** Written text from the server or the AI. Links, images and raw HTML stay as they were written. */
export function Report({ children }: { children: string }) {
  return (
    <div className="report">
      <Markdown remarkPlugins={[keepBrackets]} components={{ a: ({ children }) => <>{children}</>, img: ({ alt }) => <>{alt}</> }}>{children}</Markdown>
    </div>
  );
}

type Day = { value: string; partial: boolean };
const NO_DAY: Day = { value: "", partial: false };

/** Two optional days. `ready` is false while one is half typed or they are the wrong way round. */
export function useDateRange() {
  const [from, setFrom] = useState(NO_DAY);
  const [to, setTo] = useState(NO_DAY);
  const isBackwards = Boolean(from.value && to.value && from.value > to.value);
  // A year still being typed reads as 0002 or 0202.
  const isPartial = [from, to].some((day) => day.partial || (day.value !== "" && day.value < "1000"));
  return { from, to, setFrom, setTo, isBackwards, ready: !isBackwards && !isPartial, start: from.value || null, end: to.value || null };
}

export function DateRange({ range }: { range: ReturnType<typeof useDateRange> }) {
  const input = (label: string, day: Day, set: (day: Day) => void) => {
    // A half typed date leaves the value empty without a change event, so keys and blur are read too.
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
