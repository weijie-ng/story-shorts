"""Project-level helpers shared by every command."""
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path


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
    "image": "gemini-nano-banana-2.1",
    "video": "gemini-omni-1.2-flash",
    "review": "gemini-4-hydrogen",
    "tts": "gemini-3.8-flash-tts",
}
DEFAULT_PRICES = {
    "video_360p_per_s": 0.023,
    "video_720p_per_s": 0.07,
    # Omni edits (a blender take's clay restyle, `story-shorts edit`) bill more per second than a generation;
    # observed about US$0.030-0.036 at 360p. 720p is provisional, at the same ratio as the generation prices.
    "edit_360p_per_s": 0.036,
    "edit_720p_per_s": 0.11,
    # HappyWan on OpenRouter (the catalog's duration_seconds_* prices); a take's real cost is the poll's usage.cost.
    "video_happywan_480p_per_s": 0.05,
    "video_happywan_720p_per_s": 0.10,
    "video_happywan_prime_480p_per_s": 0.068,
    "video_happywan_prime_720p_per_s": 0.14,
    "image": 0.13,
    "review_call": 0.01,
    "omni_in_per_token": 1.5e-6,
    "omni_out_per_token": 12e-6,
    "omni_think_per_token": 9e-6,
    "tts_per_s": 0.00025,  # estimate: 25 audio tokens/s at US$10 per 1M tokens
}
DEFAULT_GFLOW = {"output_dir": "", "gap_s": 90}
DEFAULT_BLENDER = {"path": "", "standin_iou": 0.85}
ASPECTS = ("9:16", "16:9")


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
    for table in ("models", "prices", "gflow", "blender", "budget"):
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
