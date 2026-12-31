import type { Value } from "./api/client";
import { isFlagged } from "./format";

const SHAPES: Record<string, string> = { normal: "circle", high: "up", low: "down", abnormal: "square", critical: "diamond" };
export const KNOWN_FLAGS = ["Normal", "High", "Low", "Abnormal", "Critical", "Unknown"];

export const isCritical = (flag: Value | undefined) => String(flag ?? "").trim().toLowerCase() === "critical";

function toneOf(flag: string, shape: string) {
  if (isCritical(flag)) return "critical";
  if (shape === "cross") return "unknown";
  return isFlagged(flag) ? "raised" : "plain";
}

export function FlagShape({ flag, x, y }: { flag: string; x: number; y: number }) {
  if (!flag) return <circle cx={x} cy={y} r={4.5} className="hollow" />;
  const shape = SHAPES[flag.trim().toLowerCase()] ?? "cross";
  const className = `mark shape-${toneOf(flag, shape)}`;
  const paths: Record<string, string> = {
    up: `M${x} ${y - 7}L${x + 7} ${y + 5}H${x - 7}Z`,
    down: `M${x} ${y + 7}L${x + 7} ${y - 5}H${x - 7}Z`,
    square: `M${x - 5} ${y - 5}h10v10h-10Z`,
    diamond: `M${x} ${y - 7}L${x + 7} ${y}L${x} ${y + 7}L${x - 7} ${y}Z`,
    cross: `M${x - 2} ${y - 6}h4v4h4v4h-4v4h-4v-4h-4v-4h4Z`,
  };
  const d = paths[shape];
  return d ? <path d={d} className={className} data-shape={shape} /> : <circle cx={x} cy={y} r={5} className={className} data-shape={shape} />;
}

export function Flag({ flag }: { flag: Value | undefined }) {
  const text = String(flag ?? "").trim();
  if (!text) return null;
  return (
    <span className={isCritical(text) ? "flag flag-raised flag-critical" : isFlagged(text) ? "flag flag-raised" : "flag"}>
      <svg width={15} height={15} viewBox="0 0 15 15" aria-hidden="true">
        <FlagShape flag={text} x={7.5} y={7.5} />
      </svg>
      {text}
    </span>
  );
}
