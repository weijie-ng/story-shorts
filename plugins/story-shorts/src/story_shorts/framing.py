"""Did a driver take keep the driver's camera and the size of its props? Free and local, and a reason to look, never a
verdict: check-clip runs it on a driver shot's takes.

An edit model may move the camera closer or redraw a prop larger. Every SAMPLE_S the take is registered to the driver
render at the same time: once on the still background (the camera), and once around each locked prop. Registration is
on edge maps, since the edit changes every colour and texture. What cannot be registered well is "cannot be judged",
which is neither a pass nor a flag, and one odd sample alone is never a flag.

The limits are provisional: they come from a few labelled takes of one film."""
from pathlib import Path

from story_shorts import driver_files
from story_shorts.project import ProjectError
from story_shorts.review import Flag, imread

SAMPLE_S = 0.5
LONG_SIDE = 640  # both clips are compared at this size on their long side
CAMERA_SCALE, CAMERA_SHIFT = 0.04, 0.03  # a change of scale; a shift of the frame centre, as a share of the width
PROP_SCALE, PROP_SHIFT = 0.12, 0.25  # a change of scale; a shift of the prop's centre, as a share of its width
CAMERA_MIN_ECC, PROP_MIN_ECC = 0.6, 0.4  # a registration that correlates less than this says nothing
PROP_MIN_PIXELS = 150  # a prop smaller than this in the driver is not measured
STARTS = (1.0, 0.75, 1.3, 1.6)  # scales a registration starts from: from 1 alone it cannot reach 1.6
RUN = 2  # bad samples in a row before anything is flagged
JUDGEABLE = 2 / 3  # the share of the camera's samples that must register for "held"
FIRMER = ("Keep the camera, the framing and every prop at exactly the same place and the same size in the frame as in "
          "this clip, from the first frame to the last.")
ADVICE = ("look at it beside the driver; if it is real, one retake with a firmer framing sentence in the prompt "
          f"(\"{FIRMER}\", with where each thing spans in percent of the frame), then ask the user before any other")


def _size(width: int, height: int) -> tuple:
    scale = LONG_SIDE / max(width, height)
    return round(width * scale), round(height * scale)


def _frames(clip, size=None) -> tuple:
    """(grey frames every SAMPLE_S at `size`, or at this clip's comparison size; their 1-based frame numbers; size)."""
    import cv2

    cap = cv2.VideoCapture(str(clip))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24
    frames, numbers, n, wanted = [], [], 0, 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if n == wanted:
            size = size or _size(frame.shape[1], frame.shape[0])
            frames.append(cv2.cvtColor(cv2.resize(frame, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY))
            numbers.append(n + 1)
            wanted = round(len(frames) * SAMPLE_S * fps)
        n += 1
    cap.release()
    if not frames:
        raise ProjectError(f"no frames could be read from {Path(clip).name}")
    return frames, numbers, size


def _edges(grey):
    import cv2

    g = cv2.GaussianBlur(grey, (5, 5), 0)
    m = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))
    return cv2.GaussianBlur(m / (float(m.max()) + 1e-6), (7, 7), 0)


def _mask(masks: Path, name: str, number: int, size: tuple):
    """The boolean mask `name` of driver frame `number` at `size`, or None when there is no such file."""
    import cv2

    image = imread(masks / name / f"f_{number:04d}.png")
    if image is None:
        return None
    return cv2.resize(image[:, :, 0], size, interpolation=cv2.INTER_NEAREST) > 127


def _movers_mask(masks: Path, movers: list, number: int, size: tuple):
    """Where anything that moves is, with a wide margin: a person's edge in the take is rarely exactly in place."""
    import cv2
    import numpy as np

    out = np.zeros(size[::-1], np.uint8)
    for name in movers:
        mask = _mask(masks, name, number, size)
        if mask is not None:
            out[mask] = 255
    margin = max(size) * 41 // LONG_SIDE
    return cv2.dilate(out, np.ones((margin, margin), np.uint8)) > 0


def _register(driver, take, mask, centre: tuple) -> "tuple | None":
    """(correlation, matrix) of the affine that maps driver coordinates to take coordinates, or None when none is
    found. `mask` says which driver pixels count.

    A registration only finds what is near where it starts, and a camera that moved far is what this has to catch, so
    it is searched first on half-size pictures from several scales (about `centre`) and from the best plain shift, and
    the best of those is refined. Starting full size from no change at all is kept as one more candidate."""
    import cv2
    import numpy as np

    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-5)
    template, image = _edges(take), _edges(driver)  # the mask belongs to the input image, so the driver is the input
    weight = mask.astype(np.uint8) * 255

    def fit(t, i, m, warp) -> "tuple | None":
        try:
            ecc, warp = cv2.findTransformECC(t, i, warp.copy(), cv2.MOTION_AFFINE, criteria, m, 5)
        except cv2.error:
            return None
        return (float(ecc), warp) if np.isfinite(ecc) else None

    half = [cv2.resize(a, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA) for a in (template, image)]
    small = cv2.resize(weight, half[0].shape[::-1], interpolation=cv2.INTER_NEAREST)
    shift = cv2.phaseCorrelate(np.float64(half[0]), np.float64(half[1]))[0]
    starts = [np.float32([[1, 0, shift[0]], [0, 1, shift[1]]])]
    for scale in STARTS:
        k = 1 / scale
        starts.append(np.float32([[k, 0, (1 - k) * centre[0] / 2], [0, k, (1 - k) * centre[1] / 2]]))
    coarse = max(filter(None, (fit(*half, small, w) for w in starts)), key=lambda got: got[0], default=None)
    full = [np.eye(2, 3, dtype=np.float32)]
    if coarse is not None:
        warp = coarse[1].copy()
        warp[:, 2] *= 2
        full.append(warp)
    best = max(filter(None, (fit(template, image, weight, w) for w in full)), key=lambda got: got[0], default=None)
    return None if best is None else (best[0], cv2.invertAffineTransform(best[1]))


def _change(matrix, centre: tuple) -> tuple:
    """(scale, pixels the point `centre` moved) of a driver-to-take affine. The move is measured at `centre`, not at
    the origin, where a change of scale alone would read as a shift."""
    import numpy as np

    scale = float(np.mean(np.hypot(matrix[0, :2], matrix[1, :2])))
    moved = matrix[:, :2] @ np.array(centre) + matrix[:, 2] - np.array(centre)
    return scale, float(np.hypot(*moved))


def _runs(samples: dict) -> set:
    """The sample indices of `samples` ({index: bad}) that are in a run of RUN or more bad samples in a row."""
    out, run = set(), []
    for i in range(max(samples, default=-1) + 2):
        if samples.get(i):
            run.append(i)
            continue
        if len(run) >= RUN:
            out.update(run)
        run = []
    return out


def _camera_sample(driver, take, moving) -> "tuple | None":
    """(scale, shift as a share of the width) of one sample's background, or None when it cannot be registered."""
    h, w = driver.shape
    got = _register(driver, take, ~moving, (w / 2, h / 2))
    if got is None or got[0] < CAMERA_MIN_ECC:
        return None
    scale, moved = _change(got[1], (w / 2, h / 2))
    return scale, moved / w


def _prop_sample(driver, take, prop, moving) -> "tuple | None":
    """One sample of one locked prop: None when the prop is not in the driver frame (too small, or covered), else
    (scale, shift as a share of its width), or (None, None) when it cannot be registered."""
    import cv2
    import numpy as np

    if prop is None or prop.sum() < PROP_MIN_PIXELS:
        return None
    ys, xs = np.nonzero(prop)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    w, h = x1 - x0, y1 - y0
    pad_x, pad_y = max(40, int(0.8 * w)), max(40, int(0.8 * h))
    window = (slice(max(0, y0 - pad_y), y1 + pad_y), slice(max(0, x0 - pad_x), x1 + pad_x))
    near = cv2.dilate(prop.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    mask = (near & ~(moving & ~prop))[window]
    if mask.sum() < 100:
        return None
    centre = (float((x0 + x1) / 2 - window[1].start), float((y0 + y1) / 2 - window[0].start))
    got = _register(driver[window], take[window], mask, centre)
    if got is None or got[0] < PROP_MIN_ECC:
        return None, None
    scale, moved = _change(got[1], centre)
    return scale, moved / w


def _camera(samples: list) -> tuple:
    """(flags, metrics, note) from each sample's (scale, shift) or None."""
    judged = {i: s for i, s in enumerate(samples) if s is not None}
    bad = _runs({i: abs(s - 1) > CAMERA_SCALE or d > CAMERA_SHIFT for i, (s, d) in judged.items()})
    scale = max((s for s, _ in judged.values()), key=lambda s: abs(s - 1), default=1.0)
    shift = max((d for _, d in judged.values()), default=0.0)
    metrics = {"samples": len(samples), "judged": len(judged), "bad": len(bad), "scale": round(scale, 3),
               "shift": round(shift, 3)}
    count = f"{len(judged)} of {len(samples)} samples"
    if bad:
        metrics["verdict"] = "off"
        severity = "high" if len(bad) > len(samples) / 2 else "medium"
        closer = "closer" if scale > 1 else "further back"
        text = (f"the camera is not the driver's on {len(bad)} of {len(samples)} samples (up to {abs(scale - 1):.0%} "
                f"{closer}, moved {shift:.0%} of the width): {ADVICE}")
        return [Flag("layout", severity, text, min(bad) * SAMPLE_S)], metrics, f"framing: camera off on {count}"
    if len(judged) < len(samples) * JUDGEABLE or not judged:
        metrics["verdict"] = "cannot judge"
        return [], metrics, (f"framing: the camera cannot be judged, only {count} register against the driver (little "
                             "still background, or much redrawn): compare them by eye")
    metrics["verdict"] = "held"
    return [], metrics, (f"framing: camera held on {count} (scale within {abs(scale - 1):.1%}, shift within "
                         f"{shift:.1%})")


def _prop(name: str, samples: dict) -> tuple:
    """(flags, metrics, note) of one locked prop from {sample index: (scale, shift) or (None, None)}."""
    judged = {i: s for i, s in samples.items() if s[0] is not None}
    larger = _runs({i: s - 1 > PROP_SCALE for i, (s, _) in judged.items()})
    moved = _runs({i: 1 - s > PROP_SCALE or d > PROP_SHIFT for i, (s, d) in judged.items()})
    scales = [s for s, _ in judged.values()]
    metrics = {"present": len(samples), "judged": len(judged), "larger": len(larger), "moved": len(moved),
               "scale": round(sorted(scales)[len(scales) // 2], 3) if scales else None}
    if larger:
        usual = sorted(judged[i][0] for i in larger)[len(larger) // 2]
        most = len(larger) > len(judged) / 2 and len(judged) >= len(samples) / 2
        metrics["verdict"] = "larger"
        text = (f"prop {name} is about {usual:.2g}x the driver's size on {len(larger)} of {len(judged)} samples: "
                f"{ADVICE}")
        return [Flag("scale", "high" if most else "medium", text, min(larger) * SAMPLE_S)], metrics, None
    if moved:
        metrics["verdict"] = "moved"
        text = (f"prop {name} has moved or shrunk against the driver on {len(moved)} of {len(judged)} samples: "
                f"{ADVICE}")
        return [Flag("layout", "medium", text, min(moved) * SAMPLE_S)], metrics, None
    if len(judged) < len(samples) / 2:
        metrics["verdict"] = "cannot judge"
        return [], metrics, (f"framing: prop {name} cannot be judged, it matches the driver on only {len(judged)} of "
                             f"{len(samples)} samples: look for it (redrawn, replaced or covered)")
    metrics["verdict"] = "held"
    return [], metrics, None


def compare(driver_clip, take_clip, masks, movers: list, props: list) -> tuple:
    """(flags, metrics, notes) of a take against its driver. `masks` holds `<name>/f_0001.png` for each mover and
    prop, white where it shows, one per driver frame."""
    masks = Path(masks)
    driver, numbers, size = _frames(driver_clip)
    take, _, _ = _frames(take_clip, size)
    camera, seen = [], {name: {} for name in props}
    for i, (d, t, number) in enumerate(zip(driver, take, numbers)):  # the take runs a few frames short: by time
        moving = _movers_mask(masks, movers, number, size)
        camera.append(_camera_sample(d, t, moving))
        for name in props:
            others = _movers_mask(masks, [m for m in movers if m != name], number, size)
            got = _prop_sample(d, t, _mask(masks, name, number, size), others)
            if got is not None:
                seen[name][i] = got
    flags, camera_metrics, note = _camera(camera)
    metrics, notes = {"camera": camera_metrics, "props": {}}, [note]
    for name, samples in seen.items():
        if not samples:
            notes.append(f"framing: prop {name} was not measured (no mask in the driver folder, or too small)")
            continue
        found, prop_metrics, note = _prop(name, samples)
        flags += found
        metrics["props"][name] = prop_metrics
        if note:
            notes.append(note)
    return flags, metrics, notes


def check_take(root, p: "driver_files.DriverPaths | None", clip, flags: list, metrics: dict, notes: list) -> None:
    """Add what the framing check finds on take `clip` of a driver shot to check-clip's report. `p` is the driver the
    take was made from (driver_files.sent_paths), None when the film does not hold it. It never stops the check: what
    it cannot read it says in a note."""
    try:
        data = driver_files.read(root, p) if p else None
        if data is None or not p.mp4.is_file():
            notes.append("framing not checked, it cannot be judged: this film does not hold the driver the take was "
                         "made from (its row names none, or that render is gone)")
            return
        names = lambda key: [n for n in data.get(key) or [] if isinstance(n, str)]
        movers = list(dict.fromkeys(names("movers") + names("people")))
        found, measured, said = compare(p.mp4, clip, p.masks, movers, names("locked_props"))
    except Exception as e:  # a free extra: the take is paid for and its check goes on
        notes.append(f"framing not checked: {' '.join(str(e).split())[:200] or type(e).__name__}")
        return
    flags += found
    metrics["framing"] = measured
    notes += said
