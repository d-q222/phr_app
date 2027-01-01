import type { KeyboardEvent, PointerEvent } from "react";
import { FlagShape } from "../flags";
import { dayNumber, keyed } from "../format";
import { DAY, DateAxis, timeScale, useWidth } from "./Charts";
import { worstFlag, worstLast, type Kind, type Story, type Stretch } from "./timeline";
import "./charts.css";

const LANE = 40;
const BAR = 30;
const EDGE = 14;
const DRAWN = 8;
const LANES: [Kind, string][] = [["note", "Notes"], ["visit", "Visits"], ["result", "Lab results"]];

const middle = ({ start, end }: Stretch) => (start + end) / 2;

export function TimelineChart({ story, chosen, onChoose }: { story: Story; chosen: Stretch; onChoose: (stretch: Stretch) => void }) {
  const { ref, width } = useWidth();
  const { domain, events, spans, stretches, said } = story;
  const lanes = LANES.filter(([kind]) => events.some((event) => event.kind === kind));
  const drawn = spans.toSorted((a, b) => b.end - a.end || b.start - a.start).slice(0, DRAWN).toSorted((a, b) => a.start - b.start);
  const bars = lanes.length * LANE + (drawn.length ? 44 : 0);
  const bottom = bars + drawn.length * BAR + 8;
  const x = timeScale(domain, EDGE, width - EDGE);
  const choose = (time: number) => {
    const nearest = stretches.reduce((best, item) => (Math.abs(middle(item) - time) < Math.abs(middle(best) - time) ? item : best));
    onChoose(nearest);
  };

  function pick(event: PointerEvent<SVGSVGElement>) {
    const at = event.clientX - event.currentTarget.getBoundingClientRect().left;
    choose(domain[0] + ((at - EDGE) / (width - 2 * EDGE)) * (domain[1] - domain[0]));
  }

  function step(event: KeyboardEvent<HTMLInputElement>) {
    const isBack = event.key === "ArrowLeft" || event.key === "ArrowDown";
    if (!isBack && event.key !== "ArrowRight" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const next = stretches[stretches.indexOf(chosen) + (isBack ? -1 : 1)];
    if (next) onChoose(next);
  }

  return (
    <div className="chart timeline-chart" ref={ref}>
      <svg width={width} height={bottom + 26} role="img" aria-label={`Timeline. ${said}`} onPointerDown={pick}>
        <rect className="band" x={x(chosen.start)} width={Math.max(6, x(chosen.end) - x(chosen.start))} y={0} height={bottom} rx={6} />
        {lanes.map(([kind, label], row) => {
          const y = row * LANE + 30;
          return (
            <g key={kind}>
              <text x={0} y={y - 14}>
                {label}
              </text>
              <line className="grid" x1={0} x2={width} y1={y} y2={y} />
              {worstLast(events.filter((event) => event.kind === kind)).map(([day, found]) => {
                const at = x(dayNumber(day) + DAY / 2);
                if (kind === "result") return <FlagShape key={day} flag={worstFlag(found)} x={at} y={y} />;
                if (kind === "visit") return <rect key={day} className="dot" x={at - 2.5} y={y - 8} width={5} height={16} rx={2} />;
                return <circle key={day} className="dot" cx={at} cy={y} r={3.5 + Math.max(...found.map((note) => note.severity ?? 1)) * 0.6} />;
              })}
            </g>
          );
        })}
        {drawn.length > 0 && (
          <text x={0} y={bars - 28}>
            Medicines
          </text>
        )}
        {keyed(drawn, (span) => `${span.name} ${span.start}`).map(([key, span], row) => {
          const from = x(span.start);
          const size = Math.max(4, x(Math.min(span.end + DAY, domain[1])) - from);
          const isLate = from > width / 2;
          return (
            <g key={key}>
              <rect className={span.openEnded ? "span span-open" : "span"} x={from} y={bars + row * BAR + 6} width={size} height={12} rx={4} />
              <text className="quiet-text" x={isLate ? from - 8 : from + 2} y={bars + row * BAR + (isLate ? 17 : 2)} textAnchor={isLate ? "end" : "start"}>
                {span.name}
              </text>
            </g>
          );
        })}
        <DateAxis domain={domain} left={EDGE} right={width - EDGE} y={bottom} />
      </svg>
      {stretches.length > 1 && (
        <input
          type="range"
          className="date-slider"
          aria-label="Time"
          aria-valuetext={chosen.label}
          min={domain[0]}
          max={domain[1]}
          step={DAY}
          value={middle(chosen)}
          onKeyDown={step}
          onChange={(event) => choose(Number(event.target.value))}
        />
      )}
      <p className="quiet small">
        {events.some((event) => event.severity !== null) && "A bigger dot is a note with a higher severity. "}
        {drawn.some((span) => span.openEnded) && "A dashed medicine has no end date recorded. "}
        {spans.length > drawn.length && `Only the ${DRAWN} newest medicines are drawn. Each one is listed under its own time.`}
      </p>
    </div>
  );
}
