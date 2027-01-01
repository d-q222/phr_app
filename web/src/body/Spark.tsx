import { useState, type PointerEvent } from "react";
import type { Schemas } from "../api/client";
import { dayInWords, timeOf } from "../format";

type Measure = Schemas["Measure"];
const [WIDTH, HEIGHT, EDGE] = [320, 72, 9];

export function Spark({ measure }: { measure: Measure }) {
  const [near, setNear] = useState<number | null>(null);
  const { points, low, high, name } = measure;
  const dated = points.flatMap((point) => {
    const time = timeOf(point.date);
    return time === null ? [] : [{ ...point, time }];
  });
  const [first, last] = [dated[0], dated.at(-1)];
  if (!first || !last || dated.length < 2 || first.time === last.time) return <p className="quiet small">Newest {dayInWords(measure.date)}</p>;
  const values = dated.map((point) => point.value);
  const room = [Math.min(...values), Math.max(...values)] as [number, number];
  const reach = (room[1] - room[0] || Math.abs(room[1]) || 1) * 1.2;
  if (high !== null && high <= room[1] + reach) room[1] = Math.max(room[1], high);
  if (low !== null && low >= room[0] - reach) room[0] = Math.min(room[0], low);
  const extent = room[1] - room[0] || 1;
  const x = (time: number) => EDGE + ((time - first.time) / (last.time - first.time)) * (WIDTH - 2 * EDGE);
  const y = (value: number) => HEIGHT - EDGE - (Math.min(Math.max((value - room[0]) / extent, -0.1), 1.1)) * (HEIGHT - 2 * EDGE);
  const chosen = near === null ? last : (dated[near] ?? last);
  const follow = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const place = ((event.clientX - box.left) / box.width) * WIDTH;
    const gaps = dated.map((point) => Math.abs(x(point.time) - place));
    setNear(gaps.indexOf(Math.min(...gaps)));
  };
  return (
    <figure className="spark">
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${name}, ${dated.length} results from ${dayInWords(first.date)} to ${dayInWords(last.date)}`} onPointerMove={follow} onPointerDown={follow} onPointerLeave={() => setNear(null)}>
        {(low !== null || high !== null) && <rect className="spark-range" x={0} width={WIDTH} y={high === null ? 0 : y(high)} height={Math.max(0, (low === null ? HEIGHT : y(low)) - (high === null ? 0 : y(high)))} rx={4} />}
        <path d={`M${dated.map((point) => `${x(point.time).toFixed(1)} ${y(point.value).toFixed(1)}`).join("L")}`} />
        {dated.length <= 20 && dated.map((point) => <circle key={`${point.date} ${point.value}`} className="spark-dot" cx={x(point.time)} cy={y(point.value)} r={3} />)}
        <circle className="spark-now" cx={x(chosen.time)} cy={y(chosen.value)} r={6} />
      </svg>
      <figcaption>
        <strong>{chosen.text}</strong> {dayInWords(chosen.date)}
      </figcaption>
    </figure>
  );
}
