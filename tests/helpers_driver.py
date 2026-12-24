"""A tiny film for the driver tests: a location blockout, a shot blocking with a character, a prop and a door, built
in headless Blender from generic names."""
import json

from story_shorts import blender as bl

# A box with its origin at (x, y, z), standing on it; outward faces.
COMMON = """
import json, math, os, sys
import bpy
from mathutils import Vector
OUT = sys.argv[sys.argv.index('--') + 1]
def clear():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for c in list(bpy.data.collections):
        bpy.data.collections.remove(c)
def box(name, w, d, h, x=0.0, y=0.0, z=0.0, coll=None, parent=None):
    hw, hd = w / 2, d / 2
    v = [(-hw, -hd, 0), (hw, -hd, 0), (hw, hd, 0), (-hw, hd, 0), (-hw, -hd, h), (hw, -hd, h), (hw, hd, h), (-hw, hd, h)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(v, [], f)
    o = bpy.data.objects.new(name, me)
    o.location = (x, y, z)
    (coll or bpy.context.scene.collection).objects.link(o)
    if parent is not None:
        bpy.context.view_layer.update()
        o.parent = parent
        o.matrix_parent_inverse = parent.matrix_world.inverted()
    return o
def collection(name):
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c
def save(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=path)
"""

LOCATION = COMMON + """
clear()
s = collection("SET_room")
box("set_room_floor", 4.0, 4.0, 0.1, z=-0.1, coll=s)
wall = box("set_room_wall_far", 4.0, 0.1, 2.4, y=2.0, coll=s)
cutter = box("cut_room_top_0", 0.5, 0.4, 0.6, x=0.5, y=2.0, z=1.2, coll=s)  # a window, as build_set cuts it
cutter.hide_render, cutter.display_type = True, "WIRE"
opening = wall.modifiers.new("opening", "BOOLEAN")
opening.operation, opening.object = "DIFFERENCE", cutter
box("set_room_wall_left", 0.1, 4.0, 2.4, x=-2.0, coll=s)
box("set_room_table", 0.6, 0.5, 0.5, x=1.0, y=1.0, coll=s)
box("set_room_door", 0.05, 0.6, 1.5, x=-1.4, y=0.8, coll=s)
cam = bpy.data.objects.new("C1", bpy.data.cameras.new("C1"))
s.objects.link(cam)
save(f"{OUT}/03_blender/locations/room.blend")
"""

# Six frames drawn on twos (keys on 1, 3, 5, held): the character walks in x, the door swings, the cup rests.
# `EXTRA` is added by a test before the shot is saved.
SHOT = COMMON + """
from story_shorts.blender_lib import scene as clay_scene
clear()
sc = bpy.context.scene
room = clay_scene.append_collection(f"{OUT}/03_blender/locations/room.blend", "SET_room")
for o in list(room.objects):
    if o.type == "CAMERA":
        bpy.data.objects.remove(o)
mira = collection("mira")
root = bpy.data.objects.new("mira_root", None)
mira.objects.link(root)
body = box("mira_body", 0.3, 0.2, 0.55, z=0.1, coll=mira, parent=root)
for side, x in (("L", 0.08), ("R", -0.08)):
    box(f"mira_foot_{side}", 0.1, 0.16, 0.1, x=x, coll=mira, parent=root)
head = box("mira_head", 0.24, 0.2, 0.22, z=0.66, coll=mira, parent=root)
for side, x in (("L", 0.05), ("R", -0.05)):
    box(f"mira_eye_{side}", 0.03, 0.02, 0.03, x=x, y=-0.11, z=0.77, coll=mira, parent=head)
cup = box("cup", 0.14, 0.14, 0.18, x=0.45, y=-0.2)
for frame, x in ((1, -0.6), (3, -0.4), (5, -0.2)):
    root.location.x = x
    root.keyframe_insert("location", frame=frame)
door = bpy.data.objects["set_room_door"]
for frame, turn in ((1, 0.0), (3, 20.0), (5, 40.0)):
    door.rotation_euler.z = math.radians(turn)
    door.keyframe_insert("rotation_euler", frame=frame)
for o in (root, door):
    for layer in o.animation_data.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fc in bag.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = "CONSTANT"
cam = bpy.data.objects.new("shot_cam", bpy.data.cameras.new("shot_cam"))
sc.collection.objects.link(cam)
cam.data.lens = 35
cam.location = (0.0, -2.6, 1.0)
cam.rotation_euler = (math.radians(83), 0.0, 0.0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 6
# EXTRA
save(f"{OUT}/03_blender/shots/S01/S01.blend")
"""


def run_in_blender(tmp, text: str, root, blend=None) -> None:
    """Run a script in headless Blender with the film folder as its argument."""
    script = tmp / "make.py"
    script.write_text(text, encoding="utf-8")
    assert bl.run_blender(None, script, blend, [str(root.resolve())]) == 0


# The toy character faces the lens and slides instead of stepping. Both are real faults the motion checks flag, so a
# test about something else declares them as meant.
MEANT = {"to_camera": ["mira"],
         "motion_checks": {"skip": [{"check": "slide", "reason": "the stand-in has no walk cycle"}]}}


def make_film(tmp, extra: str = "", **shot):
    """A film with one driver shot, S01 (`shot` adds keys to its row), and its location blockout; no library yet."""
    from story_shorts.init import init_project

    root = tmp / "film"
    init_project(root, title="Test Film")
    mira = root / "02_references" / "characters" / "mira"
    mira.mkdir(parents=True)
    (mira / "character.md").write_text("# Character: Mira\n\n- **Type:** animated character\n", encoding="utf-8")
    from PIL import Image

    Image.new("RGB", (8, 8), (200, 40, 40)).save(mira / "character-sheet.png")
    spec = {"shots": [{"id": "S01", "route": "driver", "dur": "0.25", "characters": ["mira"],
                       "state_in": {"light": "night"}, **shot}]}
    (root / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    (root / "03_blender" / "clay-values.json").write_text(json.dumps(
        {"background": 0.85, "rules": [{"match": "mira*", "role": "hero", "colour": "red"},
                                       {"match": "cup", "role": "prop", "grey": 0.4},
                                       {"match": "set_*", "role": "set", "grey": 0.6}]}), encoding="utf-8")
    run_in_blender(tmp, LOCATION, root)
    run_in_blender(tmp, SHOT.replace("# EXTRA", extra), root)
    return root
