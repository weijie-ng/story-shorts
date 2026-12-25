"""Project-level helpers shared by every command."""
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from story_shorts import model_table


class ProjectError(Exception):
    """A user-facing failure: printed as `error: <message>`, exit code 2."""


def force_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

CONFIG_NAME = "story-shorts.toml"

DEFAULT_MODELS = {
    "image": model_table.DEFAULT_IMAGE_MODEL,
    "video": "gemini-omni-1.2-flash",
    "review": "gemini-4-hydrogen",
    "tts": "gemini-3.8-flash-tts",
    "driver": model_table.DEFAULT_DRIVER_MODEL,  # edits a driver shot's render (video_models.driver_model)
    "music": model_table.DEFAULT_MUSIC_MODEL,
}
DEFAULT_PRICES = model_table.default_prices(DEFAULT_MODELS["image"])  # the records hold the figures
DEFAULT_GFLOW = {"output_dir": "", "gap_s": 90}
DEFAULT_BLENDER = {"path": "", "standin_iou": 0.85}
ASPECTS = ("9:16", "16:9")
# [checks]: the limits the free checks flag at. A cut's light step in L* (medium, high), the widest angle between a head
# and the lens that counts as looking into it, and how far a prop's size may be off its clay or driver, in percent.
DEFAULT_CHECKS = {"light_step_medium": 4, "light_step_high": 8, "lens_deg": 35, "prop_size_pct": 10}


@dataclass
class Config:
    title: str
    slug: str
    aspect: str
    backend: str
    models: dict[str, str] = field(default_factory=dict)
    image_size: str = "2K"
    prices: dict[str, float] = field(default_factory=dict)
    gflow: dict = field(default_factory=dict)
    letterbox: str | None = None
    blender: dict = field(default_factory=dict)
    cap_usd: float | None = None  # [budget] cap_usd: no cap when unset
    checks: dict = field(default_factory=lambda: dict(DEFAULT_CHECKS))  # [checks], over DEFAULT_CHECKS
    local: dict = field(default_factory=dict)  # [local]: comfy_url (see comfy.py)
    keep_requests: bool = False  # [privacy] keep_requests: leave Google's copy of each request (stored_requests.py)


def check_layout(root: Path) -> None:
    """Refuse a film that still has the folder names of story-shorts 0.2: one message that names the fix."""
    from story_shorts import migrate  # lazy: it is the one module that knows the old names

    problem = migrate.layout_problem(root)
    if problem:
        raise ProjectError(problem)


def find_root(start: Path | None = None, *, layout: bool = True) -> Path:
    """The film folder that holds `start`. A film on the old folder names is refused, unless `layout` is False
    (`migrate`, `status` and `doctor`, which say so in their own way)."""
    start = Path(start) if start is not None else Path.cwd()
    start = start.resolve()
    for d in (start, *start.parents):
        if (d / CONFIG_NAME).is_file():
            if layout:
                check_layout(d)
            return d
    raise ProjectError(
        f"no {CONFIG_NAME} found in {start} or any parent folder; "
        "run `story-shorts init` to start a project"
    )


def _slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "untitled"


def load_config(root: Path) -> Config:
    path = Path(root) / CONFIG_NAME
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProjectError(f"{CONFIG_NAME} not found in {root}") from None
    except tomllib.TOMLDecodeError as e:
        raise ProjectError(f"{CONFIG_NAME} is not valid TOML: {e}") from None
    for table in ("models", "prices", "gflow", "blender", "budget", "checks", "local", "privacy"):
        if not isinstance(data.get(table, {}), dict):
            raise ProjectError(f"{CONFIG_NAME}: [{table}] must be a table")
    backend = data.get("backend", "api")
    if backend not in ("api", "gflow"):
        raise ProjectError(f"{CONFIG_NAME}: backend = {backend!r} is not valid; allowed values are \"api\" and \"gflow\"")
    aspect = data.get("aspect", "9:16")
    if aspect not in ASPECTS:
        raise ProjectError(f"{CONFIG_NAME}: aspect = {aspect!r} is not valid; allowed values are \"9:16\" and \"16:9\"")
    letterbox = data.get("letterbox")
    if letterbox is not None and (letterbox != "2.39" or aspect != "16:9"):
        raise ProjectError(f"{CONFIG_NAME}: letterbox = {letterbox!r} is not valid; the only value is \"2.39\", and only with aspect = \"16:9\"")
    cap = data.get("budget", {}).get("cap_usd")
    if cap is not None and (isinstance(cap, bool) or not isinstance(cap, (int, float)) or not cap > 0):
        raise ProjectError(f"{CONFIG_NAME}: [budget] cap_usd = {cap!r} is not valid; use a number above zero, "
                           "or remove the line for no cap")
    checks = data.get("checks", {})
    unknown = [k for k in checks if k not in DEFAULT_CHECKS]
    if unknown:
        raise ProjectError(f"{CONFIG_NAME}: [checks] has unknown key(s) {', '.join(map(repr, unknown))}; the known keys "
                           f"are {', '.join(DEFAULT_CHECKS)}")
    for key, value in checks.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
            raise ProjectError(f"{CONFIG_NAME}: [checks] {key} = {value!r} is not valid; use a number above zero")
    privacy = data.get("privacy", {})
    if unknown := [k for k in privacy if k != "keep_requests"]:
        raise ProjectError(f"{CONFIG_NAME}: [privacy] has unknown key(s) {', '.join(map(repr, unknown))}; the known key "
                           "is keep_requests")
    keep_requests = privacy.get("keep_requests", False)
    if not isinstance(keep_requests, bool):
        raise ProjectError(f"{CONFIG_NAME}: [privacy] keep_requests = {keep_requests!r} is not valid; use true or false")
    title = data.get("title", "Untitled")
    models = {**DEFAULT_MODELS, **data.get("models", {})}
    image_size = models.pop("image_size", None) or "2K"
    models = {k: v for k, v in models.items() if k in DEFAULT_MODELS}
    return Config(
        title=title,
        slug=data.get("slug") or _slugify(title),
        aspect=aspect,
        backend=backend,
        models=models,
        image_size=image_size,
        prices={**DEFAULT_PRICES, **data.get("prices", {})},
        gflow={**DEFAULT_GFLOW, **data.get("gflow", {})},
        letterbox=letterbox,
        blender={**DEFAULT_BLENDER, **data.get("blender", {})},
        cap_usd=float(cap) if cap is not None else None,
        checks={**DEFAULT_CHECKS, **checks},
        local=data.get("local", {}),
        keep_requests=keep_requests,
    )


def load_key(root: Path, name: str = "GEMINI_API_KEY") -> str:
    value = os.environ.get(name)
    if value:
        return value
    env_file = Path(root) / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            if key.strip() == name and val.strip():
                return val.strip().strip("\"'")
    raise ProjectError(f"{name} not found in the environment or in {env_file}: put `{name}=...` in that file "
                       "(only the film folder's .env is read, never a parent folder's)")
