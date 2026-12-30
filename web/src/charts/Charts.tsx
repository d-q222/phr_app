// Hand-drawn SVG. It is sized in real pixels from its container, never scaled with a viewBox, so
// text stays readable on a phone.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { HealthRecord } from "../api/client";
import { formatDate } from "../format";
import { Table, type Column } from "../ui";
import {
  bySeries,
  missingNumbers,
  periodLabel,
  timeDomain,
  trendPoints,
  undatedCount,
  type Mark,
  type MonthCount,
  type Period,
  type Point,
  type Range,
  type Severity,
  type Span,
} from "./data";
import "./charts.css";

export const FLAG_CAPTION =
  "Color and shape show the flag the source recorded, not an assessment by this app. Records with no flag are drawn hollow.";

// The same colors and shapes as condition_charts.py. High, Low and Abnormal share one hue on
// purpose: shape carries the direction.
const FLAGS: Record<string, [color: string, shape: string]> = {
  Normal: ["#12805f", "circle"],
  High: ["#c47a00", "up"],
  Low: ["#c47a00", "down"],
  Abnormal: ["#c47a00", "square"],
  Critical: ["#c0261a", "diamond"],
  Unknown: ["#5f6f68", "cross"],
};
const NOT_FLAGGED = "Not flagged";

function FlagShape({ flag, x, y }: { flag: string; x: number; y: number }) {
  if (!flag) return <circle cx={x} cy={y} r={4} className="hollow" />;
  const [color, shape] = FLAGS[flag] ?? FLAGS.Unknown!;
  const paths: Record<string, string> = {
    up: `M${x} ${y - 7}L${x + 7} ${y + 5}H${x - 7}Z`,
    down: `M${x} ${y + 7}L${x + 7} ${y - 5}H${x - 7}Z`,
    square: `M${x - 5} ${y - 5}h10v10h-10Z`,
    diamond: `M${x} ${y - 7}L${x + 7} ${y}L${x} ${y + 7}L${x - 7} ${y}Z`,
    cross: `M${x - 2} ${y - 6}h4v4h4v4h-4v4h-4v-4h-4v-4h4Z`,
  };
  const d = paths[shape];
  return d ? <path d={d} fill={color} className="mark" data-shape={shape} /> : <circle cx={x} cy={y} r={6} fill={color} className="mark" data-shape={shape} />;
}

function Legend({ flags }: { flags: string[] }) {
  const present = Object.keys(FLAGS).filter((flag) => flags.includes(flag));
  const others = [...new Set(flags.filter((flag) => flag && !(flag in FLAGS)))];
  if (!present.length && !others.length) return null;
  return (
    <ul className="chart-legend" aria-label="Source flags">
      {[...present, ...others, ...(flags.includes("") ? [""] : [])].map((flag) => (
        <li key={flag}>
          <svg width={18} height={18} aria-hidden="true">
            <FlagShape flag={flag} x={9} y={9} />
          </svg>
          {flag || NOT_FLAGGED}
        </li>
      ))}
    </ul>
  );
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  // Measured before the first paint, so a chart is never drawn wider than its place.
  useLayoutEffect(() => {
    if (ref.current?.clientWidth) setWidth(ref.current.clientWidth);
    if (!ref.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry && entry.contentRect.width > 0) setWidth(entry.contentRect.width);
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

type FigureProps = {
  caption: string;
  label: string;
  height: number;
  columns: Column[];
  rows: HealthRecord[];
  children: (width: number) => ReactNode;
  legend?: ReactNode;
};

/** A chart, what it shows in words, and the same numbers as a table. */
function Figure({ caption, label, height, columns, rows, children, legend }: FigureProps) {
  const { ref, width } = useWidth();
  return (
    <figure className="chart">
      <figcaption>{caption}</figcaption>
      <div ref={ref}>
        <svg width={width} height={height} role="img" aria-label={label}>
          {children(width)}
        </svg>
      </div>
      {legend}
      <details>
        <summary>Show as a table</summary>
        <Table columns={columns} rows={rows} />
      </details>
    </figure>
  );
}

const DAY = 86_400_000;

function timeScale(domain: [number, number], left: number, right: number) {
  const [from, to] = domain[0] === domain[1] ? [domain[0] - DAY, domain[1] + DAY] : domain;
  return (time: number) => left + ((time - from) / (to - from)) * (right - left);
}

const dayLabel = (time: number) => formatDate(new Date(time).toISOString().slice(0, 10));

function DateAxis({ domain, left, right, y, label = dayLabel }: { domain: [number, number]; left: number; right: number; y: number; label?: (time: number) => string }) {
  const [from, to] = domain;
  const count = from === to ? 1 : Math.max(2, Math.min(6, Math.floor((right - left) / 120) + 1));
  const x = timeScale(domain, left, right);
  const ticks = Array.from({ length: count }, (_, index) => (count === 1 ? from : from + ((to - from) * index) / (count - 1)));
  return (
    <g className="axis">
      <line x1={left} x2={right} y1={y} y2={y} />
      {ticks.map((time, index) => {
        if (index > 0 && label(time) === label(ticks[index - 1]!)) return null;
        const anchor = count === 1 ? "middle" : index === 0 ? "start" : index === count - 1 ? "end" : "middle";
        return (
          <text key={index} x={x(time)} y={y + 18} textAnchor={anchor}>
            {label(time)}
          </text>
        );
      })}
    </g>
  );
}

/** Round tick values around the data. Zero is not forced onto a measurement's axis. */
function ticksFor(values: number[]): number[] {
  let low = values.reduce((a, b) => Math.min(a, b));
  let high = values.reduce((a, b) => Math.max(a, b));
  if (low === high) {
    const pad = Math.abs(low) * 0.1 || 1;
    low -= pad;
    high += pad;
  }
  const rough = (high - low) / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((unit) => unit * power).find((size) => size >= rough)!;
  const first = Math.floor(low / step);
  const last = Math.ceil(high / step);
  return Array.from({ length: last - first + 1 }, (_, index) => Number(((first + index) * step).toPrecision(12)));
}

function valueScale(ticks: number[], top: number, bottom: number) {
  const low = ticks[0]!;
  const high = ticks.at(-1)!;
  return (value: number) => bottom - ((value - low) / (high - low)) * (bottom - top);
}

const leftFor = (ticks: number[]) => Math.max(...ticks.map((tick) => String(tick).length)) * 8 + 14;

function ValueAxis({ ticks, left, right, y }: { ticks: number[]; left: number; right: number; y: (value: number) => number }) {
  return (
    <g className="axis">
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={left} x2={right} y1={y(tick)} y2={y(tick)} className="grid" />
          <text x={left - 8} y={y(tick) + 5} textAnchor="end">
            {tick}
          </text>
        </g>
      ))}
    </g>
  );
}

const unitWords = (unit: string) => unit || "no unit recorded";
const rangeText = ({ low, high }: Point) => (low === null && high === null ? null : low === null ? `up to ${high}` : high === null ? `from ${low}` : `${low} to ${high}`);

/** One record name in one unit, oldest first. */
export function TrendChart({ points, domain }: { points: Point[]; domain?: [number, number] }) {
  const { record, unit } = points[0]!;
  const times = domain ?? timeDomain(points.map((point) => point.time))!;
  const ranged = points.filter((point) => point.low !== null && point.high !== null);
  const ticks = ticksFor([...points.map((point) => point.value), ...ranged.flatMap((point) => [point.low!, point.high!])]);
  const tables = [...new Set(points.map((point) => point.table))];
  const height = 260;
  return (
    <Figure
      caption={`${record}: value in ${unit || "no recorded unit"}, by date`}
      label={`Line chart of ${record}, ${unitWords(unit)}: ${points.length} ${points.length === 1 ? "reading" : "readings"} from ${formatDate(points[0]!.date)} to ${formatDate(points.at(-1)!.date)}`}
      height={height}
      columns={[
        { name: "date", label: "Date", kind: "timestamp" },
        { name: "value", label: "Value", kind: "number" },
        { name: "unit", label: "Unit" },
        { name: "flag", label: "Source flag" },
        ...(ranged.length ? [{ name: "range", label: "Reference range" }] : []),
        ...(tables.length > 1 ? [{ name: "source", label: "Record type" }] : []),
      ]}
      rows={points.map((point) => ({
        id: `${point.table}-${point.id}-${point.date}-${point.value}`,
        date: point.date,
        value: point.value,
        unit: point.unit,
        flag: point.flag || NOT_FLAGGED,
        range: rangeText(point),
        source: point.table === "lab_results" ? "Lab results" : "Wearable records",
      }))}
      legend={
        <>
          {points.some((point) => point.flag) && <Legend flags={points.map((point) => point.flag)} />}
          {ranged.length > 0 && <p className="quiet">The shaded band is the reference range recorded with each result.</p>}
        </>
      }
    >
      {(width) => {
        const left = leftFor(ticks);
        const right = width - 10;
        const x = timeScale(times, left + 8, right - 8);
        const y = valueScale(ticks, 10, height - 30);
        return (
          <>
            {points.map((point, index) => {
              if (point.low === null || point.high === null) return null;
              const at = x(point.time);
              const from = index > 0 ? (x(points[index - 1]!.time) + at) / 2 : at - 8;
              const to = index < points.length - 1 ? (x(points[index + 1]!.time) + at) / 2 : at + 8;
              return <rect key={index} className="band" x={from} width={Math.max(2, to - from)} y={y(Math.max(point.low, point.high))} height={Math.abs(y(point.low) - y(point.high))} />;
            })}
            <ValueAxis ticks={ticks} left={left} right={right} y={y} />
            <DateAxis domain={times} left={left + 8} right={right - 8} y={height - 30} />
            {/* A line joins only one table's readings: a clinic weight and a watch estimate are not one series. */}
            {tables.map((table) => (
              <polyline
                key={table}
                className="line"
                points={points
                  .filter((point) => point.table === table)
                  .map((point) => `${x(point.time)},${y(point.value)}`)
                  .join(" ")}
              />
            ))}
            {points.map((point, index) => (
              <g key={index} className="point">
                <title>{`${formatDate(point.date)}: ${point.value} ${point.unit}. Source flag: ${point.flag || NOT_FLAGGED}`}</title>
                <FlagShape flag={point.flag} x={x(point.time)} y={y(point.value)} />
              </g>
            ))}
          </>
        );
      }}
    </Figure>
  );
}

/** A select of the record names that have points, and that record's charts, one for each unit. */
export function RecordTrend({ points, label }: { points: Point[]; label: string }) {
  const [chosen, setChosen] = useState("");
  const names = [...new Set(points.map((point) => point.record))].sort();
  if (!names.length) return null;
  const selected = names.includes(chosen) ? chosen : names[0]!;
  return (
    <>
      <label className="chart-select">
        {label}
        <select value={selected} onChange={(event) => setChosen(event.target.value)}>
          {names.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </label>
      {bySeries(points.filter((point) => point.record === selected)).map((series) => (
        <TrendChart key={`${selected} ${series[0]!.unit}`} points={series} />
      ))}
      {points.some((point) => point.table === "lab_results") && <p className="quiet">{FLAG_CAPTION}</p>}
    </>
  );
}

export function MissingNumbers({ table, count }: { table: string; count: number }) {
  if (!count) return null;
  const one = count === 1;
  if (table !== "lab_results") return <p className="quiet">{`Not charted: ${count} ${one ? "record has" : "records have"} no number.`}</p>;
  return (
    <p className="quiet">
      {`Not charted: ${count} lab ${one ? "record has" : "records have"} no Numeric value. Add one where the source reported a number. Results such as 'Positive' or '<0.01' have no number to chart, and entering an estimate would record a precision the source did not give.`}
    </p>
  );
}

export function Undated({ count, from = "the charts" }: { count: number; from?: string }) {
  if (!count) return null;
  return <p className="quiet">{`${count} ${count === 1 ? "record has" : "records have"} no date that can be read and ${count === 1 ? "is" : "are"} not on ${from}.`}</p>;
}

export function TrendPicker({ table, rows }: { table: string; rows: HealthRecord[] }) {
  const points = trendPoints({ [table]: rows });
  if (!points.length) return null;
  return (
    <div className="trend-picker">
      <RecordTrend points={points} label="Chart" />
      <MissingNumbers table={table} count={missingNumbers(table, rows)} />
      <Undated count={undatedCount({ [table]: rows })} />
    </div>
  );
}

export function MedicationTimeline({ spans, domain }: { spans: Span[]; domain?: [number, number] }) {
  if (!spans.length) return null;
  const times = timeDomain([...(domain ?? []), ...spans.flatMap((span) => [span.start, span.end])])!;
  const height = spans.length * 40 + 30;
  return (
    <Figure
      caption="Medications recorded, by date"
      label={`Timeline of ${spans.length} medication ${spans.length === 1 ? "record" : "records"}: ${spans.map((span) => span.name).join(", ")}`}
      height={height}
      columns={[
        { name: "name", label: "Medication" },
        { name: "start", label: "Started" },
        { name: "end", label: "Recorded through" },
        { name: "status", label: "Status" },
      ]}
      rows={spans.map((span, index) => ({ id: index, name: span.name, start: span.startLabel, end: span.endLabel, status: span.status }))}
      legend={spans.some((span) => span.openEnded) && <p className="quiet">A dashed bar has no recorded end date.</p>}
    >
      {(width) => {
        const x = timeScale(times, 8, width - 8);
        return (
          <>
            {spans.map((span, index) => (
              <g key={index}>
                <title>{`${span.name}. Started ${span.startLabel}. Recorded through: ${span.endLabel}. Status: ${span.status}`}</title>
                <text x={8} y={index * 40 + 15}>
                  {span.name}
                </text>
                <rect className={span.openEnded ? "span span-open" : "span"} x={x(span.start)} y={index * 40 + 21} width={Math.max(4, x(span.end) - x(span.start))} height={12} rx={4} />
              </g>
            ))}
            <DateAxis domain={times} left={8} right={width - 8} y={height - 26} />
          </>
        );
      }}
    </Figure>
  );
}

export function FlagStrip({ marks }: { marks: Mark[] }) {
  if (!marks.length) return null;
  const names = [...new Set(marks.map((mark) => mark.record))].sort();
  const times = timeDomain(marks.map((mark) => mark.time))!;
  const height = names.length * 40 + 30;
  return (
    <Figure
      caption="Each record by date, with the source's flag"
      label={`Source flags by date: ${marks.length} ${marks.length === 1 ? "record" : "records"} across ${names.join(", ")}`}
      height={height}
      columns={[
        { name: "date", label: "Date", kind: "timestamp" },
        { name: "record", label: "Record" },
        { name: "flag", label: "Source flag" },
      ]}
      rows={marks.map((mark, index) => ({ id: index, date: mark.date, record: mark.record, flag: mark.flag || NOT_FLAGGED }))}
      legend={marks.some((mark) => mark.flag) && <Legend flags={marks.map((mark) => mark.flag)} />}
    >
      {(width) => {
        const x = timeScale(times, 10, width - 10);
        return (
          <>
            {names.map((name, row) => (
              <g key={name}>
                <text x={2} y={row * 40 + 15}>
                  {name}
                </text>
                <line className="grid" x1={2} x2={width - 2} y1={row * 40 + 28} y2={row * 40 + 28} />
              </g>
            ))}
            {marks.map((mark, index) => (
              <g key={index} className="point">
                <title>{`${formatDate(mark.date)}: ${mark.record}. Source flag: ${mark.flag || NOT_FLAGGED}`}</title>
                <FlagShape flag={mark.flag} x={x(mark.time)} y={names.indexOf(mark.record) * 40 + 28} />
              </g>
            ))}
            <DateAxis domain={times} left={10} right={width - 10} y={height - 26} />
          </>
        );
      }}
    </Figure>
  );
}

const TYPES = ["Lab results", "Wearable records", "Medications", "Health entries"];
const monthIndex = (month: string) => Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1;
const monthName = (index: number) => periodLabel(Date.UTC(Math.floor(index / 12), index % 12, 1), "month");

export function MonthlyCounts({ counts }: { counts: MonthCount[] }) {
  if (!counts.length) return null;
  const first = monthIndex(counts[0]!.month);
  const months = monthIndex(counts.at(-1)!.month) - first + 1;
  const totals = new Map<string, number>();
  for (const item of counts) totals.set(item.month, (totals.get(item.month) ?? 0) + item.count);
  const ticks = ticksFor([0, ...totals.values()]).filter(Number.isInteger);
  const types = TYPES.filter((type) => counts.some((item) => item.type === type));
  const height = 220;
  return (
    <Figure
      caption="Records in each month"
      label={`Bar chart of records per month from ${monthName(first)} to ${monthName(first + months - 1)}`}
      height={height}
      columns={[
        { name: "month", label: "Month" },
        { name: "type", label: "Record type" },
        { name: "count", label: "Records", kind: "number" },
      ]}
      rows={counts.map((item, index) => ({ id: index, month: monthName(monthIndex(item.month)), type: item.type, count: item.count }))}
      legend={
        <ul className="chart-legend" aria-label="Record types">
          {types.map((type) => (
            <li key={type}>
              <span className={`swatch type-${TYPES.indexOf(type)}`} />
              {type}
            </li>
          ))}
        </ul>
      }
    >
      {(width) => {
        const left = leftFor(ticks);
        const right = width - 6;
        const slot = (right - left) / months;
        const bar = Math.max(1, Math.min(36, slot * 0.7));
        const y = valueScale(ticks, 10, height - 30);
        const step = Math.ceil(months / Math.max(1, Math.min(6, Math.floor((right - left) / 90))));
        const below = new Map<string, number>();
        return (
          <>
            <ValueAxis ticks={ticks} left={left} right={right} y={y} />
            {counts.map((item) => {
              const start = below.get(item.month) ?? 0;
              below.set(item.month, start + item.count);
              const x = left + (monthIndex(item.month) - first) * slot + (slot - bar) / 2;
              return (
                <rect key={`${item.month} ${item.type}`} className={`type-${TYPES.indexOf(item.type)}`} x={x} width={bar} y={y(start + item.count)} height={y(start) - y(start + item.count)}>
                  <title>{`${monthName(monthIndex(item.month))}: ${item.count} ${item.type.toLowerCase()}`}</title>
                </rect>
              );
            })}
            <g className="axis">
              {Array.from({ length: Math.ceil(months / step) }, (_, index) => (
                <text key={index} x={Math.max(left, Math.min(left + index * step * slot, width - 64))} y={height - 10}>
                  {monthName(first + index * step)}
                </text>
              ))}
            </g>
          </>
        );
      }}
    </Figure>
  );
}

export function RangeBands({ ranges, period, record, unit }: { ranges: Range[]; period: Period; record: string; unit: string }) {
  if (!ranges.length) return null;
  const times = timeDomain(ranges.map((range) => range.start))!;
  const ticks = ticksFor(ranges.flatMap((range) => [range.minimum, range.maximum]));
  const label = (time: number) => periodLabel(time, period);
  const height = 240;
  return (
    <Figure
      caption={`${record}: lowest, mean and highest value in ${unit || "no recorded unit"} for each ${period}`}
      label={`Range chart of ${record}, ${unitWords(unit)}, by ${period} from ${label(times[0])} to ${label(times[1])}`}
      height={height}
      columns={[
        { name: "period", label: "Period" },
        { name: "minimum", label: "Lowest", kind: "number" },
        { name: "average", label: "Mean", kind: "number" },
        { name: "maximum", label: "Highest", kind: "number" },
      ]}
      rows={ranges.map((range) => ({ id: range.start, period: label(range.start), minimum: range.minimum, average: range.average, maximum: range.maximum }))}
    >
      {(width) => {
        const left = leftFor(ticks);
        const right = width - 10;
        const x = timeScale(times, left + 8, right - 8);
        const y = valueScale(ticks, 10, height - 30);
        const at = (range: Range, value: number) => `${x(range.start)},${y(value)}`;
        return (
          <>
            <ValueAxis ticks={ticks} left={left} right={right} y={y} />
            <polygon className="band" points={[...ranges.map((range) => at(range, range.maximum)), ...[...ranges].reverse().map((range) => at(range, range.minimum))].join(" ")} />
            <polyline className="line" points={ranges.map((range) => at(range, range.average)).join(" ")} />
            {ranges.map((range) => (
              <g key={range.start} className="point">
                <title>{`${label(range.start)}: lowest ${range.minimum}, mean ${range.average}, highest ${range.maximum}`}</title>
                <line className="spread" x1={x(range.start)} x2={x(range.start)} y1={y(range.minimum)} y2={y(range.maximum)} />
                <circle cx={x(range.start)} cy={y(range.average)} r={4} className="dot" />
              </g>
            ))}
            <DateAxis domain={times} left={left + 8} right={right - 8} y={height - 30} label={label} />
          </>
        );
      }}
    </Figure>
  );
}

export function SeverityChart({ entries }: { entries: Severity[] }) {
  if (!entries.length) return null;
  const times = timeDomain(entries.map((entry) => entry.time))!;
  const ticks = [1, 4, 7, 10];
  const height = 220;
  return (
    <Figure
      caption="Severity as entered, on a scale of 1 to 10, by date"
      label={`Severity chart on a scale of 1 to 10: ${entries.length} ${entries.length === 1 ? "entry" : "entries"} from ${formatDate(entries[0]!.date)} to ${formatDate(entries.at(-1)!.date)}`}
      height={height}
      columns={[
        { name: "date", label: "Date", kind: "timestamp" },
        { name: "title", label: "Entry" },
        { name: "severity", label: "Severity", kind: "number" },
        { name: "bodyPart", label: "Body area" },
        { name: "note", label: "Note" },
      ]}
      rows={entries.map((entry, index) => ({ id: index, date: entry.date, title: entry.title, severity: entry.severity, bodyPart: entry.bodyPart, note: entry.note }))}
    >
      {(width) => {
        const left = leftFor(ticks);
        const right = width - 10;
        const x = timeScale(times, left + 8, right - 8);
        const y = valueScale(ticks, 10, height - 30);
        return (
          <>
            <ValueAxis ticks={ticks} left={left} right={right} y={y} />
            <DateAxis domain={times} left={left + 8} right={right - 8} y={height - 30} />
            {entries.map((entry, index) => (
              <g key={index} className="point">
                <title>{`${formatDate(entry.date)}: ${entry.title}. Severity ${entry.severity} of 10`}</title>
                <circle cx={x(entry.time)} cy={y(entry.severity)} r={6} className="dot" />
              </g>
            ))}
          </>
        );
      }}
    </Figure>
  );
}

/** A small line with its own scale, for one measurement in one unit. */
export function Sparkline({ title, points, domain }: { title: string; points: Point[]; domain?: [number, number] }) {
  if (!points.length) return null;
  const { record, unit } = points[0]!;
  const times = domain ?? timeDomain(points.map((point) => point.time))!;
  const values = points.map((point) => point.value);
  const height = 80;
  return (
    <Figure
      caption={`${title}: ${record}, ${unitWords(unit)}`}
      label={`Small line chart for ${title}: ${record}, ${unitWords(unit)}, ${points.length} ${points.length === 1 ? "reading" : "readings"}`}
      height={height}
      columns={[
        { name: "date", label: "Date", kind: "timestamp" },
        { name: "value", label: "Value", kind: "number" },
      ]}
      rows={points.map((point, index) => ({ id: index, date: point.date, value: point.value }))}
    >
      {(width) => {
        const x = timeScale(times, 6, width - 6);
        const low = Math.min(...values);
        const high = Math.max(...values);
        const y = (value: number) => (low === high ? height / 2 : height - 6 - ((value - low) / (high - low)) * (height - 12));
        return (
          <>
            <polyline className="line" points={points.map((point) => `${x(point.time)},${y(point.value)}`).join(" ")} />
            {points.map((point, index) => (
              <circle key={index} cx={x(point.time)} cy={y(point.value)} r={3} className="dot">
                <title>{`${formatDate(point.date)}: ${point.value} ${point.unit}`}</title>
              </circle>
            ))}
          </>
        );
      }}
    </Figure>
  );
}
