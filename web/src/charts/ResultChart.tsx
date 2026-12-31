import type { KeyboardEvent, PointerEvent } from "react";
import { FlagShape } from "../flags";
import { dayInWords, dayNumber, keyed } from "../format";
import { DAY, DateAxis, leftFor, pointKey, ticksFor, timeScale, useWidth, ValueAxis, valueScale } from "./Charts";
import type { Reading } from "./data";
import "./charts.css";

const HEIGHT = 280;
const TOP = 16;
const BOTTOM = HEIGHT - 32;
const THUMB = 28;
export const FEWEST_TO_SLIDE = 4;

type Props = { name: string; unit: string; readings: Reading[]; chosen: number; time: number; onMove: (time: number) => void };

export function ResultChart({ name, unit, readings, chosen, time, onMove }: Props) {
  const { ref, width } = useWidth();
  const first = readings[0];
  const last = readings.at(-1);
  const now = readings[chosen];
  if (!first || !last || !now) return null;
  const days = readings.map((reading) => dayNumber(reading.date));
  const domain: [number, number] = [dayNumber(first.date), dayNumber(last.date)];
  const bounds = readings.flatMap(({ low, high }) => (low === null || high === null ? [] : [low, high]));
  const lowers = readings.flatMap(({ lower }) => (lower === null ? [] : [lower]));
  const ticks = ticksFor([...readings.map((reading) => reading.value), ...lowers, ...bounds]);
  const left = leftFor(ticks) + 8;
  const right = width - 16;
  const x = timeScale(domain, left, right);
  const y = valueScale(ticks, TOP, BOTTOM);
  const canSlide = new Set(days).size >= FEWEST_TO_SLIDE;
  const line = (valueOf: (reading: Reading) => number) => readings.map((reading) => `${x(dayNumber(reading.date))},${y(valueOf(reading))}`).join(" ");

  function pick(event: PointerEvent<SVGSVGElement>) {
    const at = event.clientX - event.currentTarget.getBoundingClientRect().left;
    const nearest = days.reduce((best, day) => (Math.abs(x(day) - at) < Math.abs(x(best) - at) ? day : best));
    onMove(nearest);
  }

  function step(event: KeyboardEvent<HTMLInputElement>) {
    const isBack = event.key === "ArrowLeft" || event.key === "ArrowDown";
    if (!isBack && event.key !== "ArrowRight" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const next = isBack ? days.findLast((day) => day < time) : days.find((day) => day > time);
    if (next !== undefined) onMove(next);
  }

  return (
    <div className="result-chart chart" ref={ref}>
      <svg
        width={width}
        height={HEIGHT}
        role="img"
        aria-label={`Line chart of ${name}${unit && `, ${unit}`}: ${readings.map((reading) => `${dayInWords(reading.date)} ${reading.text}${reading.flag && ` ${reading.flag}`}`).join("; ")}`}
        onPointerDown={pick}
      >
        {readings.map((reading, index) => {
          if (reading.low === null || reading.high === null) return null;
          const at = x(dayNumber(reading.date));
          const before = readings[index - 1];
          const after = readings[index + 1];
          const from = before ? (x(dayNumber(before.date)) + at) / 2 : left - 8;
          const to = after ? (x(dayNumber(after.date)) + at) / 2 : right + 8;
          return <rect key={`${reading.id}`} className="band" x={from} width={Math.max(1, to - from)} y={y(Math.max(reading.low, reading.high))} height={Math.abs(y(reading.low) - y(reading.high))} />;
        })}
        <ValueAxis ticks={ticks} left={left - 8} right={right + 8} y={y} />
        <DateAxis domain={domain} left={left} right={right} y={BOTTOM} />
        <line className="cursor" x1={x(time)} x2={x(time)} y1={TOP - 8} y2={BOTTOM} />
        <polyline className="line" points={line((reading) => reading.value)} />
        {lowers.length === readings.length && <polyline className="line" points={line((reading) => reading.lower ?? 0)} />}
        <circle className="halo" cx={x(dayNumber(now.date))} cy={y(now.value)} r={15} />
        {now.lower !== null && <circle className="halo" cx={x(dayNumber(now.date))} cy={y(now.lower)} r={15} />}
        {keyed(readings, pointKey).map(([key, reading]) => (
          <g key={key} className="point">
            <FlagShape flag={reading.flag} x={x(dayNumber(reading.date))} y={y(reading.value)} />
            {reading.lower !== null && <FlagShape flag={reading.flag} x={x(dayNumber(reading.date))} y={y(reading.lower)} />}
          </g>
        ))}
      </svg>
      {canSlide ? (
        <input
          type="range"
          className="date-slider"
          aria-label="Date"
          aria-valuetext={`${dayInWords(new Date(time).toISOString())}: ${now.text} ${unit}`}
          min={domain[0]}
          max={domain[1]}
          step={DAY}
          value={time}
          onKeyDown={step}
          onChange={(event) => onMove(Number(event.target.value))}
          style={{ marginLeft: left - THUMB / 2, width: right - left + THUMB }}
        />
      ) : (
        readings.length > 1 && (
          <fieldset className="date-buttons" aria-label="Results">
            {keyed(readings, pointKey).map(([key, reading], index) => (
              <button key={key} aria-pressed={index === chosen} onClick={() => onMove(dayNumber(reading.date))}>
                {dayInWords(reading.date)}
              </button>
            ))}
          </fieldset>
        )
      )}
    </div>
  );
}
