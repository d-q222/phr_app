import type { ReactNode } from "react";
import type { Schemas } from "../api/client";
import { countOf } from "../format";

type Part = Schemas["BodyPart"];
type PartId = Part["id"];
const FLAGGED = { now: "flagged by the lab now", earlier: "flagged earlier" };

type Choice = { parts: Part[]; selected: PartId | null; lit: ReadonlySet<PartId> | null; onSelect: (id: PartId) => void };

const MARKS: Record<PartId, [number, number]> = {
  brain: [175, 28],
  thyroid: [165, 96],
  lungs: [109, 160],
  heart: [173, 178],
  liver: [108, 230],
  pancreas: [176, 262],
  kidneys: [111, 262],
  stomach_intestines: [172, 300],
  reproductive_organs: [164, 340],
  lymph_nodes: [203, 180],
  bones: [57, 320],
  muscles: [200, 370],
  skin: [250, 300],
  general_body: [150, 400],
};

function Organ({ id, parts, selected, lit, onSelect, children }: Choice & { id: PartId; children: ReactNode }) {
  const part = parts.find((item) => item.id === id);
  if (!part) return null;
  const label = [part.name, part.records ? countOf(part.records, "record") : "nothing recorded", part.flagged && FLAGGED[part.flagged]].filter(Boolean).join(", ");
  return (
    <g
      id={id}
      className={[part.records && "has-records", lit && !lit.has(id) && "is-dim"].filter(Boolean).join(" ") || undefined}
      role="button"
      tabIndex={0}
      aria-label={label}
      aria-pressed={selected === id}
      onClick={() => onSelect(id)}
      onKeyDown={(event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        onSelect(id);
      }}
    >
      <title>{label}</title>
      {children}
    </g>
  );
}

const BODY = "M 163 84 C 162 96 162 104 166 109 C 174 117 194 117 208 125 C 222 132 228 148 230 168 C 233 196 238 222 243 250 C 247 280 252 306 256 332 C 263 344 263 364 257 376 C 253 383 247 379 245 368 C 243 352 241 344 238 336 C 230 306 224 280 220 250 C 216 226 212 204 208 182 C 206 206 201 230 200 254 C 199 280 206 300 210 326 C 213 370 207 420 203 466 C 202 486 205 500 203 524 C 200 566 191 600 188 640 C 189 654 199 662 201 670 C 202 677 197 679 188 679 C 182 679 176 679 170 679 C 165 678 165 672 166 664 C 167 640 162 590 163 540 C 164 510 165 490 163 466 C 161 420 156 380 150 354 C 144 380 139 420 137 466 C 135 490 136 510 137 540 C 138 590 133 640 134 664 C 135 672 135 678 130 679 C 124 679 118 679 112 679 C 103 679 98 677 99 670 C 101 662 111 654 112 640 C 109 600 100 566 97 524 C 95 500 98 486 97 466 C 93 420 87 370 90 326 C 94 300 101 280 100 254 C 99 230 94 206 92 182 C 88 204 84 226 80 250 C 76 280 70 306 62 336 C 59 344 57 352 55 368 C 53 379 47 383 43 376 C 37 364 37 344 44 332 C 48 306 53 280 57 250 C 62 222 67 196 70 168 C 72 148 78 132 92 125 C 106 117 126 117 134 109 C 138 104 138 96 137 84 C 128 78 119 62 119 46 C 119 24 132 12 150 12 C 168 12 181 24 181 46 C 181 62 172 78 163 84 Z";
const LUNG = "M 158 142 C 172 128 188 142 194 172 C 199 196 198 212 192 216 C 180 214 166 209 159 204 C 157 184 157 160 158 142 Z";
const LUNG_OPPOSITE = "M 142 142 C 128 128 112 142 106 172 C 101 196 102 212 108 216 C 120 214 134 209 141 204 C 143 184 143 160 142 142 Z";

export function Figure(shared: Choice) {
  return (
    <svg className="body-figure" viewBox="30 2 240 690" role="group" aria-label="Front view body map">
      <Organ id="general_body" {...shared}>
        <path className="body" d={BODY} />
      </Organ>
      <Organ id="skin" {...shared}>
        <path className="line skin" d={BODY} />
      </Organ>
      <Organ id="bones" {...shared}>
        <path className="line bone" d="M 85 142 C 81 172 79 206 75 244 M 71 256 C 66 280 61 306 56 328 M 118 344 C 114 384 112 424 114 466 M 116 482 C 116 540 122 600 124 652" />
        <path className="line spine" d="M 150 112 V 330" />
      </Organ>
      <Organ id="muscles" {...shared}>
        <path className="organ" d="M 215 144 C 224 152 227 178 230 204 C 232 220 231 232 228 238 C 221 224 216 198 213 174 C 212 162 212 152 215 144 Z M 164 372 C 176 356 196 352 203 362 C 204 398 200 430 194 462 C 186 470 176 470 171 462 C 168 430 165 400 164 372 Z M 171 490 C 178 484 190 484 196 494 C 200 524 194 556 187 586 C 182 590 177 588 174 582 C 171 550 169 518 171 490 Z" />
      </Organ>
      <Organ id="brain" {...shared}>
        <path className="organ" d="M 150 24 C 140 17 126 24 127 38 C 122 48 132 58 142 55 C 146 58 154 58 158 55 C 168 58 178 48 173 38 C 174 24 160 17 150 24 Z" />
        <path className="fold" d="M 150 25 V 55 M 138 32 C 143 34 143 40 138 43 M 162 32 C 157 34 157 40 162 43" />
      </Organ>
      <Organ id="thyroid" {...shared}>
        <path className="organ" d="M 150 104 C 146 96 140 93 138 98 C 137 107 142 114 147 112 C 149 111 151 111 153 112 C 158 114 163 107 162 98 C 160 93 154 96 150 104 Z" />
      </Organ>
      <Organ id="lungs" {...shared}>
        <path className="organ" d={LUNG} />
        <path className="organ" d={LUNG_OPPOSITE} />
      </Organ>
      <Organ id="heart" {...shared}>
        <path className="organ" d="M 153 210 C 138 198 134 184 142 177 C 148 173 153 177 155 182 C 159 175 168 173 173 180 C 178 190 168 203 153 210 Z" />
      </Organ>
      <Organ id="kidneys" {...shared}>
        <path className="organ" d="M 114 256 C 104 254 102 286 112 288 C 120 288 121 280 117 273 C 120 266 121 257 114 256 Z M 186 256 C 196 254 198 286 188 288 C 180 288 179 280 183 273 C 180 266 179 257 186 256 Z" />
      </Organ>
      <Organ id="stomach_intestines" {...shared}>
        <path className="organ" d="M 172 222 C 188 218 199 230 194 242 C 189 253 172 254 163 248 C 171 243 171 232 172 222 Z" />
        <path className="organ" d="M 130 278 C 140 272 160 272 170 278 C 180 288 180 314 168 322 C 158 328 142 328 132 322 C 120 314 120 288 130 278 Z" />
        <path className="fold" d="M 132 288 H 164 C 172 288 172 299 164 299 H 136 C 128 299 128 310 136 310 H 166" />
      </Organ>
      <Organ id="liver" {...shared}>
        <path className="organ" d="M 104 240 C 106 222 136 217 168 223 C 166 236 148 242 134 249 C 118 257 104 254 104 240 Z" />
      </Organ>
      <Organ id="pancreas" {...shared}>
        <path className="organ" d="M 128 264 C 128 257 138 257 144 260 C 154 262 164 256 174 258 C 177 263 166 269 152 270 C 140 271 129 271 128 264 Z" />
      </Organ>
      <Organ id="reproductive_organs" {...shared}>
        <path className="organ" d="M 136 340 C 142 335 158 335 164 340 C 164 350 157 358 150 358 C 143 358 136 350 136 340 Z" />
      </Organ>
      <Organ id="lymph_nodes" {...shared}>
        {[[130, 124], [170, 124], [97, 184], [203, 184], [108, 340], [192, 340]].map(([x, y]) => (
          <circle key={`${x} ${y}`} className="organ" cx={x} cy={y} r="6" />
        ))}
      </Organ>
      {shared.parts
        .filter((part) => part.flagged === "now")
        .map(({ id }) => (
          <circle key={id} className="flag-mark" cx={MARKS[id][0]} cy={MARKS[id][1]} r="7" />
        ))}
    </svg>
  );
}
