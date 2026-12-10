"""Spend log (append-only JSONL) and cost estimates."""
import contextlib
import errno
import json
import os
import sys
import threading
import time
import uuid
from typing import NamedTuple
from datetime import datetime, timezone
from pathlib import Path

from story_shorts import model_table
from story_shorts.project import Config, ProjectError

_LOCK = threading.Lock()
LOCK_TIMEOUT_S = 60
LOCK_FILE = Path(".story-shorts") / "spend.lock"


@contextlib.contextmanager
def _file_lock(path: Path):
    """Exclusive cross-process lock on a sidecar file, held only inside the with block."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o666)
    try:
        if sys.platform == "win32":
            import msvcrt

            deadline = time.monotonic() + LOCK_TIMEOUT_S
            while True:  # LK_LOCK gives up after ~10 s with EDEADLOCK; keep waiting up to the deadline
                try:
                    msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                    break
                except OSError as e:
                    if e.errno != errno.EDEADLOCK:
                        raise
                    if time.monotonic() >= deadline:
                        raise ProjectError(
                            "could not lock .story-shorts/spend.lock for 60 s; "
                            "is another story-shorts command stuck?"
                        ) from None
            try:
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)

LOG = Path(".story-shorts") / "spend.jsonl"
RESERVATIONS = Path(".story-shorts") / "reservations.json"
RESERVATION_TTL_S = 3600  # the longest paid call times out at 30 minutes; a killed process must not block the film


def record(root: Path, command: str, item: str, usd: float, detail: str = "", extra: dict | None = None) -> None:
    """Append one spend line. `extra` adds keys to the JSON entry (the core keys win); only "usd" is ever summed."""
    path = Path(root) / LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        **(extra or {}),
        "ts": datetime.now(timezone.utc).isoformat(),
        "command": command,
        "item": item,
        "usd": usd,
        "detail": detail,
    }
    line = json.dumps(entry) + "\n"
    # Thread lock for in-process writers (Windows emulates O_APPEND as seek+write), file lock across processes.
    with _LOCK, _file_lock(Path(root) / LOCK_FILE):
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o666)
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)


def total(root: Path) -> float:
    path = Path(root) / LOG
    if not path.exists():
        return 0.0
    s = 0.0
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            s += json.loads(line)["usd"]
        except (json.JSONDecodeError, KeyError, TypeError):
            raise ProjectError(
                f".story-shorts/spend.jsonl line {n} is not valid JSON; fix or remove that line"
            ) from None
    return s


def entries(root: Path) -> list[dict]:
    """Every JSON object line of the spend log. Blank and unreadable lines are skipped quietly, so advice built
    on the log cannot fail a command (`total` still raises for a corrupt line)."""
    path = Path(root) / LOG
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    out = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


def _read_reservations(root: Path) -> list[dict]:
    """The reservations still live: a file that is missing or unreadable holds none, a stale entry is ignored."""
    try:
        data = json.loads((Path(root) / RESERVATIONS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    now = time.time()
    return [e for e in data if isinstance(e, dict) and isinstance(e.get("usd"), (int, float))
            and isinstance(e.get("ts"), (int, float)) and now - e["ts"] < RESERVATION_TTL_S]


def _write_reservations(root: Path, entries: list[dict]) -> None:
    path = Path(root) / RESERVATIONS
    if not entries:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(entries), encoding="utf-8")
    os.replace(tmp, path)


def _outlook(root: Path, cfg: Config, usd: float) -> tuple[float, float, bool]:
    """(spent, reserved by running commands, whether `usd` more fits under the cap). Call it under the lock."""
    spent = total(root)
    reserved = sum(e["usd"] for e in _read_reservations(root))
    return spent, reserved, cfg.cap_usd is None or spent + reserved + usd <= cfg.cap_usd + 1e-9


@contextlib.contextmanager
def reserve(root: Path, cfg: Config, usd: float, label: str = ""):
    """Hold `usd` against `[budget] cap_usd` while one paid call runs; use it around the call and its spend line.

    With no cap (or nothing to pay) it does nothing at all: no file, no log line. Otherwise, under the spend
    lock, it raises a ProjectError, before anything is paid, when the log's total plus what running commands have
    reserved plus `usd` is over the cap; else it writes the reservation. The reservation is dropped when the block
    ends however it ends, so write the real spend line inside the block (money first), never after it. For a
    moment the spend line and the live reservation both count the call: a concurrent command may be refused a
    little early near the cap, never late."""
    if cfg.cap_usd is None or usd <= 0:
        yield
        return
    root = Path(root)
    (root / LOG).parent.mkdir(parents=True, exist_ok=True)
    rid = uuid.uuid4().hex
    with _LOCK, _file_lock(root / LOCK_FILE):
        spent, reserved, fits = _outlook(root, cfg, usd)
        if not fits:
            _write_reservations(root, _read_reservations(root))  # drops stale entries
            raise ProjectError(
                f"the budget cap is US${cfg.cap_usd:.2f} and this call would pass it: US${spent:.2f} spent, "
                f"US${reserved:.2f} reserved by commands that are running, this call is estimated at US${usd:.2f}. "
                "Nothing was paid. Raise [budget] cap_usd in story-shorts.toml to go on.")
        try:
            _write_reservations(root, [*_read_reservations(root),
                                       {"id": rid, "ts": time.time(), "usd": usd, "label": label}])
        except OSError as e:
            raise ProjectError(f"could not write .story-shorts/reservations.json ({e}); nothing was paid. "
                               "Close whatever has it open and run the command again.") from None
    try:
        yield
    finally:
        try:
            with _LOCK, _file_lock(root / LOCK_FILE):
                _write_reservations(root, [e for e in _read_reservations(root) if e.get("id") != rid])
        except (OSError, ProjectError):
            pass  # a reservation that cannot be dropped expires on its own


def cap_note(root: Path, cfg: Config, usd: float) -> str | None:
    """A dry run's one line about the cap (None when there is none): spent, the cap, and whether `usd` fits."""
    if cfg.cap_usd is None:
        return None
    (Path(root) / LOG).parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, _file_lock(Path(root) / LOCK_FILE):
        spent, _, fits = _outlook(root, cfg, usd)
    verdict = "this run fits" if fits else "this run would pass the cap"
    return f"Budget cap US${cfg.cap_usd:.2f}: US${spent:.2f} spent, {verdict}"


def _check_res(res: str, model) -> None:
    """Refuse a resolution the video model's record does not list."""
    if res not in model.resolutions:
        raise ProjectError(f"Unsupported resolution {res!r}. {model.res_message}")


def estimate_video(cfg: Config, seconds: float, res: str) -> float:
    """A generation (a Frames shot): seconds at [prices] video_<res>_per_s (video_happywan_<res>_per_s on HappyWan)."""
    from story_shorts import video_models

    model = video_models.video_model(cfg.models["video"])
    _check_res(res, model)
    return seconds * cfg.prices[model_table.video_price_key(model, res)]


class GroupEstimate(NamedTuple):
    group_usd: float  # the whole group in one call
    alone_usd: dict   # {shot id: what that shot alone costs}
    seconds: int


def estimate_group(cfg: Config, durations: dict, res: str) -> GroupEstimate:
    """A grouped take: `durations` is {shot id: whole seconds}. The group is priced as one clip of the summed length."""
    seconds = sum(durations.values())
    return GroupEstimate(estimate_video(cfg, seconds, res),
                         {sid: estimate_video(cfg, d, res) for sid, d in durations.items()}, seconds)


def group_estimate_lines(cfg: Config, gid: str, durations: dict, res: str, count: int, check: bool) -> list:
    """The dry run's lines for `count` grouped takes; `check` adds the check-clip review of each piece and one group check."""
    est = estimate_group(cfg, durations, res)
    n = len(durations)
    lines = [(f"{gid} {res} {est.seconds}s x{count}, {n} shots in one call", est.group_usd * count)]
    if check:
        lines.append((f"{gid} check-clip review x{n * count}", n * count * cfg.prices["review_call"]))
        lines.append((f"{gid} group check review x{count}", count * cfg.prices["review_call"]))
    return lines


def retake_text(est: GroupEstimate, gid: str, durations: dict, res: str) -> str:
    """What a retake would cost, shown with the estimate (not part of its total). `gid` and `res` name the group call."""
    alone = "; ".join(f"{sid} alone US${est.alone_usd[sid]:.2f} ({d} s)" for sid, d in durations.items())
    return f"If a shot needs a retake: {alone}; the whole group again US${est.group_usd:.2f} ({est.seconds} s)."


def estimate_edit(cfg: Config, seconds: float, res: str, model=None) -> float:
    """A restyle (a blender take's clay restyle, or `story-shorts edit`): seconds at the edit price of the restyle
    model's record (`video_models.restyle_record`, or `model`); a film's [prices] edit key overrides it. The restyle
    model's price also on a film whose video model cannot restyle."""
    from story_shorts import video_models

    model = model or video_models.restyle_record(cfg)
    _check_res(res, model)
    key = model_table.video_price_key(model, res, edit=True)
    return seconds * cfg.prices.get(key, model.edit_prices[res])


def estimate_image(cfg: Config, model: str, size: str) -> float:
    """One image of `model` at `size`: the price in the model's record (see `model_table.image_price`)."""
    return model_table.image_price(model, size, cfg.prices["image"])


def estimate_images(cfg: Config, n: int, model: str = "", size: str = "") -> float:
    return n * estimate_image(cfg, model or cfg.models["image"], size or cfg.image_size)


def format_estimate(lines: list[tuple[str, float]], root: Path | None = None, cfg: Config | None = None) -> str:
    """The dry run's estimate; with `root` and `cfg` and a cap set, one more line about the cap."""
    out = ["Estimate (not a quote):"]
    out += [f"  {label}: US${usd:.2f}" for label, usd in lines]
    out.append(f"Total US${sum(usd for _, usd in lines):.2f}")
    note = cap_note(root, cfg, sum(usd for _, usd in lines)) if root is not None and cfg is not None else None
    if note:
        out.append(note)
    return "\n".join(out)
