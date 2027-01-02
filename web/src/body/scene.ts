import {
  BufferAttribute,
  BufferGeometry,
  Color,
  DirectionalLight,
  Group,
  HemisphereLight,
  MathUtils,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  PerspectiveCamera,
  Raycaster,
  Scene,
  ShaderMaterial,
  SphereGeometry,
  Sphere,
  Vector2,
  Vector3,
  WebGLRenderer,
} from "three";
import type { Schemas } from "../api/client";
import { loadLayer, type Layer, type Shape } from "./model";

export type PartId = Schemas["BodyPart"]["id"];
export type View = {
  selected: PartId | null;
  lit: ReadonlySet<PartId> | null;
  recorded: ReadonlySet<PartId>;
  raised: ReadonlySet<PartId>;
  layers: ReadonlySet<Layer>;
  reproductive: "reproductive_female" | "reproductive_male" | "reproductive_organs";
};
export type Hover = { part: PartId; x: number; y: number } | null;
type Events = { onPick: (part: PartId) => void; onHover: (hover: Hover) => void };

const FAINT = 0xc3cedd;
const PALETTE: Record<string, number> = {
  brain: 0xe7a9b8,
  heart: 0xcf4a5e,
  lungs: 0xeb9ca6,
  liver: 0xa4584b,
  kidneys: 0xa95468,
  stomach_intestines: 0xe9ab8d,
  pancreas: 0xdaa873,
  thyroid: 0x5b93c9,
  lymph_nodes: 0x58a98b,
  reproductive_organs: 0xa884cf,
  bones: 0xece3d2,
  muscles: 0xbd5a53,
  vessels: 0xc8434f,
};
const WHOLE: ReadonlySet<PartId> = new Set<PartId>(["general_body", "skin", "bones", "muscles", "lymph_nodes"]);
const HEIGHT = 1.92;
const WIDTH = 0.74;
const CENTER = new Vector3(0, 0.72, 0.06);
const LENS = 26;
const TURN = Math.PI / 4;
const MOST_TILT = 0.45;
const EASE = 7;

const SKIN = {
  vertexShader: `
    varying vec3 facing;
    varying vec3 toEye;
    void main() {
      vec4 place = modelViewMatrix * vec4(position, 1.0);
      facing = normalize(normalMatrix * normal);
      toEye = normalize(-place.xyz);
      gl_Position = projectionMatrix * place;
    }`,
  fragmentShader: `
    uniform vec3 color;
    uniform float strength;
    uniform float solid;
    varying vec3 facing;
    varying vec3 toEye;
    void main() {
      float side = clamp(dot(normalize(facing), normalize(toEye)), 0.0, 1.0);
      float rim = pow(1.0 - side, 2.2);
      float light = 0.72 + 0.28 * side;
      gl_FragColor = vec4(color * mix(1.0, light, solid), mix((0.05 + 0.75 * rim) * strength, 0.96, solid));
      #include <colorspace_fragment>
    }`,
};

type Piece = { mesh: Mesh<BufferGeometry, MeshStandardMaterial>; part: PartId; color: Color; opacity: number; goal: { color: Color; opacity: number } };

const PAIRED: ReadonlySet<PartId> = new Set<PartId>(["kidneys", "lungs"]);

function sideOf(geometry: BufferGeometry): Vector3 {
  const points = geometry.getAttribute("position");
  const sum = new Vector3();
  const point = new Vector3();
  const middle = geometry.boundingSphere?.center ?? sum;
  let count = 0;
  for (let i = 0; i < points.count; i++) {
    point.fromBufferAttribute(points, i);
    if (point.x < middle.x + 0.025 || point.y < middle.y) continue;
    sum.add(point);
    count++;
  }
  return sum.divideScalar(count || 1);
}

function geometryOf({ positions, corners }: Shape): BufferGeometry {
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new BufferAttribute(positions, 3));
  geometry.setIndex(new BufferAttribute(corners, 1));
  geometry.computeVertexNormals();
  geometry.computeBoundingSphere();
  return geometry;
}

const partOf = (name: string): PartId => (name.startsWith("reproductive") ? "reproductive_organs" : name === "vessels" ? "heart" : (name as PartId));

export function createScene(canvas: HTMLCanvasElement, { onPick, onHover }: Events) {
  const context = canvas.getContext("webgl2", { antialias: true, powerPreference: "low-power" });
  if (!context) throw new Error("This browser cannot draw in 3D");
  const renderer = new WebGLRenderer({ canvas, context });
  renderer.setPixelRatio(Math.min(globalThis.devicePixelRatio, 2));
  const isStill = globalThis.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const scene = new Scene();
  const camera = new PerspectiveCamera(LENS, 1, 0.1, 30);
  const body = new Group();
  scene.add(body, new HemisphereLight(0xffffff, 0xb9c2d6, 2.1));
  for (const [x, y, z, power] of [[-1.5, 2.5, 3, 2.2], [2.5, 1, -2, 1.1]] as const) {
    const light = new DirectionalLight(0xffffff, power);
    light.position.set(x, y, z);
    scene.add(light);
  }

  const pieces = new Map<string, Piece>();
  const shown = new Set<Layer>();
  let view: View | null = null;
  let skin: Mesh<BufferGeometry, ShaderMaterial> | null = null;
  const skinGoal = { strength: 1, solid: 0 };
  const marks = new Group();
  body.add(marks);
  const markShape = new SphereGeometry(0.011, 20, 14);
  const markFill = new MeshBasicMaterial({ depthTest: false, transparent: true });
  const markEdge = new MeshBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true });

  const at = { turn: isStill ? 0 : -0.6, tilt: 0, closer: 1, target: CENTER.clone(), distance: 5 };
  const goal = { turn: 0, tilt: 0, closer: 1, target: CENTER.clone(), distance: 5 };
  let fit = 5;
  let frame = 0;
  let before = 0;
  let isGone = false;

  const wake = () => {
    if (!frame && !isGone) {
      before = performance.now();
      frame = requestAnimationFrame(draw);
    }
  };

  function draw(now: number) {
    frame = 0;
    const share = isStill ? 1 : 1 - Math.exp((-EASE * Math.min(now - before, 60)) / 1000);
    before = now;
    let isMoving = false;
    const ease = (from: number, to: number, least = 0.0005) => {
      if (Math.abs(to - from) < least) return to;
      isMoving = true;
      return MathUtils.lerp(from, to, share);
    };
    at.turn = ease(at.turn, goal.turn);
    at.tilt = ease(at.tilt, goal.tilt);
    at.closer = ease(at.closer, goal.closer);
    at.distance = ease(at.distance, goal.distance);
    for (const axis of ["x", "y", "z"] as const) at.target[axis] = ease(at.target[axis], goal.target[axis]);
    for (const piece of pieces.values()) {
      piece.opacity = ease(piece.opacity, piece.goal.opacity, 0.004);
      if (piece.color.equals(piece.goal.color)) continue;
      const gap = Math.abs(piece.color.r - piece.goal.color.r) + Math.abs(piece.color.g - piece.goal.color.g) + Math.abs(piece.color.b - piece.goal.color.b);
      if (gap < 0.01) piece.color.copy(piece.goal.color);
      else {
        isMoving = true;
        piece.color.lerp(piece.goal.color, share);
      }
    }
    for (const { mesh, color, opacity } of pieces.values()) {
      mesh.visible = opacity > 0.01;
      mesh.material.color.copy(color);
      mesh.material.opacity = opacity;
      mesh.material.depthWrite = opacity > 0.6;
      mesh.renderOrder = opacity > 0.6 ? 0 : 1;
    }
    if (skin) {
      const { strength, solid } = skin.material.uniforms as Record<"strength" | "solid", { value: number }>;
      strength.value = ease(strength.value, skinGoal.strength, 0.004);
      solid.value = ease(solid.value, skinGoal.solid, 0.004);
      skin.material.depthWrite = solid.value > 0.6;
    }
    body.rotation.y = at.turn;
    camera.position.set(at.target.x, at.target.y + Math.sin(at.tilt) * at.distance * at.closer, at.target.z + Math.cos(at.tilt) * at.distance * at.closer);
    camera.lookAt(at.target);
    renderer.render(scene, camera);
    if (isMoving) frame = requestAnimationFrame(draw);
  }

  function paint() {
    if (!view) return;
    const { selected, lit, recorded, layers, reproductive } = view;
    const isOnlyPart = selected !== null && !WHOLE.has(selected);
    for (const [name, piece] of pieces) {
      const isLayer = name in PALETTE && ["bones", "muscles", "vessels"].includes(name);
      const isPresent = name.startsWith("reproductive") ? name === reproductive : !isLayer || layers.has(name as Layer);
      const isChosen = selected === piece.part && name !== "vessels";
      const isLit = lit === null || lit.has(piece.part);
      const color = new Color(PALETTE[piece.part === "heart" && name === "vessels" ? "vessels" : piece.part]);
      if (!recorded.has(piece.part) && !isChosen && !isLayer) color.lerp(new Color(FAINT), 0.8);
      piece.goal.color = color;
      piece.goal.opacity = !isPresent ? 0 : isChosen ? 1 : selected ? (isLayer ? 0.16 : 0.13) : !isLit ? 0.13 : name === "muscles" ? 0.4 : recorded.has(piece.part) || isLayer ? 1 : 0.4;
    }
    skinGoal.solid = selected === "skin" ? 1 : 0;
    skinGoal.strength = selected === "general_body" ? 1.9 : isOnlyPart ? 0.55 : 1;
    marks.clear();
    for (const part of view.raised) {
      const mesh = [...pieces.entries()].find(([name, piece]) => piece.part === part && name !== "vessels" && !["bones", "muscles"].includes(name) && piece.goal.opacity > 0)?.[1].mesh;
      const around = mesh?.geometry.boundingSphere;
      if (!around || selected || (lit && !lit.has(part))) continue;
      const place = PAIRED.has(part) ? sideOf(mesh.geometry) : around.center.clone();
      place.z += Math.min(around.radius, 0.05) + 0.01;
      const edge = new Mesh(markShape, markEdge);
      edge.scale.setScalar(1.45);
      const fill = new Mesh(markShape, markFill);
      for (const [order, dot] of [edge, fill].entries()) {
        dot.position.copy(place);
        dot.renderOrder = 5 + order;
        marks.add(dot);
      }
    }
    aim();
  }

  function aim() {
    const selected = view?.selected;
    const mesh = selected && !WHOLE.has(selected) ? [...pieces.entries()].find(([name, piece]) => piece.part === selected && name !== "vessels" && piece.goal.opacity > 0)?.[1].mesh : undefined;
    const around: Sphere | null | undefined = mesh?.geometry.boundingSphere;
    goal.target = around ? around.center.clone() : CENTER.clone();
    goal.distance = around ? Math.max(around.radius * 7.5, fit * 0.3) : fit;
    wake();
  }

  function addShapes(layer: Layer, shapes: Shape[]) {
    for (const shape of shapes) {
      if (layer === "skin") {
        const color = new Color(getComputedStyle(canvas).getPropertyValue("--glass"));
        skin = new Mesh(geometryOf(shape), new ShaderMaterial({ ...SKIN, transparent: true, depthWrite: false, uniforms: { color: { value: color }, strength: { value: 0 }, solid: { value: 0 } } }));
        skin.renderOrder = 3;
        body.add(skin);
        continue;
      }
      const color = new Color(PALETTE[partOf(shape.name)]);
      const mesh = new Mesh(geometryOf(shape), new MeshStandardMaterial({ color, roughness: 0.62, transparent: true, opacity: 0 }));
      mesh.name = shape.name;
      pieces.set(shape.name, { mesh, part: partOf(shape.name), color: color.clone(), opacity: 0, goal: { color, opacity: 0 } });
      body.add(mesh);
    }
  }

  async function show(next: View) {
    view = next;
    const wanted = (["organs", "skin", ...next.layers] as Layer[]).filter((layer) => !shown.has(layer));
    for (const layer of wanted) shown.add(layer);
    paint();
    await Promise.all(
      wanted.map(async (layer) => {
        try {
          const shapes = await loadLayer(layer);
          if (!isGone) addShapes(layer, shapes);
        } catch (error) {
          shown.delete(layer);
          throw error;
        }
      }),
    );
    if (!isGone) paint();
  }

  const ray = new Raycaster();
  function partUnder(event: PointerEvent): PartId | null {
    const box = canvas.getBoundingClientRect();
    ray.setFromCamera(new Vector2(((event.clientX - box.left) / box.width) * 2 - 1, 1 - ((event.clientY - box.top) / box.height) * 2), camera);
    const solid = [...pieces.values()].filter((piece) => piece.goal.opacity > 0.05 && piece.mesh.name !== "vessels");
    const [hit] = ray.intersectObjects(solid.map((piece) => piece.mesh), false);
    return solid.find((piece) => piece.mesh === hit?.object)?.part ?? null;
  }

  let drag: { x: number; y: number; turn: number; tilt: number; isMoved: boolean } | null = null;
  let hoverFrame = 0;
  const down = (event: PointerEvent) => {
    if (!event.isPrimary || event.button !== 0) return;
    drag = { x: event.clientX, y: event.clientY, turn: goal.turn, tilt: goal.tilt, isMoved: false };
    onHover(null);
  };
  const move = (event: PointerEvent) => {
    if (drag) {
      const [x, y] = [event.clientX - drag.x, event.clientY - drag.y];
      if (!drag.isMoved && Math.hypot(x, y) < 6) return;
      if (!drag.isMoved) canvas.setPointerCapture(event.pointerId);
      drag.isMoved = true;
      goal.turn = drag.turn + x * 0.011;
      if (event.pointerType === "mouse") goal.tilt = MathUtils.clamp(drag.tilt + y * 0.004, -MOST_TILT, MOST_TILT);
      wake();
      return;
    }
    if (event.pointerType !== "mouse" || hoverFrame) return;
    hoverFrame = requestAnimationFrame(() => {
      hoverFrame = 0;
      const part = partUnder(event);
      const box = canvas.getBoundingClientRect();
      canvas.style.cursor = part ? "pointer" : "grab";
      onHover(part && { part, x: event.clientX - box.left, y: event.clientY - box.top });
    });
  };
  const up = (event: PointerEvent) => {
    const wasTap = drag && !drag.isMoved;
    drag = null;
    const part = wasTap ? partUnder(event) : null;
    if (part) onPick(part);
  };
  const leave = () => {
    cancelAnimationFrame(hoverFrame);
    hoverFrame = 0;
    onHover(null);
  };
  const stop = () => void (drag = null);
  const listeners = { pointerdown: down, pointermove: move, pointerup: up, pointerleave: leave, pointercancel: stop };
  for (const [name, listener] of Object.entries(listeners)) canvas.addEventListener(name, listener as EventListener);

  const watch = new ResizeObserver(() => {
    const { clientWidth, clientHeight } = canvas;
    if (!clientWidth || !clientHeight) return;
    renderer.setSize(clientWidth, clientHeight, false);
    camera.aspect = clientWidth / clientHeight;
    camera.updateProjectionMatrix();
    const half = Math.tan(MathUtils.degToRad(LENS / 2)) * 2;
    fit = Math.max(HEIGHT / half, WIDTH / (half * camera.aspect)) * 1.06;
    if (at.distance === 5) at.distance = fit;
    aim();
  });
  watch.observe(canvas);

  return {
    show,
    recolor() {
      const style = getComputedStyle(canvas);
      markFill.color.set(style.getPropertyValue("--raised"));
      if (skin) (skin.material.uniforms.color as { value: Color }).value.set(style.getPropertyValue("--glass"));
      wake();
    },
    turn(steps: number) {
      goal.turn += steps * TURN;
      wake();
    },
    zoom(by: number) {
      goal.closer = MathUtils.clamp(goal.closer * by, 0.35, 1.3);
      wake();
    },
    reset() {
      Object.assign(goal, { turn: 0, tilt: 0, closer: 1 });
      aim();
    },
    dispose() {
      isGone = true;
      cancelAnimationFrame(frame);
      cancelAnimationFrame(hoverFrame);
      watch.disconnect();
      for (const [name, listener] of Object.entries(listeners)) canvas.removeEventListener(name, listener as EventListener);
      for (const { mesh } of pieces.values()) {
        mesh.geometry.dispose();
        mesh.material.dispose();
      }
      skin?.geometry.dispose();
      skin?.material.dispose();
      for (const item of [markShape, markFill, markEdge]) item.dispose();
      renderer.dispose();
    },
  };
}

export type BodyScene = ReturnType<typeof createScene>;
