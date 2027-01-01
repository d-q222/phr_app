import bones from "./models/bones.bin?url";
import muscles from "./models/muscles.bin?url";
import organs from "./models/organs.bin?url";
import skin from "./models/skin.bin?url";
import vessels from "./models/vessels.bin?url";

const FILES = { bones, muscles, organs, skin, vessels };
export type Layer = keyof typeof FILES;
export type Shape = { name: string; positions: Float32Array; corners: Uint16Array | Uint32Array };
type Head = { name: string; at: [number, number, number]; span: number; points: number; corners: number; wide: boolean };

const STEPS = 65_535;
const MILLIMETERS = 1000;
const padded = (bytes: number) => bytes + (-bytes & 3);

export function readShapes(file: ArrayBuffer): Shape[] {
  const headBytes = new DataView(file).getUint32(0, true);
  const heads = JSON.parse(new TextDecoder().decode(new Uint8Array(file, 4, headBytes))) as Head[];
  let offset = 4 + headBytes;
  return heads.map(({ name, at, span, points, corners, wide }) => {
    const steps = new Uint16Array(file, offset, points);
    offset += padded(steps.byteLength);
    const indexes = wide ? new Uint32Array(file, offset, corners) : new Uint16Array(file, offset, corners);
    offset += padded(indexes.byteLength);
    const positions = new Float32Array(points);
    for (let i = 0; i < points; i += 3) {
      const [x, y, z] = [0, 1, 2].map((side) => ((at[side] ?? 0) + ((steps[i + side] ?? 0) / STEPS) * span) / MILLIMETERS) as [number, number, number];
      positions.set([x, z, -y], i);
    }
    return { name, positions, corners: indexes };
  });
}

const loading = new Map<Layer, Promise<Shape[]>>();

export function loadLayer(layer: Layer): Promise<Shape[]> {
  const known = loading.get(layer);
  if (known) return known;
  const wanted = fetch(FILES[layer]).then(async (answer) => {
    if (!answer.ok) throw new Error(`The ${layer} did not load: ${answer.status}`);
    return readShapes(await answer.arrayBuffer());
  });
  loading.set(layer, wanted);
  wanted.catch(() => loading.delete(layer));
  return wanted;
}
