# Layout scripts

Templates for the build and check scripts. Copy one into `03_blender/` beside the file it builds (a build script) or into `tools/` at the film's root (a check or test script, which writes only to `qc/`), change the tables at its top, and run it with `story-shorts blender run` from the film folder. The set, stand-in, shot, check and flat-still scripts have been run headless end to end, with `story-shorts check-standin` and `story-shorts clay`.

## Contents
- Conventions every script follows
- Set blockout: `build_set.py`
- Set gate: `review_set.py`
- Stand-in: `build_standin.py`
- A front still for the eye line: `front_still.py`
- A user's model
- Shot blocking: `build_<shot>.py`
- Blocking checks: `check_shot.py`
- A flat clay still: `flat_still.py`
- Standing on uneven ground
- Hiding fur and hair in a shot

## Conventions every script follows

- Run from the film folder, so `os.path.abspath(os.getcwd())` is the film's root. Build every path you write from it: a relative render path lands on the drive root.
- Script arguments come after `--`: `sys.argv[sys.argv.index("--") + 1:]`.
- Rebuild from scratch: remove every object first (the factory scene brings a cube, a camera and a light; the cube alone stops the clay as an unmapped mesh), then build, then save with `bpy.ops.wm.save_as_mainfile(filepath=<absolute path>)`.
- Call `bpy.context.view_layer.update()` before reading `matrix_world` of objects you just made or moved; until then it is stale.
- Print one result line at the end, so the run's output says what was written.
- Keep each character's collection named after its folder (`NAME` below). `story-shorts clay` measures a character by that name, so a collection left under another name (a user model's, say) is a character it cannot find: rename the appended collection in the shot script, never in the user's file.

## Set blockout: `build_set.py`

Run: `story-shorts blender run 03_blender/locations/build_set.py -- attic`

For a single-camera blockout (stage 7), add a comma list of the plan's view cameras after the location: `-- attic C1` or `-- attic C1,C3`. The set then holds only those cameras, and drops any item whose plan rectangle lies wholly outside every listed camera's view (with a 1 m margin). Walls and floor are always built. Run it again with a longer list, or none, to rebuild the same file for a second camera.

```python
import json
import math
import os
import re
import sys

import bmesh
import bpy
from mathutils import Matrix

ARGS = sys.argv[sys.argv.index("--") + 1:]
LOC = ARGS[0]
ONLY = [n for n in ARGS[1].split(",") if n] if len(ARGS) > 1 else None  # view cameras to build; None builds every one
ROOT = os.path.abspath(os.getcwd())
PLAN = os.path.join(ROOT, "02_references", "locations", LOC, "floor-plan.json")
OUT = os.path.join(ROOT, "03_blender", "locations", f"{LOC}.blend")
MARGIN = 100                     # cm kept around a listed camera's view, so a piece at its edge is not dropped
WALL_H = 2.4                     # metres; heights come from location.md, the plan has none
HEIGHTS = {"table": 0.75}        # item key -> height in metres
OPENING = {"window": (0.9, 2.0), "door": (-0.1, 2.0)}  # bottom and top of the hole, metres
EYE = 1.2                        # reference camera height; the shot's camera plan sets the real one
VIEW_CAMERA = re.compile(r"C\d")  # view cameras are labelled C1, C2 ...; every other label is a shot id

plan = json.load(open(PLAN, encoding="utf-8"))
if ONLY is not None:
    known = {c["label"] for c in plan.get("cameras", []) if VIEW_CAMERA.match(c["label"])}
    if not set(ONLY) <= known:
        sys.exit(f"build_set.py: no view camera {sorted(set(ONLY) - known)} on the plan; the plan has {sorted(known)}")
for o in list(bpy.data.objects):  # the factory scene's cube, camera and light
    bpy.data.objects.remove(o)
coll = bpy.data.collections.new(f"SET_{LOC}")
bpy.context.scene.collection.children.link(coll)


def in_view(it, c):
    """Whether the plan rectangle of item `it` reaches camera `c`'s view: not wholly behind or beside it. The view is
    the cone between the two edges of the horizontal fov; the rectangle is out only when all four corners lie
    beyond one edge by more than MARGIN. Plan x runs right and y down; aim 0 looks toward y = 0."""
    half = math.radians(c.get("fov", 55)) / 2
    a = math.radians(c["aim"])
    fwd, right = (math.sin(a), -math.cos(a)), (math.cos(a), math.sin(a))
    corners = [(it["x"] + dx * it["w"], it["y"] + dy * it["d"]) for dx in (0, 1) for dy in (0, 1)]
    for sign in (1, -1):  # the left and the right edge of the view
        # the edge's outward normal is (sign * right) turned back by the half angle toward the view's centre
        n = (sign * right[0] * math.cos(half) - fwd[0] * math.sin(half),
             sign * right[1] * math.cos(half) - fwd[1] * math.sin(half))
        if all((px - c["x"]) * n[0] + (py - c["y"]) * n[1] > MARGIN for px, py in corners):
            return False
    return True


def box(name, x0, y0, x1, y1, z0, z1):
    """A box from plan corners (cm; x right, y down from the far wall) and heights (m).
    Blender X = x / 100, Y = -y / 100, so the far wall sits at Y = 0 and the room runs toward -Y."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    centre = ((x0 + x1) / 200, -(y0 + y1) / 200, (z0 + z1) / 2)
    size = (abs(x1 - x0) / 100, abs(y1 - y0) / 100, z1 - z0)
    bmesh.ops.transform(bm, matrix=Matrix.LocRotScale(centre, None, size), verts=bm.verts)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    coll.objects.link(o)
    return o


W, D, T = plan["room"]["width"], plan["room"]["depth"], plan["room"].get("wall", 12)
box(f"set_{LOC}_floor", -T, -T, W + T, D + T, -0.05, 0.0)
walls = {"top": (-T, -T, W + T, 0), "bottom": (-T, D, W + T, D + T), "left": (-T, 0, 0, D), "right": (W, 0, W + T, D)}
for side, (x0, y0, x1, y1) in walls.items():
    wall = box(f"set_{LOC}_wall_{side}", x0, y0, x1, y1, 0.0, WALL_H)
    for i, op in enumerate(o for o in plan.get("openings", []) if o["wall"] == side):
        a, w = op["at"], op["width"]  # "at" is the opening's centre along its wall
        lo, hi = OPENING[op.get("kind", "window")]
        if side in ("top", "bottom"):
            cut = box(f"cut_{LOC}_{side}_{i}", a - w / 2, y0 - 1, a + w / 2, y1 + 1, lo, hi)
        else:
            cut = box(f"cut_{LOC}_{side}_{i}", x0 - 1, a - w / 2, x1 + 1, a + w / 2, lo, hi)
        cut.hide_render, cut.display_type = True, "WIRE"  # a cutter never renders, so it needs no clay rule
        mod = wall.modifiers.new("opening", "BOOLEAN")
        mod.operation, mod.object = "DIFFERENCE", cut
views = [c for c in plan.get("cameras", []) if VIEW_CAMERA.match(c["label"]) and (ONLY is None or c["label"] in ONLY)]
for it in plan.get("items", []):
    if {"x", "y", "w", "d"} <= it.keys():  # rect, bed, hatch; build bulbs and circles by hand
        if ONLY is not None and not any(in_view(it, c) for c in views):
            continue  # a single-camera blockout leaves out what no listed camera sees
        box(f"set_{LOC}_{it['key']}", it["x"], it["y"], it["x"] + it["w"], it["y"] + it["d"],
            0.0, HEIGHTS.get(it["key"], 0.5))
for c in plan.get("cameras", []):  # the plan's views, to check the blockout against the reference images
    if not VIEW_CAMERA.match(c["label"]):
        continue  # labelled with a shot id: a frames shot's start frame, a composition note, not built
    if ONLY is not None and c["label"] not in ONLY:
        continue  # a single-camera blockout builds only the cameras it was asked for
    data = bpy.data.cameras.new(c["label"])
    data.sensor_fit = "HORIZONTAL"
    data.angle_x = math.radians(c.get("fov", 55))
    cam = bpy.data.objects.new(c["label"], data)
    coll.objects.link(cam)
    cam.location = (c["x"] / 100, -c["y"] / 100, EYE)
    cam.rotation_euler = (math.radians(90), 0.0, math.radians(-c["aim"]))  # aim 0 looks at the far wall

bpy.context.scene.render.fps = 24
os.makedirs(os.path.dirname(OUT), exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print(f"set {LOC}: {len(coll.objects)} objects in {OUT}")
```

## Set gate: `review_set.py`

Renders every camera in the set at the film's shape (studio-lit Workbench, the clay's look) and runs the delivery gate.
Run: `story-shorts blender run tools/review_set.py 03_blender/locations/attic.blend -- attic`

```python
import os
import sys

import bpy
import bx_audit
from story_shorts.blender_lib import scene as ss
from story_shorts.project import load_config

LOC = sys.argv[sys.argv.index("--") + 1]
ROOT = os.path.abspath(os.getcwd())
OUT = os.path.join(ROOT, "qc", "locations")  # review renders are tests: never beside the .blend
os.makedirs(OUT, exist_ok=True)

sc = bpy.context.scene
ss.setup_output(sc, load_config(ROOT).aspect, "360p")
sc.render.engine = "BLENDER_WORKBENCH"
sc.display.shading.light, sc.display.shading.color_type = "STUDIO", "OBJECT"
for cam in [o for o in sc.objects if o.type == "CAMERA"]:
    sc.camera = cam
    sc.render.filepath = os.path.join(OUT, f"{LOC}_{cam.name}.png")
    bpy.ops.render.render(write_still=True)
parts = [o for o in sc.objects if o.type == "MESH" and not o.hide_render]
gate = bx_audit.deliverable(parts, profile="render", ground=0.0)
print("gate:", "pass" if gate["pass"] else "FAIL", gate["errors"][:10], gate["warnings"][:5])
```

Open each render beside the matching view in `02_references/locations/<location>/`. The gate's "no material" warnings don't matter: the clay colours objects itself.

## Stand-in: `build_standin.py`

Run: `story-shorts blender run 03_blender/standins/build_standin.py -- hero`, then `story-shorts check-standin hero`. The table below is a round plush figure; replace every number with your measurements of the sheet.

```python
import os
import sys

import bmesh
import bpy
from mathutils import Matrix

NAME = sys.argv[sys.argv.index("--") + 1]
ROOT = os.path.abspath(os.getcwd())
OUT = os.path.join(ROOT, "03_blender", "standins", f"{NAME}.blend")

# Design table, measured on the sheet in pixels: x from the figure's centre line (+ is the
# character's left, screen right on the front view), z up from the soles, y from the side view
# (- is the front). The figure is FIG_PX tall on fullbody.png and HEIGHT metres in the line-up.
HEIGHT, FIG_PX = 0.30, 600
PARTS = {  # part: (shape, parent, centre (x, y, z), size (x, y, z), pivot (x, y, z) or None = centre)
    "body":  ("sphere", None,   (0, 0, 170),      (300, 260, 340), None),
    "head":  ("sphere", "body", (0, 0, 430),      (280, 240, 250), (0, 0, 330)),
    "ear_L": ("sphere", "head", (70, 0, 545),     (60, 40, 110), (60, 0, 500)),   # tips at FIG_PX
    "ear_R": ("sphere", "head", (-70, 0, 545),    (60, 40, 110), (-60, 0, 500)),
    "arm_L": ("sphere", "body", (150, -10, 200),  (70, 70, 130), (130, -10, 250)),
    "arm_R": ("sphere", "body", (-150, -10, 200), (70, 70, 130), (-130, -10, 250)),
    "leg_L": ("sphere", "body", (70, -20, 35),    (90, 110, 70), (70, -20, 60)),  # soles on z = 0
    "leg_R": ("sphere", "body", (-70, -20, 35),   (90, 110, 70), (-70, -20, 60)),
    "eye_L": ("sphere", "head", (50, -112, 450),  (30, 14, 40), None),   # its own object: its own clay rule
    "eye_R": ("sphere", "head", (-50, -112, 450), (30, 14, 40), None),
    "mouth": ("sphere", "head", (0, -118, 395),   (50, 10, 14), None),
}

S = HEIGHT / FIG_PX
for o in list(bpy.data.objects):  # the factory scene's cube, camera and light
    bpy.data.objects.remove(o)
coll = bpy.data.collections.new(NAME)  # shots append this collection by name
bpy.context.scene.collection.children.link(coll)
root = bpy.data.objects.new(f"{NAME}_root", None)  # an empty at the feet: move the character by this
coll.objects.link(root)
# Facing is measured from the body's or the root's yaw (local -Y is forward). A model that cannot carry its yaw
# gets an empty named f"{NAME}_facing" parented to the root, with local -Y forward; it wins over the root.


def m(v):
    return tuple(c * S for c in v)


objs = {}
for part, (shape, parent, centre, size, pivot) in PARTS.items():
    pivot = pivot or centre
    me = bpy.data.meshes.new(f"{NAME}_{part}")
    bm = bmesh.new()
    if shape == "sphere":
        bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=0.5)
    else:  # "cylinder"
        bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=0.5, radius2=0.5, depth=1.0)
    offset = tuple(c - p for c, p in zip(m(centre), m(pivot)))  # the mesh sits around the pivot
    bmesh.ops.transform(bm, matrix=Matrix.LocRotScale(offset, None, m(size)), verts=bm.verts)
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    o = bpy.data.objects.new(f"{NAME}_{part}", me)
    coll.objects.link(o)
    o.location = m(pivot)
    objs[part] = o
bpy.context.view_layer.update()  # matrix_world is stale until the depsgraph runs
for part, (_, parent, _, _, _) in PARTS.items():  # parent after placing, keeping world positions
    o = objs[part]
    p = objs[parent] if parent else root
    o.parent = p
    o.matrix_parent_inverse = p.matrix_world.inverted()

os.makedirs(os.path.dirname(OUT), exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print(f"stand-in {NAME}: {len(PARTS)} parts, {HEIGHT} m tall, in {OUT}")
```

Pose a part by rotating its object: its origin is the pivot. To read the figure's pixels (with `story-shorts-python`, not plain `python`), mask the sheet's figure against its plain background (the check does the same) and take the rows and columns of each landmark. The table spans 0 to FIG_PX, soles to ear tips, so the figure is HEIGHT tall with its feet on Z = 0.

## A front still for the eye line: `front_still.py`

After `check-standin` passes, render the figure front-on with its eyes and mouth dark, for the eye line and the tips. Orthographic and framed on the bounds of what renders, like the check; the .blend is not saved. A prop works the same way (`qc/standins/<prop>_front.png`).
Run: `story-shorts blender run tools/front_still.py 03_blender/standins/hero.blend -- hero`

```python
import os
import sys

import bpy
from mathutils import Vector

NAME = sys.argv[sys.argv.index("--") + 1]
ROOT = os.path.abspath(os.getcwd())
OUT = os.path.join(ROOT, "qc", "standins", f"{NAME}_front.png")  # a test render: never beside the .blend
os.makedirs(os.path.dirname(OUT), exist_ok=True)
DARK = ("eye", "mouth")  # parts whose name holds one of these render DARK_GREY, the rest BODY_GREY
BODY_GREY, DARK_GREY = 0.6, 0.08

sc = bpy.context.scene
parts = [o for o in sc.objects if o.type == "MESH" and not o.hide_render]
for o in parts:
    g = DARK_GREY if any(k in o.name.lower() for k in DARK) else BODY_GREY
    o.color = (g, g, g, 1.0)
pts = [o.matrix_world @ Vector(c) for o in parts for c in o.bound_box]
lo, hi = (Vector([f(p[i] for p in pts) for i in range(3)]) for f in (min, max))
centre, size = (lo + hi) / 2, hi - lo
world = bpy.data.worlds.new("front_still")
world.color = (1.0, 1.0, 1.0)
sc.world = world
sc.render.engine = "BLENDER_WORKBENCH"
sc.render.resolution_x = sc.render.resolution_y = 800
sc.render.resolution_percentage = 100
sh = sc.display.shading
sh.light, sh.color_type, sh.background_type = "FLAT", "OBJECT", "WORLD"
sh.show_shadows = sh.show_cavity = sh.show_object_outline = False
sc.view_settings.view_transform, sc.view_settings.look = "Standard", "None"
cam = bpy.data.objects.new("front_cam", bpy.data.cameras.new("front_cam"))
cam.data.type, cam.data.ortho_scale, cam.data.clip_end = "ORTHO", max(size.x, size.z) * 1.15, 1000.0
sc.collection.objects.link(cam)
cam.location = centre + Vector((0.0, -(size.length * 3 + 1.0), 0.0))  # in front: characters face -Y
cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
sc.camera = cam
sc.render.filepath = OUT
bpy.ops.render.render(write_still=True)
print(f"front still: {OUT}")
```

For a user's model, set `DARK` to its eye and mouth object names.

## A user's model

When `02_references/characters/<name>/3d/` holds a .blend, append from it instead of a stand-in. Find its collections first:

```python
path = "<absolute path to the user's .blend>"
with bpy.data.libraries.load(path) as (src, _):
    print(src.collections)
```

Then `ss.append_collection(path, "<collection>")` in the shot script, with the model's own collection name, then rename the appended collection to the character's folder name (`bpy.data.collections[...].name = "<name>"`) because the measurement finds the character by that name; a `<name>_root` object or `<name>_...` objects also work. If the model's forward is not local -Y, add an empty `<name>_facing` that is. Add clay rules for its object names, and hide its fur and hair in the shot (below). Never save into the user's file.

## Shot blocking: `build_<shot>.py`

Run: `story-shorts blender run 03_blender/shots/S04/build_S04.py -- S04`. The camera swing is an example: a pivot at the subject turns the camera round it, from behind to front-on between the starts of two narration lines. The chaser stands behind the hero, outside the camera's arc on the side the camera does not pass, so the chaser is never between the camera and the hero. Choose the swing's direction the same way in your shot, then confirm it with `check_shot.py`.

```python
import json
import math
import os
import sys

import bpy
from story_shorts.blender_lib import scene as ss

SHOT = sys.argv[sys.argv.index("--") + 1]
ROOT = os.path.abspath(os.getcwd())
B = os.path.join(ROOT, "03_blender")
OUT = os.path.join(B, "shots", SHOT, f"{SHOT}.blend")
FPS = 24
CAST = ["hero", "chaser"]  # stand-in names
HERO_AT, CHASER_AT = (3.0, -3.9, 0.0), (3.3, -2.4, 0.0)  # from the camera plan; the chaser 1.5 m behind, +X side
RADIUS = 0.9  # camera distance from the hero; the chaser must stay outside this arc

shot = next(s for s in json.load(open(os.path.join(ROOT, "05_prompts", "shots.json"), encoding="utf-8"))["shots"]
            if s["id"] == SHOT)
timing = json.load(open(os.path.join(ROOT, "01_story", "timing.json"), encoding="utf-8"))
lines = timing["shots"].get(SHOT, {}).get("lines", [])
dur = int(str(shot["dur"]).rstrip("s"))

for o in list(bpy.data.objects):  # the factory scene's cube, camera and light
    bpy.data.objects.remove(o)
sc = bpy.context.scene
sc.render.fps, sc.render.fps_base = FPS, 1.0
sc.frame_start, sc.frame_end = 1, dur * FPS  # whole seconds: the clay needs no padding

ss.append_collection(os.path.join(B, "locations", f"{shot['scene']}.blend"), f"SET_{shot['scene']}")
for name in CAST:
    ss.append_collection(os.path.join(B, "standins", f"{name}.blend"), name)
for o in list(sc.objects):  # the set's plan cameras are references, not this shot's camera
    if o.type == "CAMERA":
        bpy.data.objects.remove(o)


def drawn(t):
    """The drawn frame at or just before t seconds: on twos the clay shows frame_start, +2, +4 ..."""
    f = sc.frame_start + round(t * FPS)
    return f - (f - sc.frame_start) % 2


BEAT = {x["id"]: drawn(x["start_s"]) for x in lines}  # each line's first word
END = sc.frame_end - 1                                 # the last drawn frame

hero, chaser = bpy.data.objects["hero_root"], bpy.data.objects["chaser_root"]
hero.location, chaser.location = HERO_AT, CHASER_AT

pivot = bpy.data.objects.new(f"RIG_{SHOT}", None)  # turning the pivot swings the camera round the hero
sc.collection.objects.link(pivot)
pivot.location = (HERO_AT[0], HERO_AT[1], 0.2)
cam = bpy.data.objects.new(f"CAM_{SHOT}", bpy.data.cameras.new(f"CAM_{SHOT}"))
sc.collection.objects.link(cam)
cam.parent = pivot
cam.location = (0.0, -RADIUS, 0.15)  # in front of the pivot, a little above it
cam.rotation_euler = (math.radians(85), 0.0, 0.0)
cam.data.lens = 35
sc.camera = cam


def key(obj, frame, **values):
    for path, v in values.items():
        setattr(obj, path, v)
        obj.keyframe_insert(path, frame=frame)


lead, second = [x["id"] for x in lines[:2]]  # the shot's first two narration lines
# The swing goes -180 -> 0 degrees, round the hero's -X side, away from the chaser on the +X side.
# Keyed +180 -> 0 instead, the camera would pass the chaser; check_shot.py would name those frames.
key(pivot, sc.frame_start, rotation_euler=(0.0, 0.0, math.radians(-180)))  # behind the hero
key(pivot, BEAT[lead], rotation_euler=(0.0, 0.0, math.radians(-180)))      # hold until the first line
key(pivot, BEAT[second], rotation_euler=(0.0, 0.0, 0.0))                  # front-on as the second starts
key(pivot, END, rotation_euler=(0.0, 0.0, 0.0))                           # hold: a clean end

sc.frame_set(sc.frame_start)  # save on the first frame: the clay maps what renders on the current frame
os.makedirs(os.path.dirname(OUT), exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print(f"shot {SHOT}: frames {sc.frame_start}-{sc.frame_end}, beats {BEAT}, in {OUT}")
```

Turn a character by its root's yaw (or by `<name>_facing`): the clay measures that yaw against the line of sight to the camera. After the render, read `qc/clay/<shot>.md`, fix each must-fix here by changing the blocking, and render again. Give each near mass its own role (the `set_<location>_<key>` names do that) and its own grey, or a colour for a key set piece a prompt names, and keep masses as separate objects.

Character animation goes in the same script: key the parts and the root with `key()` on drawn frames, or use `bx_anim` (`key_pose`, `breakdown`) as the animation skill describes.

## Blocking checks: `check_shot.py`

Run: `story-shorts blender run tools/check_shot.py 03_blender/shots/S04/S04.blend -- hero chaser`. The first name is the subject; the second, if given, is a chaser that must stay at or behind the subject's depth.

```python
import sys

import bpy
import bx_anim
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

names = sys.argv[sys.argv.index("--") + 1:]
sc = bpy.context.scene
cam = sc.camera
drawn = range(sc.frame_start, sc.frame_end + 1, 2)  # on twos the clay shows only these


def parts(name):
    return [o for o in sc.objects if o.name.startswith(f"{name}_") and o.type == "MESH" and not o.hide_render]


def depth(objs):
    """Distance in front of the camera, along its view axis, of the objects' bounding-box centre."""
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    centre = sum(pts, Vector()) / len(pts)
    return -(cam.matrix_world.inverted() @ centre).z


def in_frame(objs):
    for o in objs:
        for c in o.bound_box:
            x, y, z = world_to_camera_view(sc, cam, o.matrix_world @ Vector(c))
            if z > 0 and 0 <= x <= 1 and 0 <= y <= 1:
                return True
    return False


subject = parts(names[0])
rep = bx_anim.staging_report(subject, drawn)
print(f"subject height in frame: median {rep['size_median']:.2f}, min {rep['size_min']:.2f}; flags: {rep['flags']}")
if len(names) > 1:
    chaser, nearer = parts(names[1]), []
    for f in drawn:
        sc.frame_set(f)
        d_sub, d_ch = depth(subject), depth(chaser)
        if in_frame(chaser) and 0 < d_ch < d_sub:  # seen, and nearer than the subject
            nearer.append((f, round(d_sub - d_ch, 2)))
    print(f"chaser nearer than the subject on {len(nearer)} drawn frames: {nearer[:8]}")
```

A swing round the subject changes the depth order as it turns. In testing, a swing that ended with the chaser well behind the subject carried the camera past it on the way: the chaser filled the foreground for three drawings, and this check named those frames. It counts only frames where the chaser is in the picture. When the shot's `clay_checks` sizes entry has `nearer: true`, those frames are expected: read the printed depths and do not move the chaser back.

## A flat clay still: `flat_still.py`

Renders one frame unlit, so the pixels are the exact base greys and colours (a colour's luma is its brightness in the skill's palette table), and writes `bx_light.value_study` (desaturated, value groups, squint) for it and for the same frame of the lit clay, when `story-shorts clay` has rendered it. Compare the two: the lit one is what Omni gets. The film's values file and the .blend are not changed.
Run: `story-shorts blender run tools/flat_still.py 03_blender/shots/S04/S04.blend -- 63`

```python
import os
import sys

import bpy
import bx_light
from story_shorts import clay_values
from story_shorts.blender_lib import scene as ss
from story_shorts.project import load_config

frame = int(sys.argv[sys.argv.index("--") + 1])
root = os.path.abspath(os.getcwd())
spec = dict(clay_values.load(os.path.join(root, clay_values.VALUES)), lighting="flat")  # a copy: the film's file stays lit
sc = bpy.context.scene
ss.setup_output(sc, load_config(root).aspect, "360p")
sc.frame_set(sc.frame_start)  # map the objects as the clay command does
ss.enable_viewport(sc)  # objects hidden in the viewport still render, so they need their rule too
missing = ss.apply_clay(sc, spec)
if missing:
    sys.exit(f"no clay rule for: {', '.join(missing)}")
shot = os.path.basename(os.path.dirname(bpy.data.filepath))  # S04
lit_dir = os.path.join(os.path.dirname(bpy.data.filepath), "clay", "frames")  # the clay command's own output, only read
out = os.path.join(root, "qc", "clay", shot, f"flat_{frame:04d}.png")  # a test render: never beside the .blend
os.makedirs(os.path.dirname(out), exist_ok=True)
sc.frame_set(frame)
sc.render.filepath = out
bpy.ops.render.render(write_still=True)
bx_light.value_study(out, out.replace(".png", "_values.png"))
lit = os.path.join(lit_dir, f"clay_{frame - sc.frame_start + 1:04d}.png")
if os.path.isfile(lit):
    bx_light.value_study(lit, os.path.join(os.path.dirname(out), f"lit_{frame:04d}_values.png"))
print(f"flat still and value studies: {out}")
```

In the value-groups panel, two elements that fall into one group will be hard to tell apart in the restyle; eyes on a dark body are the usual case.

`bx_light.value_study` weights the channels by Rec.709 (0.2126, 0.7152, 0.0722), while the clay checks and the palette's brightness use BT.601 (0.299, 0.587, 0.114), so a saturated colour reads differently in the two: red, 0.41 to the checks, reads about 0.36 in the study, and green reads 0.52 against 0.46, within 0.01 of orange there. The checks' BT.601 luma is the one that decides; read the study for its value groups, not its numbers.

## Standing on uneven ground

To put feet on a slope or a hill, cast down onto a BVH tree of the ground. `obj.evaluated_get(depsgraph).ray_cast(...)` on objects made earlier in the same script has crashed Blender.

```python
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def ground_tree(ground):
    bpy.context.view_layer.update()  # matrix_world is stale until the depsgraph runs
    bm = bmesh.new()
    bm.from_mesh(ground.data)  # the mesh without modifiers
    bm.transform(ground.matrix_world)
    tree = BVHTree.FromBMesh(bm)
    bm.free()
    return tree


def ground_z(tree, x, y):
    loc, _, _, _ = tree.ray_cast(Vector((x, y, 100.0)), Vector((0.0, 0.0, -1.0)))
    return None if loc is None else loc.z
```

## Hiding fur and hair in a shot

Hair curves objects (type `CURVES`) and the particle systems of the meshes it colours are hidden by the clay itself. Hair cards and fur shells are not, so add this to the shot script after appending. Name the card and shell meshes one by one, from the model's object list: a word match would hide set pieces too.

```python
HAIR_MESHES = {"<model>_hair_cards", "<model>_fur_shell"}  # this model's card and shell objects
for o in sc.objects:
    if o.name in HAIR_MESHES:
        o.hide_render = True  # set once, never keyed
```

Check the result on a flat still: the eyes must read, and no fuzz may sit on any outline.
