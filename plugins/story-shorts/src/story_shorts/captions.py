"""Caption phrases, their timing and the caption renderer used by `story-shorts export`.

phrases(text, max_words=5)                a line of narration as phrases of at most max_words words
timed(phrases, start_s, dur_s)            (start_s, end_s, phrase), spread over the line by character count
overrides(root)                           01_story/captions.json: per line, hide it or move and retime its phrases
cues(phrases, at_s, dur_s, spoken, over)  the Cues of one line: each phrase from when it is spoken, with overrides
safe_band(aspect, letterbox)              (top, bottom) as fractions of the frame height: where captions may sit
render_caption(text, w, h, aspect, lb)    an RGBA image the size of the frame: cream serif, soft shadow

Font: the first usable serif from STORY_SHORTS_CAPTION_FONT (a path), then the standard serif families that ship
with Windows, macOS and common Linux distributions, then the scalable font bundled inside Pillow itself (a sans),
which exists on every platform, so captions never fail for want of a font.
"""
import json
import os
import re
from pathlib import Path
from typing import NamedTuple

from story_shorts import folders
from story_shorts.project import ProjectError

OVERRIDES = f"{folders.STORY}/captions.json"
LINE_KEYS = ("hide", "text_sha1", "phrases")
PHRASE_KEYS = ("i", "dx", "dy", "start_s", "end_s", "hide")

SENTENCE_END = re.compile(r"[.!?…:;,]+[\"')]*$")
CREAM = (255, 244, 214)
SHADOW = (25, 16, 8)
OUTLINE = (70, 45, 25)
_WIN = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
SERIF_FONTS = [
    os.environ.get("STORY_SHORTS_CAPTION_FONT", ""),
    str(_WIN / "georgia.ttf"), str(_WIN / "times.ttf"), str(_WIN / "cambria.ttc"),
    "/System/Library/Fonts/Supplemental/Georgia.ttf", "/Library/Fonts/Georgia.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", "/usr/share/fonts/dejavu/DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
]


def phrases(text: str, max_words: int = 5) -> list[str]:
    """Split a line into phrases of at most max_words words, breaking at punctuation where it can.
    The phrases joined by single spaces equal the text (whitespace normalised)."""
    words = text.split()
    if not words:
        return []
    clauses, cur = [], []
    for w in words:
        cur.append(w)
        if SENTENCE_END.search(w):
            clauses.append(cur)
            cur = []
    if cur:
        clauses.append(cur)
    chunks = []
    for c in clauses:  # a clause longer than max_words is split into near-equal parts
        parts = -(-len(c) // max_words)
        size = -(-len(c) // parts)
        chunks += [c[i:i + size] for i in range(0, len(c), size)]
    out, cur = [], []
    for c in chunks:  # short neighbours share a phrase while they fit
        if cur and len(cur) + len(c) <= max_words and not cur[-1].endswith((".", "!", "?", "…")):
            cur += c
        else:
            if cur:
                out.append(cur)
            cur = list(c)
    if cur:
        out.append(cur)
    return [" ".join(p) for p in out]


def timed(phrase_list, start_s: float, dur_s: float) -> list[tuple[float, float, str]]:
    """(start_s, end_s, phrase) for each phrase, proportional to its character count, with no gaps or
    overlaps: the first starts at start_s and the last ends at start_s + dur_s."""
    if not phrase_list:
        return []
    total = sum(len(p) for p in phrase_list)
    out, t, acc = [], start_s, 0
    for i, p in enumerate(phrase_list):
        acc += len(p)
        end = start_s + dur_s if i == len(phrase_list) - 1 else start_s + dur_s * acc / total
        out.append((t, end, p))
        t = end
    return out


class Cue(NamedTuple):
    """One caption on screen: from start to end (seconds of the film), moved by dx, dy (fractions of the frame)."""
    start: float
    end: float
    text: str
    dx: float = 0.0
    dy: float = 0.0


def _within(value, low: float, high: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


def _phrase_ok(p) -> bool:
    return (isinstance(p, dict) and set(p) <= set(PHRASE_KEYS)
            and isinstance(p.get("i"), int) and not isinstance(p.get("i"), bool) and p["i"] >= 0
            and all(_within(p[k], -1, 1) for k in ("dx", "dy") if k in p)
            and all(_within(p[k], 0, 3600) for k in ("start_s", "end_s") if k in p)
            and isinstance(p.get("hide", False), bool))


def overrides(root) -> dict:
    """01_story/captions.json as {line id: {"hide"?, "text_sha1"?, "phrases"?: [{"i", "dx"?, "dy"?, "start_s"?,
    "end_s"?, "hide"?}]}}; {} when there is no file. "i" counts the line's phrases from 0, "dx"/"dy" are fractions of
    the frame (right and down), "start_s"/"end_s" seconds from the start of the line's recording."""
    path = Path(root) / OVERRIDES
    if not path.is_file():
        return {}
    shape = (f'{OVERRIDES}: expected {{"N01": {{"hide": false, "text_sha1": "...", "phrases": [{{"i": 0, "dx": 0.1, '
             '"dy": -0.2, "start_s": 0.4, "end_s": 1.5, "hide": false}]}}')
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as e:
        raise ProjectError(f"{OVERRIDES} is not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise ProjectError(shape)
    for line, spec in data.items():
        rows = spec.get("phrases", []) if isinstance(spec, dict) else None
        if not (isinstance(rows, list) and set(spec) <= set(LINE_KEYS) and isinstance(spec.get("hide", False), bool)
                and all(_phrase_ok(p) for p in rows) and len({p["i"] for p in rows}) == len(rows)):
            raise ProjectError(f"{shape}. Line {line} does not fit it (\"dx\"/\"dy\" are -1 to 1, \"i\" is "
                               "given once)")
    return data


def cues(phrase_list, at_s: float, dur_s: float, spoken=None, override: "dict | None" = None, label: str = "") -> list:
    """The Cues of a line placed at `at_s` for `dur_s` seconds. `spoken` is the (start_s, end_s) of each phrase in the
    recording (voice_onsets.phrase_times); without it the phrases share the line by character count. Each shows from
    its onset to the next one's, the last to the line's end. `override` is the line's entry of captions.json; `label`
    names the line in warnings."""
    override = override or {}
    if override.get("hide") or not phrase_list:
        return []
    chosen = {p["i"]: p for p in override.get("phrases", [])}
    for i in sorted(set(chosen) - set(range(len(phrase_list)))):
        listed = ", ".join(f"{k} {p!r}" for k, p in enumerate(phrase_list))
        print(f"warn  {OVERRIDES}: {label} has no phrase {i}; its phrases are {listed}")
    onsets = [a for a, _ in spoken] if spoken else [a for a, _, _ in timed(phrase_list, 0.0, dur_s)]
    starts = [at_s + chosen.get(i, {}).get("start_s", a) for i, a in enumerate(onsets)]
    out = []
    for i, text in enumerate(phrase_list):
        o = chosen.get(i, {})
        if o.get("hide"):
            continue
        following = starts[i + 1] if i + 1 < len(starts) else at_s + dur_s
        end = at_s + o["end_s"] if "end_s" in o else following
        if i + 1 < len(starts):
            end = min(end, starts[i + 1])  # never two phrases of one line at once
        if end <= starts[i]:
            print(f"warn  {OVERRIDES}: {label} phrase {i} {text!r} ends before it starts, so it is not shown")
            continue
        out.append(Cue(starts[i], end, text, o.get("dx", 0.0), o.get("dy", 0.0)))
    return out


def safe_band(aspect: str, letterbox: str | None) -> tuple[float, float]:
    """(top, bottom): the part of the frame height captions may use. Captions sit at the bottom of it.

    9:16: film-shapes.md (composition skill) puts the platform UI over the top ~6 % and the bottom ~17 % (16-18 %)
          of the frame, so the stage runs 6 %-82 % of the height; captions stay inside it.
    16:9 with the 2.39 letterbox: the picture band is 12.8 %-87.2 % of the height; film-shapes.md keeps key detail
          inside 16 %-84 %, and captions use that.
    plain 16:9: no platform overlay; the 5 % margins of film-shapes.md, so a lower-third caption ends 5 % above
          the bottom edge."""
    if aspect == "9:16":
        return 0.06, 0.82
    if letterbox == "2.39":
        return 0.16, 0.84
    return 0.05, 0.95


def _safe_x(aspect: str) -> tuple[float, float]:
    """(left, right) inset as fractions of the width. 9:16 keeps clear of the right button column (11-15 %,
    film-shapes.md); 16:9 uses the 5 % margins."""
    return (0.04, 0.15) if aspect == "9:16" else (0.05, 0.05)


def _font(size: int):
    from PIL import ImageFont
    for f in SERIF_FONTS:
        if f and Path(f).is_file():
            try:
                return ImageFont.truetype(f, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)  # Pillow 10.1+: the bundled scalable font
    except TypeError:
        return ImageFont.load_default()


def _wrap(draw, text, font, width):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if cur and draw.textlength(t, font=font) > width:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines


def render_caption(text: str, w: int, h: int, aspect: str = "9:16", letterbox: str | None = None):
    """A w x h RGBA image holding one phrase: cream serif with a soft shadow, centred in the safe area and
    sitting at the bottom of safe_band."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    top, bottom = safe_band(aspect, letterbox)
    lx, rx = _safe_x(aspect)
    bx0, bx1 = round(w * lx), w - round(w * rx)
    by0, by1 = round(h * top), round(h * bottom)
    width = bx1 - bx0
    size = round(min(w, h) * 0.07)
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))
    while True:
        font = _font(size)
        lines = _wrap(probe, text, font, width) or [""]
        lead = round(size * 1.28)
        fits = max(probe.textlength(x, font=font) for x in lines) <= width and lead * len(lines) <= by1 - by0
        if fits or size <= 10:
            break
        size -= 1
    block_h = lead * len(lines)
    y0 = by1 - block_h - size // 3  # room for the shadow's blur and offset, so it stays inside the band too
    stroke = max(1, size // 22)
    mask = Image.new("L", (w, h), 0)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dm, dt = ImageDraw.Draw(mask), ImageDraw.Draw(layer)
    for i, line in enumerate(lines):
        x = bx0 + (width - dm.textlength(line, font=font)) / 2
        y = y0 + i * lead
        dm.text((x, y), line, font=font, fill=255, stroke_width=stroke)
        dt.text((x, y), line, font=font, fill=CREAM + (255,), stroke_width=stroke, stroke_fill=OUTLINE + (235,))
    sh = np.asarray(mask.filter(ImageFilter.GaussianBlur(max(2, size // 7))), np.float32) / 255.0
    off = max(1, size // 14)
    sh_a = np.clip(np.roll(np.roll(sh, off, axis=0), off, axis=1) * 2.0, 0, 1) * 0.9
    t = np.asarray(layer, np.float32)
    ta = t[:, :, 3] / 255.0
    out_a = ta + sh_a * (1 - ta)
    rgb = (t[:, :, :3] * ta[:, :, None] + np.array(SHADOW, np.float32) * (sh_a * (1 - ta))[:, :, None]) \
        / np.maximum(out_a, 1e-6)[:, :, None]
    return Image.fromarray(np.dstack([np.clip(rgb, 0, 255), out_a * 255]).astype(np.uint8), "RGBA")
