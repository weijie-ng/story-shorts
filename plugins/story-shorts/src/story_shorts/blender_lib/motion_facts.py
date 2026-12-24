"""Raw per-frame facts of a driver shot's motion, for the motion checks. Imports bpy: use from Blender only.

Nothing is judged here: render_driver.py writes what `collect` returns to driver/measure.json, and the checks run in
plain Python from that file. Every frame is sampled (no rendering, only scene.frame_set). Lengths are metres, z is up,
screen positions are fractions of the frame with x from the left and y from the top.

measure.json, schema 1:

    {"schema": 1, "shot", "scene_fingerprint",             (the last two are added by render_driver.py)
     "fps": 24, "frame_count": N, "frame_start": scene frame of local frame 1, "units": "m",
     "entities": {name: {"kind": "character"|"prop"|"mover"|"static",
                         "person": bool (characters), "locked": bool (props), "ground": bool (static),
                         "parts": [object names], "contact_parts": [object names] (characters),
                         "box": [x0, y0, z0, x1, y1, z1] on local frame 1 (absent when not rendered then)}},
     "frames": [{"f": local frame (1-based),
                 "camera": {"loc": [x, y, z], "forward": [x, y, z], "lens": mm},
                 "chars": {name: C}, "props": {name: P}, "movers": {name: M},
                 "pairs": [[a, b, d], ...]}]}

An entity that does not render on a frame, or is scaled to nothing, is absent from that frame's maps and pairs.

C: "com" [x, y, z] volume-weighted centre of mass of its parts; "low_z" its lowest point; "gap" the smallest height of
   its lowest points over the surface under them (positive: nothing of it touches anything below, negative: sunk in;
   null: nothing under it); "parts" {contact part: {"sole_z", "gap" (as above, for this part), "carrier" the object
   under its sole (or null), "place" [x, y] of the sole's centre in the carrier's frame, scale left out}};
   "body_gap" as "gap", for the parts that are not contact parts (a body at 0 lies or leans on something);
   "held_by" the character its root is parented or constrained to, who carries it, or null;
   "in_hands" the character with a left and a right hand or arm within HOLD_GAP_M of it, or null;
   "hull" [[x, y], ...] the convex hull of the soles of the parts within PLANTED_M of their support;
   "head" null, or what clay_measure.head_view says ({"centre", "lens_deg", "yaw_deg", "source"}) with
   "on_screen" bool, "screen" [x, y] and "hidden_by" (name of what stands between the lens and the head, or null).
P: "com", "low_z", "gap", "in_hands" (as above); "loc" and "rot" (quaternion w, x, y, z) of its root; "tilt_deg" angle between the
   root's local z and world z; "parent" what holds it on this frame (a parent, or the target of a child-of or copy
   constraint; for a library prop, what holds its stand-in), or null; "held_by" the entity that object belongs to,
   or null (an empty that only carries the prop itself holds nothing).
M (a set piece that moves, such as a door): "loc", "rot"; "angle_deg" and "shift_m" its turn and travel since frame 1;
   "clearance" {static set piece that is not ground: nearest surface distance, m}; "screen_gap" {the same: distance
   between the two silhouettes' convex hulls on screen, as a fraction of the frame's width; 0 when they overlap;
   only where both show in the frame}.
pairs: every two bodies (at least one of them moving) within NEAR_M of each other: `d` is the distance between their
   surfaces, negative by the penetration depth when a vertex of one is inside the other (closed meshes; an open one has no
inside, so only its surface is measured).
"""
import functools
import math
import re

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from story_shorts import clay_geometry
from story_shorts.blender_lib import clay_measure
from story_shorts.media import FPS

SCHEMA = 1
STAND_IN = ".standin"  # the end of a hidden stand-in's name, whose library prop follows it (driver_scene)
_HOLDING = ("CHILD_OF", "COPY_LOCATION", "COPY_TRANSFORMS")  # constraints that carry an object along
NEAR_M = 0.05  # pairs further apart than this are not listed
PLANTED_M = 0.012  # a contact part this close to its support carries weight (the hull)
HOLD_GAP_M = 0.03  # a left and a right hand or arm this close to a thing hold it: a blocking's mittens rarely touch
_ARM = re.compile(r"(^|_)(upperarm|forearm|arm|hand|paw)_(?P<side>[lr])($|[_.])", re.IGNORECASE)
SOLE_BAND_M = 0.006  # a sole is the vertices within this of the part's lowest point
LOW_BAND_M = 0.02  # an entity's lowest points, for its gap
RAY_RISE_M, RAY_REACH_M = 0.02, 0.25  # as clay_measure: a ray down starts at the part's top, kept in this range
MAX_POINTS = 300  # vertices tested per object for penetration and nearness, evenly spaced
MAX_SUPPORT_POINTS = 24  # rays cast down per part or entity
_SLACK_M = 0.001  # more than the BVH's single precision can be out by
_RIGID_PARENTING = ("OBJECT", "BONE", "VERTEX", "VERTEX_3")  # the other parent types bend the child
_RAYS = [Vector(v).normalized() for v in ((0.0013, 0.0027, 1.0), (1.0, 0.0017, 0.0023), (0.0019, -1.0, 0.0031))]


def _r(v, n=4):
    return round(float(v), n)


def _vec(v, n=4) -> list:
    return [_r(c, n) for c in v]


def _spread(points, n: int):
    return points if len(points) <= n else points[np.linspace(0, len(points) - 1, n).astype(int)]


def _mesh(o, depsgraph) -> tuple:
    """(vertex coordinates, triangle corners, world matrix) of `o` as it is evaluated now."""
    ev = o.evaluated_get(depsgraph)
    mesh = ev.to_mesh()
    try:
        co = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", co)
        mesh.calc_loop_triangles()
        tri = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
        mesh.loop_triangles.foreach_get("vertices", tri)
    finally:
        ev.to_mesh_clear()
    return co, tri, np.array(ev.matrix_world, dtype=float)


class Body:
    """One object in one place and shape: world vertices (metres), triangles and a BVH."""

    def __init__(self, name: str, co, tri, m, scale: float):
        self.name = name
        self.verts = (co.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]) * scale
        self.tris = tri.reshape(-1, 3)
        if not len(self.tris):
            return
        self.lo, self.hi = self.verts.min(axis=0), self.verts.max(axis=0)
        self.low, self.high = self.lo.tolist(), self.hi.tolist()  # plain floats: the box tests run by the million
        self.points = _spread(self.verts, MAX_POINTS)
        self.tree = BVHTree.FromPolygons(self.verts.tolist(), self.tris.tolist())

    @functools.cached_property
    def volume(self) -> tuple:
        """(volume, centre of mass) of a closed mesh by signed tetrahedra; a flat or open one falls back to its box."""
        mid = (self.lo + self.hi) / 2
        a, b, c = (self.verts[self.tris[:, i]] - mid for i in range(3))
        signed = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6
        total = signed.sum()
        box = float(np.prod(self.hi - self.lo))
        if not 0 < abs(total) <= box or abs(total) < 0.05 * box:  # a sheet has no volume and, lying flat, no box
            return box, mid
        return float(abs(total)), mid + ((a + b + c) / 4 * signed[:, None]).sum(axis=0) / total

    @functools.cached_property
    def closed(self) -> bool:
        """True when every edge is shared by an even number of triangles, so that "inside" means something: not of a
        sheet, a room with a side left open or a bowl with no wall thickness. Vertices at one place count as one, for
        an imported mesh splits them along its seams."""
        _places, same = np.unique(np.round(self.verts, 5), axis=0, return_inverse=True)
        corners = same.reshape(-1)[self.tris]
        edges = np.sort(np.vstack([corners[:, [0, 1]], corners[:, [1, 2]], corners[:, [2, 0]]]), axis=1)
        _edge, uses = np.unique(edges[edges[:, 0] != edges[:, 1]], axis=0, return_counts=True)
        return not (uses % 2).any()

    def inside(self, p: Vector) -> bool:
        """Parity of the surfaces a ray from `p` crosses, two of three rays agreeing; winding does not matter."""
        votes = 0
        for n, d in enumerate(_RAYS):
            if n == 2 and votes != 1:  # two that agree have decided it
                break
            hits, origin = 0, p
            while hits < 64:
                loc, _n, _i, _d = self.tree.ray_cast(origin, d)
                if loc is None:
                    break
                hits, origin = hits + 1, loc + d * 1e-5
            votes += hits % 2
        return votes >= 2


def _rigid(o) -> bool:
    """True when only a change of `o`'s place can change its mesh in the world: nothing bends or rebuilds it."""
    return (o.type == "MESH" and not o.modifiers and o.data.shape_keys is None and o.data.animation_data is None
            and o.parent_type in _RIGID_PARENTING)


def bodies(objects, depsgraph, scale: float, built: dict, still: bool = False) -> list:
    """The Body of each object that renders now, has faces and is not put away by a scale of nothing, which leaves all
    its vertices at one point. `built` keeps each object's body and what it was built from, so one that has not changed
    is not built again. A `still` set piece is known by its place alone, and its mesh is not even read again."""
    out = []
    for o in objects:
        if o.hide_render or o.type not in ("MESH", "CURVE", "SURFACE", "FONT", "META"):
            continue
        was, body, mesh = built.get(o.name, (None, None, None))
        place = tuple(v for row in o.matrix_world for v in row) if still else None
        if not (still and body and was == place):
            if mesh and _rigid(o):  # the mesh is the one already read: only the place can be new
                mesh = (*mesh[:2], np.array(o.evaluated_get(depsgraph).matrix_world, dtype=float))
            else:
                mesh = _mesh(o, depsgraph)
            made_from = place if still else tuple(a.tobytes() for a in mesh)  # an armature or a shape key moves no matrix
            if body is None or was != made_from:
                body = Body(o.name, *mesh, scale)
                built[o.name] = (made_from, body, mesh)
        if len(body.tris) and np.any(body.hi - body.lo > 1e-6):
            out.append(body)
    return out


def support(point, others, top: float) -> tuple:
    """(height, body) of the highest surface under `point` among `others`; a ray straight down from `top`, kept
    between RAY_RISE_M and RAY_REACH_M above the point, so a sole sunk into a floor still finds its top."""
    rise = min(max(top - point[2], RAY_RISE_M), RAY_REACH_M)
    origin = Vector((point[0], point[1], point[2] + rise))
    best, who = None, None
    for b in others:
        if not (b.low[0] <= point[0] <= b.high[0] and b.low[1] <= point[1] <= b.high[1] and b.low[2] <= origin.z):
            continue
        loc, _n, _i, _d = b.tree.ray_cast(origin, Vector((0, 0, -1)))
        if loc is not None and (best is None or loc.z > best):
            best, who = loc.z, b
    return best, who


def _gap(points, others, top: float) -> "float | None":
    """The smallest height of `points` over the surface under each; None when nothing is under any of them."""
    gaps = [p[2] - z for p in _spread(points, MAX_SUPPORT_POINTS).tolist()
            for z, _b in [support(p, others, top)] if z is not None]
    return _r(min(gaps)) if gaps else None


def _band(verts, depth: float):
    return verts[verts[:, 2] <= verts[:, 2].min() + depth]


def _near_box(a, b, margin: float) -> bool:
    return (a.low[0] - margin <= b.high[0] and b.low[0] - margin <= a.high[0]
            and a.low[1] - margin <= b.high[1] and b.low[1] - margin <= a.high[1]
            and a.low[2] - margin <= b.high[2] and b.low[2] - margin <= a.high[2])


def distance(a: list, b: list, limit: float = NEAR_M) -> "float | None":
    """The distance between two groups of bodies, negative by the depth when a vertex of one is inside the other;
    None when they are `limit` or more apart."""
    best, depth = limit, 0.0
    for src_group, dst_group in ((a, b), (b, a)):
        for dst in dst_group:
            for src in src_group:
                if not _near_box(src, dst, limit):
                    continue
                off = np.maximum(dst.lo - src.points, src.points - dst.hi).max(axis=1)  # outside its box by this
                near = np.flatnonzero(off < limit)
                near = near[np.argsort(off[near], kind="stable")]
                for q, out in zip(src.points[near].tolist(), off[near].tolist()):
                    if out > max(best, 0.0) + _SLACK_M:
                        break  # its surface is inside its box: no point from here on is nearer than what was found
                    p, within = Vector(q), out < 0

                    loc, _n, _i, d = dst.tree.find_nearest(p, max(best, 0.0) if depth == 0.0 else limit + 1.0)
                    if within and dst.closed and dst.inside(p):
                        if loc is None:
                            loc, _n, _i, d = dst.tree.find_nearest(p)
                        depth = max(depth, d)
                        best = 0.0  # in it, or a hair inside the surface it touches: they are in contact
                    elif loc is not None:
                        best = min(best, d)
    if depth > 0.0005:
        return -depth
    return best if best < limit else None


def _hull(points) -> list:
    """Convex hull of (x, y) points, counter-clockwise (monotone chain)."""
    pts = sorted(set((round(float(x), 4), round(float(y), 4)) for x, y in points))
    if len(pts) <= 2:
        return [list(p) for p in pts]

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]

    return [list(p) for p in half(pts) + half(reversed(pts))]


def _poly_gap(a: list, b: list) -> float:
    """The distance between two convex polygons; 0 when they overlap."""
    a, b = np.array(a, dtype=float), np.array(b, dtype=float)

    def separated(p, q):
        for i in range(len(p)):
            edge = p[(i + 1) % len(p)] - p[i]
            axis = np.array([-edge[1], edge[0]])
            u, v = p @ axis, q @ axis
            if u.max() < v.min() or v.max() < u.min():
                return True
        return False

    if not (separated(a, b) or separated(b, a)):
        return 0.0
    best = math.inf
    for p, q in ((a, b), (b, a)):
        for i in range(len(q)):
            s, e = q[i], q[(i + 1) % len(q)]
            d = e - s
            t = np.clip((p - s) @ d / max(d @ d, 1e-12), 0, 1)
            best = min(best, float(np.linalg.norm(p - (s + t[:, None] * d), axis=1).min()))
    return best


class Facts:
    """Collects the facts of one shot. `characters`, `props`, `movers` are {name: [objects]}, `statics` the still
    set objects, `people` the character names that are people, `locked` the library's prop names, `ground` the names
    of the static objects that are floors."""

    def __init__(self, scene, characters: dict, props: dict, movers: dict, statics: list, *, people=(), locked=(),
                 ground=()):
        self.scene = scene
        self.scale = float(scene.unit_settings.scale_length) or 1.0
        self.groups = {"character": characters, "prop": props, "mover": movers}
        self.statics = statics
        self.ground = set(ground)
        self.rows: list = []
        self.first: dict = {}  # mover -> (location, rotation) on frame 1
        self.built: dict = {}  # object -> what its Body was built from, the Body and the mesh read for it
        self.gaps: tuple = ({}, {})  # distances between groups of bodies: of the frame before, and of this one
        self.entities: dict = {}
        for kind, group in self.groups.items():
            for name, objects in group.items():
                entry = {"kind": kind, "parts": [o.name for o in objects]}
                if kind == "character":
                    entry["person"] = name in people
                    entry["contact_parts"] = [o.name for o in objects if clay_geometry.is_contact(o.name, name)]
                if kind == "prop":
                    entry["locked"] = name in locked
                self.entities[name] = entry
        for o in statics:
            self.entities.setdefault(o.name, {"kind": "static", "parts": [o.name], "ground": o.name in self.ground})
        self.owner = {o.name: name for group in self.groups.values() for name, objs in group.items() for o in objs}
        self.owner.update({o.name: o.name for o in statics})

    # ------------------------------------------------------------ one frame

    def sample(self, local: int) -> None:
        """Measure the current frame (scene.frame_set and the depsgraph are already up to date)."""
        dg = bpy.context.evaluated_depsgraph_get()
        self.gaps = (self.gaps[1], {})
        parts = {name: bodies(objs, dg, self.scale, self.built)
                 for group in self.groups.values() for name, objs in group.items()}
        parts = {name: b for name, b in parts.items() if b}
        still = {b.name: [b] for b in bodies(self.statics, dg, self.scale, self.built, still=True)}
        everything = {**still, **parts}
        if local == 1:
            for name, group in everything.items():
                lo, hi = np.min([b.lo for b in group], axis=0), np.max([b.hi for b in group], axis=0)
                self.entities[name]["box"] = _vec(np.r_[lo, hi])
        cam = self.scene.camera.evaluated_get(dg)
        row = {"f": local, "camera": {"loc": _vec(cam.matrix_world.translation * self.scale),
                                      "forward": _vec(cam.matrix_world.to_3x3() @ Vector((0, 0, -1))),
                                      "lens": _r(cam.data.lens, 2)},
               "chars": {}, "props": {}, "movers": {}, "pairs": []}
        arms: dict = {}  # character -> (its left hand and arm bodies, its right ones)
        for name in self.groups["character"]:
            sides = {"l": [], "r": []}
            for b in parts.get(name, ()):
                if found := _ARM.search(b.name):
                    sides[found["side"].lower()].append(b)
            if sides["l"] and sides["r"]:
                arms[name] = (sides["l"], sides["r"])
        for kind, group in self.groups.items():
            for name, objects in group.items():
                if name not in parts:
                    continue
                others = [b for other, bs in everything.items() if other != name for b in bs]
                if kind != "mover":
                    holding = self._in_hands(name, parts[name], arms)
                if kind == "character":
                    row["chars"][name] = self._character(name, objects, parts[name], others, dg, cam)
                    row["chars"][name]["in_hands"] = holding
                elif kind == "prop":
                    row["props"][name] = self._prop(name, objects, parts[name], others, dg)
                    row["props"][name]["in_hands"] = holding
                else:
                    row["movers"][name] = self._mover(name, objects, parts[name], still, dg)
        names = list(everything)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if a in still and b in still:
                    continue
                d = self._distance(everything[a], everything[b])
                if d is not None:
                    row["pairs"].append([a, b, _r(d)])
        self.rows.append(row)

    def _distance(self, a: list, b: list, limit: float = NEAR_M) -> "float | None":
        """`distance`, worked out once while neither group has changed: a Body stays itself until then."""
        key = (tuple(a), tuple(b), limit)
        before, now = self.gaps
        now[key] = before[key] if key in before else distance(a, b, limit)
        return now[key]

    def _in_hands(self, name: str, group: list, arms: dict) -> "str | None":
        """The other character with both a left and a right hand or arm within HOLD_GAP_M of `group`, or None."""
        return next((who for who, sides in arms.items() if who != name
                     and all(self._distance(group, side, limit=HOLD_GAP_M) is not None for side in sides)), None)

    def _common(self, group: list, others: list) -> dict:
        volumes = [b.volume for b in group]
        if not sum(v for v, _c in volumes):
            volumes = [(1.0, c) for _v, c in volumes]  # nothing but sheets: their middles count alike
        total = sum(v for v, _c in volumes)
        low = np.vstack([_band(b.verts, LOW_BAND_M) for b in group])
        low = _band(low, LOW_BAND_M)
        return {"com": _vec(sum(v * c for v, c in volumes) / total), "low_z": _r(low[:, 2].min()),
                "gap": _gap(low, others, max(b.hi[2] for b in group))}

    def _character(self, name, objects, group, others, dg, cam) -> dict:
        out = self._common(group, others)
        feet, soles = {}, []
        for b in group:
            if not clay_geometry.is_contact(b.name, name):
                continue
            sole = _band(b.verts, SOLE_BAND_M)
            zmin = sole[:, 2].min()
            gap = _gap(sole, others, b.hi[2])
            centre = (sole[:, 0].mean(), sole[:, 1].mean(), zmin)
            _z, under = support(centre, others, b.hi[2])
            carrier, place = None, None
            if under is not None:
                o = bpy.data.objects.get(under.name)
                loc, rot, _s = o.evaluated_get(dg).matrix_world.decompose()
                q = rot.inverted() @ (Vector(centre) - loc * self.scale)
                carrier, place = under.name, _vec(q[:2])
            feet[b.name] = {"sole_z": _r(zmin), "gap": gap, "carrier": carrier, "place": place}
            if gap is not None and gap <= PLANTED_M:
                soles.extend(sole[:, :2])
        rest = [b for b in group if b.name not in feet]
        low = np.vstack([_band(b.verts, LOW_BAND_M) for b in rest]) if rest else None
        out["body_gap"] = None if low is None else _gap(_band(low, LOW_BAND_M), others, max(b.hi[2] for b in rest))
        out["parts"], out["hull"] = feet, _hull(soles)
        carrier = self._entity(self._holder(self._root(objects, dg)[0], dg), name)
        out["held_by"] = carrier if carrier in self.groups["character"] else None  # furniture carries nobody
        out["head"] = self._head(name, objects, group, others, dg, cam)
        return out

    def _head(self, name, objects, group, others, dg, cam) -> "dict | None":
        head = clay_measure.head_part(objects, name, "head")
        body = next((b for b in group if head is not None and b.name == head.name), None)
        if body is None:
            return None
        centre = Vector(body.verts.mean(axis=0))
        lens = cam.matrix_world.translation * self.scale
        seen = clay_measure.head_view(objects, name, centre, lens, dg, self.scale)
        if seen is None:
            return None
        p = world_to_camera_view(self.scene, self.scene.camera, centre / self.scale)
        hidden_by, nearest = None, (lens - centre).length - 0.02
        for b in others:
            hit, _n, _i, d = b.tree.ray_cast(lens, (centre - lens).normalized(), nearest)
            if hit is not None:
                hidden_by, nearest = b.name, d
        return {**seen, "on_screen": bool(p.z > 0 and 0 <= p.x <= 1 and 0 <= p.y <= 1),
                "screen": [_r(p.x), _r(1 - p.y)], "hidden_by": hidden_by}

    def _root(self, objects, dg):
        root = next((o for o in objects if o.parent not in objects), objects[0])
        loc, rot, _s = root.evaluated_get(dg).matrix_world.decompose()
        return root, loc * self.scale, rot

    def _holder(self, root, dg) -> "str | None":
        """What a prop hangs from on this frame. A library prop copies its stand-in, so the stand-in is asked."""
        followed = next((c.target for c in root.constraints if c.type == "COPY_LOCATION" and c.target), None)
        if followed is not None and followed.name.endswith(STAND_IN):
            root = followed
        if root.parent is not None:
            return root.parent.name
        return next((c.target.name for c in root.evaluated_get(dg).constraints
                     if c.type in _HOLDING and c.target is not None and c.influence > 0.5 and not c.mute), None)

    def _entity(self, holder: "str | None", me: str) -> "str | None":
        """The entity that the object `holder`, or the nearest parent of it that belongs to one, is part of."""
        o = None if holder is None else bpy.data.objects.get(holder)
        while o is not None:
            owner = self.owner.get(o.name)
            if owner is not None and owner != me:
                return owner
            o = o.parent
        return None

    def _prop(self, name, objects, group, others, dg) -> dict:
        out = self._common(group, others)
        root, loc, rot = self._root(objects, dg)
        up = rot @ Vector((0, 0, 1))
        holder = self._holder(root, dg)
        out.update(loc=_vec(loc), rot=_vec(rot, 5), tilt_deg=_r(math.degrees(up.angle(Vector((0, 0, 1)))), 2),
                   parent=holder, held_by=self._entity(holder, name))
        return out

    def _screen_hull(self, group: list) -> list:
        pts = np.vstack([b.points for b in group]) / self.scale
        seen = [world_to_camera_view(self.scene, self.scene.camera, Vector(p)) for p in pts]
        aspect = self.scene.render.resolution_y / self.scene.render.resolution_x  # both axes in frame widths
        return _hull([(p.x, (1 - p.y) * aspect) for p in seen if p.z > 0])

    def _in_frame(self, hull: list) -> bool:
        aspect = self.scene.render.resolution_y / self.scene.render.resolution_x
        xs, ys = [p[0] for p in hull], [p[1] for p in hull]
        return min(xs) < 1 and max(xs) > 0 and min(ys) < aspect and max(ys) > 0

    def _mover(self, name, objects, group, still, dg) -> dict:
        _root, loc, rot = self._root(objects, dg)
        loc0, rot0 = self.first.setdefault(name, (loc.copy(), rot.copy()))
        turn = rot0.rotation_difference(rot).angle
        out = {"loc": _vec(loc), "rot": _vec(rot, 5), "angle_deg": _r(math.degrees(min(turn, 2 * math.pi - turn)), 2),
               "shift_m": _r((loc - loc0).length), "clearance": {}, "screen_gap": {}}
        mine = self._screen_hull(group)
        for other, bs in still.items():
            if other in self.ground:
                continue
            d = self._distance(group, bs, limit=10.0)
            if d is not None:
                out["clearance"][other] = _r(d)
            theirs = self._screen_hull(bs)
            if len(mine) >= 3 and len(theirs) >= 3 and self._in_frame(mine) and self._in_frame(theirs):
                out["screen_gap"][other] = _r(_poly_gap(mine, theirs))
        return out

    # ------------------------------------------------------------ the file

    def finish(self) -> dict:
        return {"schema": SCHEMA, "fps": FPS, "frame_count": len(self.rows), "frame_start": self.scene.frame_start,
                "units": "m", "entities": self.entities, "frames": self.rows}
