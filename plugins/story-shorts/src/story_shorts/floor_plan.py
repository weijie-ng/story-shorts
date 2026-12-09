"""Draw an exact floor plan from a JSON spec measured in centimetres.

build() returns two drawings of the same plan:
  svg   annotated vector plan for people: labels, dimensions, wall names, cameras
  image the same plan as a raster with no text at all, for use as an AI image
        reference (text in a reference image can leak into generated images)

Spec (see 02_references/locations/_template/floor-plan.json):
  room      {"width", "depth", "wall"}  interior size; x runs right, y runs down,
            origin = inside top-left corner; the top wall is the far wall
  openings  [{"wall": top|bottom|left|right, "at", "width", "kind": window|door, "label", "key",
              "swing": in|out, "hinge": left|right, "threshold": "flush"|{"height", "depth"}}]
            a door may say what its threshold is: "flush" (level with the floor on both sides, no height, no front
            face) or a raised sill {"height": cm above the floor, "depth": cm along the passage}; the annotated
            plan prints it under the label and threshold_notes() lists a door that has none.
            a door may say which way it opens: "swing" in (into the room) or out, and "hinge" left or right
            as seen from inside the room, facing the door's wall. Give both or neither. The plan draws the
            open leaf and the arc it sweeps; door_notes() lists a door that has neither.
  items     [{"kind": rect|bed|hatch|bulb|circles, "label", "key", ...}]
  guides    [{"from": [x, y], "to": [x, y], "label", "label_pos"}]  dashed lines (ridge, headroom)
  cameras   [{"label", "x", "y", "aim" (0 = toward top wall, 90 = right), "fov", "reach", "color"}]
            one per establishing/reverse view and per storyboard panel that shows the room
  marks     [{"label", "x", "y", "d", "color"}]          people standing spots
  check_text "@file.md#Heading"  every "key" must appear in that text, so the
            written layout used in prompts can't silently drift from the plan
"""
import json
import math
from html import escape

from story_shorts.project import ProjectError

MARGIN = 75  # cm of paper around the room
WALL, FLOOR, GRID, INK = "#3d3a36", "#efe3cf", "#dccbb0", "#3b332b"


class SvgCanvas:
    def __init__(self, w, h, ppc, margin=MARGIN):
        self.w, self.h, self.ppc, self.margin, self.out = w, h, ppc, margin, []

    def _style(self, fill, stroke, sw, dash, opacity):
        s = f'fill="{fill or "none"}"'
        if stroke:
            s += f' stroke="{stroke}" stroke-width="{sw}"'
        if dash:
            s += f' stroke-dasharray="{dash[0]} {dash[1]}"'
        if opacity < 1:
            s += f' fill-opacity="{opacity}"'
        return s

    def rect(self, x, y, w, h, fill=None, stroke=None, sw=0.6, dash=None, opacity=1):
        self.out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" {self._style(fill, stroke, sw, dash, opacity)}/>')

    def circle(self, cx, cy, r, fill=None, stroke=None, sw=0.6):
        self.out.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" {self._style(fill, stroke, sw, None, 1)}/>')

    def line(self, x1, y1, x2, y2, stroke, sw=0.6, dash=None):
        self.out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" {self._style(None, stroke, sw, dash, 1)}/>')

    def poly(self, pts, fill, stroke=None, sw=0.6, opacity=1):
        p = " ".join(f"{x},{y}" for x, y in pts)
        self.out.append(f'<polygon points="{p}" {self._style(fill, stroke, sw, None, opacity)}/>')

    def text(self, x, y, s, size=7, fill=INK, anchor="middle", rotate=0, bold=False):
        tr = f' transform="rotate({rotate} {x} {y})"' if rotate else ""
        wt = ' font-weight="bold"' if bold else ""
        self.out.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-family="Arial, Helvetica, sans-serif" '
            f'text-anchor="{anchor}" dominant-baseline="middle" fill="{fill}"{wt}{tr}>{escape(s)}</text>'
        )

    def render(self):
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{round(self.w * self.ppc)}" '
            f'height="{round(self.h * self.ppc)}" viewBox="0 0 {self.w} {self.h}">'
            f'<rect width="{self.w}" height="{self.h}" fill="#fbf9f4"/>'
            f'<g transform="translate({self.margin} {self.margin})">' + "".join(self.out) + "</g></svg>"
        )


class RasterCanvas:
    """Same drawing calls as SvgCanvas, rendered with Pillow. Text is skipped on purpose."""

    def __init__(self, w, h, ppc, margin=MARGIN):
        from PIL import Image, ImageColor, ImageDraw

        self.Image, self.ImageColor, self.ImageDraw = Image, ImageColor, ImageDraw
        self.ppc, self.margin = ppc, margin
        self.img = Image.new("RGBA", (round(w * ppc), round(h * ppc)), "#fbf9f4")
        self.d = ImageDraw.Draw(self.img)

    def P(self, x, y):
        return ((x + self.margin) * self.ppc, (y + self.margin) * self.ppc)

    def W(self, sw):
        return max(1, round(sw * self.ppc))

    def rect(self, x, y, w, h, fill=None, stroke=None, sw=0.6, dash=None, opacity=1):
        if dash:
            for a, b in (((x, y), (x + w, y)), ((x + w, y), (x + w, y + h)), ((x + w, y + h), (x, y + h)), ((x, y + h), (x, y))):
                self.line(*a, *b, stroke, sw, dash)
            stroke = None
        if opacity < 1:
            return self.poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], fill, stroke, sw, opacity)
        self.d.rectangle([self.P(x, y), self.P(x + w, y + h)], fill=fill, outline=stroke, width=self.W(sw) if stroke else 0)

    def circle(self, cx, cy, r, fill=None, stroke=None, sw=0.6):
        self.d.ellipse([self.P(cx - r, cy - r), self.P(cx + r, cy + r)], fill=fill, outline=stroke, width=self.W(sw) if stroke else 0)

    def line(self, x1, y1, x2, y2, stroke, sw=0.6, dash=None):
        if not dash:
            self.d.line([self.P(x1, y1), self.P(x2, y2)], fill=stroke, width=self.W(sw))
            return
        length = math.hypot(x2 - x1, y2 - y1)
        on, off = dash
        t = 0.0
        while t < length:
            e = min(t + on, length)
            self.d.line([self.P(x1 + (x2 - x1) * t / length, y1 + (y2 - y1) * t / length),
                         self.P(x1 + (x2 - x1) * e / length, y1 + (y2 - y1) * e / length)], fill=stroke, width=self.W(sw))
            t += on + off

    def poly(self, pts, fill, stroke=None, sw=0.6, opacity=1):
        overlay = self.Image.new("RGBA", self.img.size, (0, 0, 0, 0))
        r, g, b = self.ImageColor.getrgb(fill)[:3]
        self.ImageDraw.Draw(overlay).polygon([self.P(*p) for p in pts], fill=(r, g, b, round(255 * opacity)))
        self.img.alpha_composite(overlay)
        if stroke:
            self.d.line([self.P(*p) for p in pts + pts[:1]], fill=stroke, width=self.W(sw))

    def text(self, *args, **kwargs):
        pass


SWINGS, HINGES = ("in", "out"), ("left", "right")
THRESHOLD_KEYS = ("height", "depth")


def door_swing(spec, o):
    """(hinge, tip, arc) of a door opening that has "swing" and "hinge", in plan cm: the hinge point on the wall face
    (inner face for a swing in, outer face for a swing out), the tip of the leaf opened 90 degrees, and the points
    of the quarter circle the leaf sweeps from the closed leaf's end to that tip."""
    W, D = spec["room"]["width"], spec["room"]["depth"]
    T = spec["room"].get("wall", 12)
    a, w, wall, inward = o["at"], o["width"], o["wall"], o["swing"] == "in"
    # the middle of the opening on the wall's inner face, a unit step into the room, and a unit step to the
    # viewer's left when facing the wall
    middle, into, left = {
        "top": ((a, 0), (0, 1), (-1, 0)), "bottom": ((a, D), (0, -1), (1, 0)),
        "left": ((0, a), (1, 0), (0, 1)), "right": ((W, a), (-1, 0), (0, -1))}[wall]
    sign = 1 if o["hinge"] == "left" else -1
    toward_other = (-left[0] * sign, -left[1] * sign)  # from the hinge across the opening
    off = 0 if inward else T  # the outer face lies one wall thickness beyond the inner
    hinge = [middle[i] + left[i] * sign * w / 2 - into[i] * off for i in (0, 1)]
    s = (into[0] if inward else -into[0], into[1] if inward else -into[1])
    tip = (hinge[0] + s[0] * w, hinge[1] + s[1] * w)
    arc = [(hinge[0] + w * (math.cos(th) * toward_other[0] + math.sin(th) * s[0]),
            hinge[1] + w * (math.cos(th) * toward_other[1] + math.sin(th) * s[1]))
           for th in (math.pi / 2 * i / 8 for i in range(9))]
    return tuple(hinge), tip, arc


def _draw_door_swing(c, spec, o):
    hinge, tip, arc = door_swing(spec, o)
    for p, q in zip(arc, arc[1:]):
        c.line(*p, *q, "#8a7760", 0.5, dash=(2, 1.5))
    c.line(*hinge, *arc[0], INK, 0.6)  # the closed leaf
    c.line(*hinge, *tip, INK, 1.4)  # the open leaf
    c.circle(*hinge, 1.6, fill=INK)


def _door_name(o) -> str:
    return o.get("key") or o.get("label") or f"{o.get('wall', '?')} wall door"


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _check_threshold(o) -> None:
    name = _door_name(o)
    if o.get("kind", "window") != "door":
        raise ProjectError(f'floor plan: window "{name}" has a "threshold"; only doors do')
    t = o["threshold"]
    if t == "flush" and isinstance(t, str):
        return
    if isinstance(t, dict) and sorted(t) == sorted(THRESHOLD_KEYS) and all(_number(t[k]) for k in THRESHOLD_KEYS):
        return
    raise ProjectError(f'floor plan: door "{name}" has "threshold" {t!r}; use "flush" or '
                       '{"height": cm, "depth": cm} with both above 0')


def threshold_words(t) -> str:
    """The plan's words for a door's threshold: `threshold flush` or `sill 3 cm high x 12 cm deep`."""
    return "threshold flush" if t == "flush" else f"sill {t['height']:g} cm high x {t['depth']:g} cm deep"


def validate(spec) -> None:
    """A door's swing and hinge must be given together, from the allowed words, and a threshold must be "flush" or
    a height and depth above 0 (doors only). ProjectError otherwise."""
    for o in spec.get("openings", []):
        if "threshold" in o:
            _check_threshold(o)
    for o in spec.get("openings", []):
        if o.get("kind", "window") != "door" or ("swing" not in o and "hinge" not in o):
            continue
        name = _door_name(o)
        if o.get("swing") not in SWINGS or o.get("hinge") not in HINGES:
            raise ProjectError(
                f'floor plan: door "{name}" needs "swing" ({" or ".join(SWINGS)}) and "hinge" ({" or ".join(HINGES)}) '
                f'together, got swing {o.get("swing")!r}, hinge {o.get("hinge")!r}')


def door_notes(spec) -> list:
    """One line for each door that says neither which way it swings nor which side it hangs on: without them nothing
    checks that every shot of the room opens it the same way."""
    return [f'door "{_door_name(o)}" has no "swing" (in or out) and no "hinge" (left or right, seen from inside facing '
            "its wall): record both so every shot opens it the same way"
            for o in spec.get("openings", [])
            if o.get("kind", "window") == "door" and "swing" not in o and "hinge" not in o]


def threshold_notes(spec) -> list:
    """One line for each door that records no threshold: without it every shot draws the floor of the opening its own
    way. Apart from door_notes, which is about the swing."""
    return [f'door "{_door_name(o)}" has no "threshold" ("flush", or {{"height": cm, "depth": cm}}): record it so '
            "every shot draws the floor of the opening the same way"
            for o in spec.get("openings", [])
            if o.get("kind", "window") == "door" and "threshold" not in o]


def _label(c, x, y, w, h, s):
    """Fit a label inside a box, turning it sideways for tall narrow boxes."""
    long_side, rotate = (w, 0) if w >= h else (h, -90)
    size = max(3.5, min(7, 0.92 * long_side / (0.56 * max(1, len(s)))))
    c.text(x + w / 2, y + h / 2, s, size=size, rotate=rotate)


def _item(c, it, annotate):
    kind = it["kind"]
    if kind == "rect":
        c.rect(it["x"], it["y"], it["w"], it["d"], fill=it.get("fill", "#a58360"), stroke=INK, sw=0.6)
        if annotate:
            _label(c, it["x"], it["y"], it["w"], it["d"], it["label"])
    elif kind == "bed":
        x, y, w, d = it["x"], it["y"], it["w"], it["d"]
        c.rect(x, y, w, d, fill="#7a5a3c", stroke=INK, sw=0.6)
        c.rect(x + 4, y + 4, w - 8, d - 8, fill="#ece6da")
        head_top = it.get("head", "top") == "top"
        c.rect(x + 10, y + 8 if head_top else y + d - 33, w - 20, 25, fill="#ffffff", stroke="#c9c1b3", sw=0.4)
        bl = (d - 8) * 0.62
        c.rect(x + 4, y + d - 4 - bl if head_top else y + 4, w - 8, bl, fill=it.get("fill", "#2f6f73"))
        if annotate:
            _label(c, x, y + d * 0.35, w, d * 0.6, it["label"])
    elif kind == "hatch":
        x, y, w, d = it["x"], it["y"], it["w"], it["d"]
        c.rect(x, y, w, d, fill="#4a3b2c", stroke=INK, sw=0.8)
        r1, r2 = x + w * 0.22, x + w * 0.78
        c.line(r1, y + 3, r1, y + d - 3, "#c79a63", 2.2)
        c.line(r2, y + 3, r2, y + d - 3, "#c79a63", 2.2)
        for k in range(1, 5):
            yy = y + d * k / 5
            c.line(r1, yy, r2, yy, "#c79a63", 1.6)
        if annotate:
            c.text(x + w / 2, y + d + 8, it["label"], size=6.5)
    elif kind == "bulb":
        x, y, r = it["x"], it["y"], it.get("r", 5)
        c.circle(x, y, r, fill="#fff3c4", stroke=INK, sw=0.6)
        c.line(x - r * 0.7, y - r * 0.7, x + r * 0.7, y + r * 0.7, INK, 0.5)
        c.line(x - r * 0.7, y + r * 0.7, x + r * 0.7, y - r * 0.7, INK, 0.5)
        if annotate:
            c.text(x + r + 3, y, it["label"], size=6, anchor="start")
    elif kind == "circles":
        r = it["d"] / 2
        for cx, cy in it["at"]:
            c.circle(cx, cy, r, fill=it.get("fill", "#2f8f8a"), stroke=INK, sw=0.5)
        if annotate and it.get("label_at"):
            lx, ly = it["label_at"]
            c.text(lx, ly, it["label"], size=6, anchor="start")
    else:
        raise ValueError(f"Unknown item kind: {kind}")


def _draw(spec, c, annotate):
    W, D = spec["room"]["width"], spec["room"]["depth"]
    T = spec["room"].get("wall", 12)

    c.rect(0, 0, W, D, fill=FLOOR)
    for x in range(50, int(W), 50):
        c.line(x, 0, x, D, GRID, 0.5)
    for y in range(50, int(D), 50):
        c.line(0, y, W, y, GRID, 0.5)

    for g in spec.get("guides", []):
        (x1, y1), (x2, y2) = g["from"], g["to"]
        c.line(x1, y1, x2, y2, "#8a7760", 0.7, dash=(5, 3))
        if annotate and g.get("label"):
            vertical = abs(x2 - x1) < abs(y2 - y1)
            f = g.get("label_pos", 0.5)  # 0..1 along the line, to dodge furniture
            lx, ly = x1 + (x2 - x1) * f, y1 + (y2 - y1) * f
            c.text(lx + 4 if vertical else lx, ly if vertical else ly - 4,
                   g["label"], size=5, fill="#7a6750", rotate=-90 if vertical else 0)

    for it in spec.get("items", []):
        _item(c, it, annotate)

    # walls drawn last so items tuck under them
    c.rect(-T, -T, W + 2 * T, T, fill=WALL)
    c.rect(-T, D, W + 2 * T, T, fill=WALL)
    c.rect(-T, 0, T, D, fill=WALL)
    c.rect(W, 0, T, D, fill=WALL)

    for o in spec.get("openings", []):
        a, w, wall = o["at"], o["width"], o["wall"]
        if wall in ("top", "bottom"):
            y0 = -T if wall == "top" else D
            c.rect(a - w / 2, y0, w, T, fill="#fbf9f4")
            if o.get("kind", "window") == "window":
                c.line(a - w / 2, y0 + T / 2, a + w / 2, y0 + T / 2, "#5aa9d6", 1.6)
                c.line(a - w / 2, y0 + 1, a + w / 2, y0 + 1, INK, 0.5)
                c.line(a - w / 2, y0 + T - 1, a + w / 2, y0 + T - 1, INK, 0.5)
            ty = y0 - 7 if wall == "top" else y0 + T + 7
        else:
            x0 = -T if wall == "left" else W
            c.rect(x0, a - w / 2, T, w, fill="#fbf9f4")
            if o.get("kind", "window") == "window":
                c.line(x0 + T / 2, a - w / 2, x0 + T / 2, a + w / 2, "#5aa9d6", 1.6)
            ty = a
        if o.get("kind", "window") == "door" and o.get("swing") in SWINGS and o.get("hinge") in HINGES:
            _draw_door_swing(c, spec, o)
        if annotate and o.get("label"):
            if wall in ("top", "bottom"):
                c.text(a, ty, o["label"], size=6)
            else:
                c.text(x0 - 7 if wall == "left" else x0 + T + 7, ty, o["label"], size=6, rotate=-90)
        if annotate and o.get("kind", "window") == "door" and "threshold" in o:  # text only: no change to the raster
            words = threshold_words(o["threshold"])
            if wall in ("top", "bottom"):
                c.text(a, ty + 6, words, size=5)
            else:
                c.text(x0 - 13 if wall == "left" else x0 + T + 13, ty, words, size=5, rotate=-90)

    for cam in spec.get("cameras", []):
        x, y, col = cam["x"], cam["y"], cam.get("color", "#2b6cb0")
        aim, half, reach = math.radians(cam["aim"]), math.radians(cam.get("fov", 55)) / 2, cam.get("reach", 150)
        tip = lambda ang: (x + reach * math.sin(ang), y - reach * math.cos(ang))
        c.poly([(x, y), tip(aim - half), tip(aim + half)], fill=col, stroke=col, sw=0.6, opacity=0.16)
        c.circle(x, y, 5, fill=col, stroke="#ffffff", sw=1)
        if annotate:
            back = (x - 13 * math.sin(aim), y + 13 * math.cos(aim))
            c.text(back[0], back[1], cam["label"], size=6.5, fill=col, bold=True)

    for mk in spec.get("marks", []):
        c.circle(mk["x"], mk["y"], mk.get("d", 35) / 2, fill=mk.get("color", "#d9a62b"), stroke=INK, sw=0.6)
        if annotate:
            c.text(mk["x"] + mk.get("d", 35) / 2 + 3, mk["y"], mk["label"], size=6, anchor="start", bold=True)

    # scale bar: 1 m in 50 cm blocks (kept in the text-free version too)
    sy = D + T + 22
    c.rect(0, sy, 50, 5, fill=INK)
    c.rect(50, sy, 50, 5, fill="#ffffff", stroke=INK, sw=0.6)

    if annotate:
        names = spec.get("wall_names", {})
        c.text(W / 2, -T - 22, names.get("top", ""), size=7, bold=True)
        c.text(W / 2, D + T + 10, names.get("bottom", ""), size=7, bold=True)
        c.text(-T - 20, D / 2, names.get("left", ""), size=7, bold=True, rotate=-90)
        c.text(W + T + 20, D / 2, names.get("right", ""), size=7, bold=True, rotate=-90)
        c.text(0, sy + 11, "0", size=5)
        c.text(50, sy + 11, "50 cm", size=5)
        c.text(100, sy + 11, "1 m", size=5)
        # overall dimensions
        dy = D + T + 22
        c.line(W - 150, dy + 2.5, W, dy + 2.5, "#00000000", 0.1)
        c.text(W, sy + 2.5, f"Room {W / 100:.2f} m wide x {D / 100:.2f} m deep (inside)", size=6, anchor="end")
        c.text(-T, -T - 45, spec.get("title", "Floor plan"), size=11, anchor="start", bold=True)
        c.text(-T, -T - 33, "Top-down, to scale. Grid = 50 cm. Wedges = camera positions.", size=5.5, anchor="start", fill="#6b5f52")


def check(spec, resolve):
    """Keys that the written layout never mentions: the two have drifted apart."""
    ref = spec.get("check_text")
    if not ref or not resolve:
        return []
    try:
        text = resolve(ref).lower()
    except (OSError, SystemExit) as e:
        return [f"could not read {ref} ({e})"]
    keys = [o["key"] for o in spec.get("openings", []) + spec.get("items", []) if o.get("key")]
    return [k for k in keys if k.lower() not in text]


def build(spec_path, resolve=None, ppc=4):
    """-> (svg_text, PIL image, list of layout-check warnings)"""
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    validate(spec)
    W, D = spec["room"]["width"], spec["room"]["depth"]
    # paper for a door that opens outward: its leaf and arc reach one door width beyond the wall
    margin = max([MARGIN] + [math.ceil(o["width"] + spec["room"].get("wall", 12) + 6) for o in spec.get("openings", [])
                             if o.get("kind", "window") == "door" and o.get("swing") == "out"])
    size = (W + 2 * margin, D + 2 * margin)
    svg = SvgCanvas(*size, ppc, margin)
    _draw(spec, svg, annotate=True)
    raster = RasterCanvas(*size, ppc, margin)
    _draw(spec, raster, annotate=False)
    return svg.render(), raster.img.convert("RGB"), check(spec, resolve)
