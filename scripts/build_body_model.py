from __future__ import annotations

import csv
import json
import math
import re
import struct
import sys
from array import array
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

SOURCE, OUT = (Path(item) for item in sys.argv[sys.argv.index("--") + 1 :][:2])
PICTURE = "--picture" in sys.argv
VESSEL = re.compile(r"aorta|arter|vein|vena cava|venous|pulmonary trunk|celiac trunk|brachiocephalic trunk|costocervical|thyrocervical", re.IGNORECASE)


def read_names() -> tuple[dict[str, str], dict[str, set[str]]]:
    names = {}
    for path in (SOURCE / "obj").glob("*.obj"):
        with path.open(errors="replace") as lines:
            for line in lines:
                if line.startswith("# English name"):
                    names[path.stem] = line.split(":", 1)[1].strip()
                if line.startswith("v "):
                    break
    kinds: dict[str, set[str]] = {}
    with (SOURCE / "raw/isa_element_parts.txt").open(encoding="utf-8") as table:
        for _, name, element in list(csv.reader(table, delimiter="\t"))[1:]:
            kinds.setdefault(name.lower(), set()).add(element)
    return names, kinds


NAMES, KINDS = read_names()


def named(pattern: str | re.Pattern, *, but: str | None = None) -> set[str]:
    return {
        key
        for key, name in NAMES.items()
        if re.search(getattr(pattern, "pattern", pattern), name, re.IGNORECASE) and not (but and re.search(but, name, re.IGNORECASE))
    }


def of_kind(*names: str) -> set[str]:
    return set().union(*(KINDS.get(name, set()) for name in names))


def load(elements: set[str]) -> list[bpy.types.Object]:
    found = []
    for element in sorted(elements):
        bpy.ops.wm.obj_import(filepath=str(SOURCE / "obj" / f"{element}.obj"), forward_axis="Y", up_axis="Z")
        found += bpy.context.selected_objects
    return found


def join(objects: list[bpy.types.Object], name: str) -> bpy.types.Object:
    bpy.ops.object.select_all(action="DESELECT")
    for item in objects:
        item.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    if len(objects) > 1:
        bpy.ops.object.join()
    whole = bpy.context.view_layer.objects.active
    whole.name = name
    return whole


def triangles(item: bpy.types.Object) -> int:
    item.data.calc_loop_triangles()
    return len(item.data.loop_triangles)


def change(item: bpy.types.Object, kind: str, **settings: object) -> None:
    modifier = item.modifiers.new(kind, kind)
    for key, value in settings.items():
        setattr(modifier, key, value)
    bpy.context.view_layer.objects.active = item
    bpy.ops.object.modifier_apply(modifier=modifier.name)


def outer_only(item: bpy.types.Object, smallest: float) -> None:
    mesh = bmesh.new()
    mesh.from_mesh(item.data)
    waiting, drop = set(mesh.faces), []
    while waiting:
        stack = [waiting.pop()]
        island = list(stack)
        while stack:
            for edge in stack.pop().edges:
                for face in edge.link_faces:
                    if face in waiting:
                        waiting.discard(face)
                        stack.append(face)
                        island.append(face)
        volume = sum(face.verts[0].co.dot(face.verts[i].co.cross(face.verts[i + 1].co)) for face in island for i in range(1, len(face.verts) - 1)) / 6
        if volume < smallest:
            drop += island
    bmesh.ops.delete(mesh, geom=drop, context="FACES")
    mesh.to_mesh(item.data)
    mesh.free()


def shape(name: str, objects: list[bpy.types.Object], most: int, voxel: float, smooth: int = 4, smallest: float = 100) -> bpy.types.Object:
    item = join(objects, name)
    bpy.ops.object.transform_apply()
    before = triangles(item)
    if voxel:
        change(item, "REMESH", mode="VOXEL", voxel_size=voxel)
        outer_only(item, smallest)
    if smooth:
        change(item, "SMOOTH", factor=0.5, iterations=smooth)
    change(item, "DECIMATE", ratio=min(1, most / max(1, triangles(item))))
    print(f"{name}: {before} to {triangles(item)} triangles", flush=True)
    return item


def ball(at: tuple[float, float, float], size: tuple[float, float, float], turn: float = 0) -> bpy.types.Object:
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=14, location=at, scale=size, rotation=(0, turn, 0), radius=1)
    return bpy.context.active_object


def box(objects: list[bpy.types.Object]) -> tuple[Vector, Vector]:
    points = [item.matrix_world @ vertex.co for item in objects for vertex in item.data.vertices]
    return Vector(min(p[i] for p in points) for i in range(3)), Vector(max(p[i] for p in points) for i in range(3))


def clear() -> None:
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()


def write(layer: str, items: list[bpy.types.Object]) -> None:
    parts, blob = [], bytearray()
    for item in items:
        mesh = item.data
        mesh.calc_loop_triangles()
        low, high = box([item])
        span = max(high - low)
        points = array("H", (round((vertex.co[i] - low[i]) / span * 65535) for vertex in mesh.vertices for i in range(3)))
        wide = len(mesh.vertices) > 65535
        corners = array("I" if wide else "H", (index for triangle in mesh.loop_triangles for index in triangle.vertices))
        parts.append(
            {"name": item.name, "at": [round(v, 2) for v in low], "span": round(span, 3), "points": len(points), "corners": len(corners), "wide": wide}
        )
        for data in (points, corners):
            blob += data.tobytes()
            blob += bytes(-len(blob) % 4)
    head = json.dumps(parts, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    (OUT / f"{layer}.bin").write_bytes(struct.pack("<I", len(head)) + head + blob)
    print(f"{layer}.bin {(OUT / f'{layer}.bin').stat().st_size / 1e6:.2f} MB", flush=True)


def wrap(items: list[bpy.types.Object], name: str) -> bpy.types.Object:
    target = join(items, f"{name} target")
    bpy.ops.object.transform_apply()
    mesh = bmesh.new()
    mesh.from_mesh(target.data)
    hull = bmesh.ops.convex_hull(mesh, input=mesh.verts)
    faces = {item for item in hull["geom"] if isinstance(item, bmesh.types.BMFace)}
    bmesh.ops.delete(mesh, geom=[face for face in mesh.faces if face not in faces], context="FACES")
    data = bpy.data.meshes.new(name)
    mesh.to_mesh(data)
    mesh.free()
    item = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(item)
    change(item, "REMESH", mode="VOXEL", voxel_size=3)
    for _ in range(3):
        change(item, "SHRINKWRAP", target=target, wrap_method="NEAREST_SURFACEPOINT")
        change(item, "SMOOTH", factor=0.5, iterations=4)
    bpy.data.objects.remove(target)
    return item


def lungs(chest: tuple[Vector, Vector]) -> list[bpy.types.Object]:
    bpy.ops.import_scene.gltf(filepath=str(SOURCE / "raw/3d-vh-m-lung.glb"))
    found = [item for item in bpy.context.selected_objects if item.type == "MESH"]
    keep = [item for item in found if item.name.endswith("bronchopulmonary_segment")]
    for item in found:
        if item not in keep:
            bpy.data.objects.remove(item)
    low, high = box(keep)
    size, room = high - low, chest[1] - chest[0]
    scale = Matrix.Diagonal((*(room[i] / size[i] for i in range(3)), 1))
    move = Matrix.Translation(chest[0]) @ scale @ Matrix.Translation(-low)
    for item in keep:
        item.parent, item.matrix_world = None, move @ item.matrix_world
    sides = {side: [item for item in keep if f"_{side}_" in item.name] for side in ("left", "right")}
    return [wrap(items, f"{side} lung") for side, items in sides.items()]


def picture(name: str, at: tuple[float, float, float], look: float) -> None:
    scene = bpy.context.scene
    for hidden in ("reproductive_male", "reproductive_organs"):
        if hidden in bpy.data.objects:
            bpy.data.objects[hidden].hide_render = True
    bpy.ops.object.camera_add(location=at, rotation=(math.pi / 2, 0, math.atan2(at[0], -at[1])))
    scene.camera = bpy.context.active_object
    scene.camera.data.type, scene.camera.data.ortho_scale, scene.camera.data.clip_end = "ORTHO", look, 10000
    scene.render.engine, scene.render.resolution_x, scene.render.resolution_y = "BLENDER_WORKBENCH", 700, 1400
    scene.display.shading.color_type, scene.render.filepath = "RANDOM", str(OUT / name)
    bpy.ops.render.render(write_still=True)


LAYERS = {
    "bones": lambda: [shape("bones", load(of_kind("bone organ") | named(r"costal cartilage|sternum|manubrium|xiphoid")), 46000, 2.6, 1)],
    "muscles": lambda: [
        shape(
            "muscles",
            load(of_kind("muscle organ") | named(r"head of .*(biceps|triceps|gastroc)|part of .*(deltoid|trapezius|pectoralis)|vastus|rectus femoris")),
            60000,
            3.4,
            1,
        )
    ],
    "vessels": lambda: [shape("vessels", load(named(VESSEL, but=r"segment|region of|lobe|brain|gyrus|muscle")), 50000, 1.9, 1, 30)],
}


def organs() -> list[bpy.types.Object]:
    throat = box(load(named(r"^trachea$")))
    for item in list(bpy.context.selected_objects):
        bpy.data.objects.remove(item)
    ribs = load(named(r"(second|third|fourth|fifth|sixth|seventh|eighth|ninth) rib"))
    low, high = box(ribs)
    for item in ribs:
        bpy.data.objects.remove(item)
    middle, top = (throat[0].x + throat[1].x) / 2, throat[1].z
    front = throat[0].y
    chest = (Vector((low.x + 16, low.y + 22, low.z + 48)), Vector((high.x - 16, high.y - 14, high.z + 14)))
    made = [
        shape(
            "brain",
            load(named(r"gyrus|lobule|occipital lobe|cerebellum$|medulla oblongata|^pons$|midbrain$|insula|white matter of .*hemisphere")),
            16000,
            1.7,
            1,
        ),
        shape("heart", load(named(r"wall of .*(ventricle|atrium)|interventricular septum|ascending aorta|arch of aorta|pulmonary trunk")), 9000, 1.4, 2),
        join([shape("lobes", lungs(chest), 12000, 2, 2), shape("airway", load(named(r"^trachea$|^(left |right )?main bronchus$")), 1500, 1.5, 2)], "lungs"),
        shape(
            "liver",
            load(
                {
                    key
                    for key in of_kind(*(kind for kind in KINDS if re.match(r"(segment of liver|region of .*liver|caudate lobe of liver)", kind)))
                    if not re.search(r"^(left|right|inter).*vein$|duct|arter", NAMES[key], re.IGNORECASE)
                }
                | named(r"^gallbladder$")
            ),
            6000,
            2,
            3,
        ),
        shape("kidneys", load(named(r"^(left |right )?(kidney|ureter)$|^urinary bladder$")), 7000, 1.5, 2),
        shape(
            "stomach_intestines",
            load(named(r"^(stomach|duodenum|esophagus|appendix|rectum)$|jejunum|ileum|(ascending|transverse|descending|sigmoid) colon$|cecum|ileocecal")),
            20000,
            1.8,
            2,
        ),
        shape("pancreas", load(named(r"^parenchyma of pancreas$|^pancreas$")), 3000, 1.3, 2),
        shape(
            "thyroid",
            [ball((middle + side * 15, front + 2, top - 22), (8.5, 7.5, 21), side * 0.2) for side in (-1, 1)]
            + [ball((middle, front - 4, top - 30), (13, 4.5, 7))],
            2500,
            1.2,
            6,
        ),
    ]
    pelvis = Vector((middle, -75, 905))
    made += [
        shape("reproductive_male", load(named(r"^prostate$|seminal vesicle")), 1500, 1, 2),
        shape("reproductive_female", womb(pelvis), 2600, 1.4, 4),
        shape("reproductive_organs", [ball(pelvis, (20, 14, 24))], 800, 1.5, 2),
        shape("lymph_nodes", load(named(r"^spleen$")) + nodes(middle), 5000, 1.4, 2),
    ]
    return made


def womb(at: Vector) -> list[bpy.types.Object]:
    found = [ball(at + Vector((0, 0, 12)), (19, 14, 22)), ball(at + Vector((0, 2, -16)), (8, 8, 20))]
    for side in (-1, 1):
        found += [ball(at + Vector((side * (16 + step * 5), 0, 24 + 5 * math.sin(step / 2))), (5 - step * 0.2, 4.5 - step * 0.2, 4)) for step in range(8)]
        found.append(ball(at + Vector((side * 50, 3, 12)), (9, 7, 13), side * 0.5))
    return found


def nodes(middle: float) -> list[bpy.types.Object]:
    places = [
        (38, -95, 1428),
        (42, -88, 1405),
        (36, -98, 1452),
        (124, -95, 1262),
        (130, -90, 1238),
        (116, -102, 1284),
        (66, -135, 880),
        (76, -130, 858),
        (58, -138, 902),
    ]
    return [ball((middle + side * x, y, z), (6, 5, 8)) for x, y, z in places for side in (-1, 1)]


def neutral(item: bpy.types.Object) -> None:
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, -240, 735), scale=(104, 250, 158))
    change(item, "BOOLEAN", operation="DIFFERENCE", solver="EXACT", object=bpy.context.active_object)
    bpy.data.objects.remove(bpy.data.objects["Cube"])
    fill = []
    for z in range(660, 822, 9):
        left, right = (item.ray_cast((side * 57, -400, z), (0, 1, 0))[1].y for side in (-1, 1))
        gap = max(0, (772 - z) * 0.2)
        places = (x for x in range(-54, 55, 9) if abs(x) >= gap)
        fill += [ball((x, left + (right - left) * (x + 57) / 114 + 15 + 6 * (abs(x) < 20), z), (15, 15, 15)) for x in places]
    bpy.ops.object.select_all(action="DESELECT")
    item = join([item, *fill], "skin")
    bpy.ops.object.transform_apply()
    change(item, "REMESH", mode="VOXEL", voxel_size=4)
    outer_only(item, 100)
    group = item.vertex_groups.new(name="blend")
    for vertex in item.data.vertices:
        x, y, z = vertex.co
        away = math.hypot(x / 95, (z - 745) / 135)
        if y < -20 and away < 1:
            group.add([vertex.index], min(1, 2.5 * (1 - away)), "REPLACE")
    change(item, "SMOOTH", factor=0.5, iterations=260, vertex_group="blend")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    clear()
    wanted = [item for item in sys.argv if item in LAYERS]
    for layer in wanted:
        write(layer, LAYERS[layer]())
        if PICTURE:
            picture(f"{layer}.png", (0, -3000, 850), 1800)
        clear()
    if "organs" in sys.argv:
        write("organs", organs())
        if PICTURE:
            picture("organs.png", (0, -3000, 1200), 1150)
    if "skin" in sys.argv:
        clear()
        item = load(named(r"^skin$"))[0]
        bpy.ops.object.transform_apply()
        item = shape("skin", [item], 200000, 4, 0)
        neutral(item)
        write("skin", [shape("skin", [bpy.data.objects["skin"]], 24000, 0, 6)])
        if PICTURE:
            picture("skin.png", (0, -3000, 850), 1800)
            picture("skin-side.png", (-3000, -100, 850), 1800)
            picture("skin-near.png", (0, -3000, 800), 600)


main()
