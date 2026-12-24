"""A long render's progress.json, and resuming it. Standard library only: Blender's python imports this.

A render writes `{job, pid, started, updated, frames_done, frames_total, s_per_frame, eta_s, state}` beside its
output (times in epoch seconds, state "running", "done" or "failed"), so `status` can say what is running and tell a
render that was cut off. `fingerprint` and `resumable` let the next run keep the frames that are still right."""
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

FILE = "progress.json"
FINGERPRINT_FILE = "fingerprint.txt"  # in a frames folder: what its frames were rendered from
STALE_S = 600  # a running render is taken for cut off after this long without a frame,
STALE_FRAMES = 20  # or after this many frames' time when that is longer
_PNG_HEAD = b"\x89PNG\r\n\x1a\n"
_PNG_TAIL = b"\x00\x00\x00\x00IEND\xaeB`\x82"
_FRAME = re.compile(r"_(\d+)\.png$")


class Progress:
    """`with Progress(path, job, total) as p:` and `p.step()` after each frame. The file says "running" from the
    start, "done" when the block ends and "failed" when it raises. `done` counts the frames already there when a
    render resumes; they are left out of s_per_frame. A file that cannot be written never stops the render."""

    def __init__(self, path, job: str, total: int, done: int = 0):
        self.path = Path(path)
        self.job, self.total, self.done = job, total, done
        self._kept = done

    def __enter__(self):
        self._started, self._clock = time.time(), time.monotonic()
        self._write("running")
        return self

    def step(self, n: int = 1) -> None:
        """`n` more frames are on disk."""
        self.done += n
        self._write("running")

    def __exit__(self, kind, value, traceback) -> None:
        self._write("done" if kind is None else "failed")

    def _write(self, state: str) -> None:
        new = self.done - self._kept
        each = (time.monotonic() - self._clock) / new if new > 0 else None
        data = {"job": self.job, "pid": os.getpid(), "started": self._started, "updated": time.time(),
                "frames_done": self.done, "frames_total": self.total,
                "s_per_frame": None if each is None else round(each, 3),
                "eta_s": None if each is None else round(each * max(self.total - self.done, 0), 1), "state": state}
        part = self.path.with_name(f"{self.path.name}.{os.getpid()}.part")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes((json.dumps(data, indent=2) + "\n").encode("utf-8"))
            for attempt in range(5):  # on Windows a reader can hold the old file for a moment
                try:
                    os.replace(part, self.path)
                    return
                except OSError:
                    time.sleep(0.05 * (attempt + 1))
        except OSError:
            pass


def read(path) -> "dict | None":
    """The progress record at `path`; None when there is none or it cannot be read."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":  # os.kill(pid, 0) is not a harmless probe on Windows: signal 0 is Ctrl+C
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: it is there
        code = wintypes.DWORD()
        ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return not ok or code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def is_interrupted(data) -> bool:
    """True for a record (from `read`) that says "running" while its process is gone, or that has not been updated
    for max(10 min, 20 frames' time)."""
    if not data or data.get("state") != "running":
        return False
    limit = max(STALE_S, STALE_FRAMES * (data.get("s_per_frame") or 0))
    return not _alive(data.get("pid")) or time.time() - data.get("updated", 0) > limit


def find(root) -> "list[Path]":
    """Every progress.json of the film's clay and driver folders."""
    from story_shorts import folders

    shots = Path(root) / folders.BLENDER_SHOTS
    return sorted(p for sub in ("clay", "driver") for p in shots.glob(f"*/{sub}/{FILE}"))


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
    except FileNotFoundError:
        return "absent"
    return digest.hexdigest()


def fingerprint(files, settings) -> str:
    """One sha256 of what a render is made from: the names and bytes of `files` (in any order; a missing one counts
    as missing) and `settings` (anything JSON can hold; other values by their str)."""
    parts = sorted((Path(f).name, _file_hash(Path(f))) for f in files)
    text = json.dumps([parts, settings], sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _complete(png: Path) -> bool:
    try:
        with open(png, "rb") as f:
            if f.read(len(_PNG_HEAD)) != _PNG_HEAD:
                return False
            f.seek(-len(_PNG_TAIL), os.SEEK_END)
            return f.read() == _PNG_TAIL
    except OSError:
        return False


def resumable(dir, fingerprint: str) -> "set[int]":
    """The frame numbers of `dir` that need no new render: those of its `<name>_<number>.png` files that are whole
    and were rendered under `fingerprint`. Call it before rendering into `dir`. When the folder was rendered under
    another fingerprint (or none is recorded) it DELETES those numbered PNGs, records this one and returns an empty
    set. A renderer with several pass folders keeps the frames in the intersection of their sets."""
    dir = Path(dir)
    frames = [(int(m[1]), p) for p in dir.glob("*.png") if (m := _FRAME.search(p.name))]
    record = dir / FINGERPRINT_FILE
    try:
        same = record.read_text(encoding="utf-8").strip() == fingerprint
    except OSError:
        same = False
    if same:
        return {n for n, p in frames if _complete(p)}
    for _, p in frames:
        p.unlink(missing_ok=True)
    dir.mkdir(parents=True, exist_ok=True)
    record.write_bytes((fingerprint + "\n").encode("utf-8"))
    return set()
