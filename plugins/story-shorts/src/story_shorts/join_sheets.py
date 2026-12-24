"""The join sheet of each cut, for `check-cuts`: the last second of one shot beside the first second of the next, with
what each declares under them, so "how did it get there?" is answered by looking at one picture.

Scene sheets compare the shots of one place; this compares the two sides of one cut, whether or not the place changes.
The declared states and what differs between them come from continuity."""
import tempfile
from pathlib import Path

from story_shorts import continuity, look_light, media

TILE = 220      # the longest side of one still, in pixels
STILLS = 4      # stills of each side of the cut
TEXT_PX = 14


def _picks(row: dict, last: bool) -> list:
    """STILLS frame numbers of the cut: evenly over the last second of the shot `row`, or over its first."""
    start, n = row["start_frame"], row["frames"]
    span = min(n, media.FPS)
    steps = [round(i * (span - 1) / (STILLS - 1)) for i in range(STILLS)]
    return [start + (n - span if last else 0) + s for s in steps]


def _any(terms: list) -> str:
    """The sum of ffmpeg expression `terms`, bracketed in halves: ffmpeg refuses a flat chain of more than 100."""
    if len(terms) == 1:
        return terms[0]
    half = len(terms) // 2
    return f"({_any(terms[:half])}+{_any(terms[half:])})"


def _frames(clip: Path, numbers: list, folder: Path) -> dict:
    """{frame number: image} for `numbers` of `clip`, read in one pass."""
    from story_shorts.check_cuts import _run
    from story_shorts.review import imread

    wanted = sorted(set(numbers))
    select = _any([f"eq(n\\,{n})" for n in wanted])
    scale = f"scale=w={TILE}:h={TILE}:force_original_aspect_ratio=decrease"
    # the frames are renumbered so the gaps select leaves are not filled with copies: the option for that
    # (-fps_mode, once -vsync) is not the same across ffmpeg versions
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-vf", f"select={select},setpts=N/FRAME_RATE/TB,{scale}",
          str(folder / "join_%05d.png")])
    return {n: imread(folder / f"join_{i:05d}.png") for i, n in enumerate(wanted, 1)}


def sans(size: int):
    """Pillow's own font at `size`: plain figures, which the caption serif does not have."""
    from PIL import ImageFont

    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow before 10.1 has only the small bitmap font
        return ImageFont.load_default()


def _text(columns: list, footer: list, width: int):
    """A dark BGR strip `width` wide: `columns` of lines side by side, then `footer` lines across."""
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw

    from story_shorts.captions import _wrap

    font, lead = sans(TEXT_PX), round(TEXT_PX * 1.4)
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))
    column = width // len(columns)

    def wrap(lines, w):
        return [part for line in lines for part in _wrap(probe, line, font, w - 12)]

    wrapped, under = [wrap(c, column) for c in columns], wrap(footer, width)
    top = max(map(len, wrapped))
    img = Image.new("RGB", (width, (top + len(under)) * lead + 8), (30, 30, 30))
    draw = ImageDraw.Draw(img)
    for x, lines in enumerate(wrapped):
        for y, line in enumerate(lines):
            draw.text((x * column + 6, 4 + y * lead), line, font=font, fill=(230, 230, 230))
    for y, line in enumerate(under):
        draw.text((6, 4 + (top + y) * lead), line, font=font, fill=(255, 200, 90))
    return cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)


def write(root, spec: dict, clip: Path, rows: list, folder: Path) -> tuple:
    """Write join_<A>_<B>.png in `folder` for each cut of `clip`, whose edit list shots are `rows`. `spec` is shots.json
    as read. -> (entries for report.json, note lines)."""
    import numpy as np

    from story_shorts.check_cuts import _free_name, label
    from story_shorts.review import imwrite

    pairs = list(zip(rows, rows[1:]))
    if not pairs:
        return [], []
    sheets, notes, used = [], [], set()
    with tempfile.TemporaryDirectory() as tmp:
        frames = _frames(clip, [n for a, b in pairs for n in _picks(a, True) + _picks(b, False)], Path(tmp))
        for a, b in pairs:
            j = continuity.join({**look_light.merged(spec, a["id"]), "id": a["id"]},
                                {**look_light.merged(spec, b["id"]), "id": b["id"]})
            sides = [[label(frames[n], f"{row['id']} {n / media.FPS:.2f}s") for n in _picks(row, last)]
                     for row, last in ((a, True), (b, False))]
            bar = np.full((sides[0][0].shape[0], 6, 3), 255, np.uint8)  # where the cut is
            strip = np.hstack(sides[0] + [bar] + sides[1])
            said = [f"not explained: {d.text}" for d in j.unexplained] + [f"planned: {d.text}" for d in j.explained]
            if not said:
                said = ["nothing declared differs" if j.state_out and j.state_in
                        else 'not checked: declare "state_out" and "state_in"']
            if over := b.get("dissolve_frames", 0):
                said = [f"a dissolve of {over / media.FPS:.2f}s: the stills are from outside it", *said]
            text = _text([[f"end of {a['id']}", *continuity.describe(j.state_out)],
                          [f"start of {b['id']}", *continuity.describe(j.state_in)]], said, strip.shape[1])
            out = folder / f"join_{_free_name(a['id'] + '_' + b['id'], used)}.png"
            imwrite(out, np.vstack([strip, text]))
            entry = {"cut": f"{a['id']}>{b['id']}", "image": out.relative_to(root).as_posix(),
                     "state_out": j.state_out, "state_in": j.state_in,
                     "unexplained": [d.text for d in j.unexplained], "explained": [d.text for d in j.explained]}
            sheets.append(entry)
            notes.append(f"join sheet {entry['image']}"
                         + (f": not explained: {'; '.join(entry['unexplained'])}" if j.unexplained else ""))
    return sheets, notes
