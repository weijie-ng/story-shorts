"""The figures in the docs, rendered from the model table.

A doc never types a price or a limit that a model record holds. It wraps the figure in a pair of markers and this module
writes what goes between them:

    <!-- models:begin gen-price gemini-omni-1.2-flash -->US$0.023 per second at 360p and US$0.07 at 720p<!-- models:end gen-price gemini-omni-1.2-flash -->

A TOML file uses comment lines (`# models:begin toml-prices` ... `# models:end toml-prices`). A block name may take one
argument, a model name. A new model joins by one record in `model_table` and `python -m story_shorts.model_docs --write`;
`--check` lists the blocks that differ from their rendering, which `tests/test_model_docs.py` runs too. This is a
developer command, not a story-shorts command."""
import argparse
import re
import sys
from pathlib import Path

from story_shorts import model_table
from story_shorts.project import DEFAULT_MODELS, DEFAULT_PRICES, Config

REPO = Path(__file__).resolve().parents[4]
FILM_SECONDS = 60  # the length of the film the director's cost example sums
_MD = re.compile(r"<!-- models:begin ([\w-]+)((?: [^ >]+)?) -->(.*?)<!-- models:end \1\2 -->", re.DOTALL)
_TOML = re.compile(r"# models:begin ([\w-]+)()(\n.*?)# models:end \1(?=\n|$)", re.DOTALL)
_TOML_MARK = re.compile(r"^# models:(?:begin|end) [\w-]+\n", re.MULTILINE)


class DocError(ValueError):
    """A marker that names no block, or a block given an argument it cannot read."""


def money(usd: float) -> str:
    """US dollars without a trailing zero past the cent: 0.1 -> 0.10, 0.0532 -> 0.0532, 0.00025 -> 0.00025."""
    text = f"{usd:.6f}".rstrip("0")
    whole, _, frac = text.partition(".")
    return f"{whole}.{frac.ljust(2, '0')}"


def _usd(usd: float) -> str:
    return f"US${money(usd)}"


def _join(parts: list) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _rate(prices: dict) -> str:
    """'US$0.023 per second at 360p and US$0.07 at 720p'."""
    parts = [f"{_usd(usd)} {'per second ' if i == 0 else ''}at {res}" for i, (res, usd) in enumerate(prices.items())]
    return _join(parts)


def _video(name: str) -> model_table.VideoModel:
    if name not in model_table.VIDEO_MODELS:
        raise DocError(f"{name!r} is not a video model in the model table")
    return model_table.VIDEO_MODELS[name]


def _restyle() -> model_table.VideoModel:
    return model_table.VIDEO_MODELS[model_table.first_with_role("restyle")]


def _default_image() -> model_table.ImageModel:
    return model_table.IMAGE_MODELS[DEFAULT_MODELS["image"]]


def gen_price(name: str) -> str:
    return _rate(_video(name).prices)


def edit_price(name: str) -> str:
    rec = _video(name)
    if not rec.edit_prices:
        raise DocError(f"{name!r} has no edit prices")
    text = _rate(rec.edit_prices)
    late = [res for kind, res in rec.provisional if kind == "edit"]
    return text + (f" ({_join(late)} provisional)" if late else "")


def price_list(name: str) -> str:
    """'0.05 (480p), 0.10 (720p)': the figures alone, for a table that adds the currency."""
    return ", ".join(f"{money(usd)} ({res})" for res, usd in _video(name).prices.items())


def restyle_keeper_rate(_: str) -> str:
    rec = _restyle()
    return f"{_usd(rec.edit_prices[rec.keeper_res])} a second"


def clip_length(name: str) -> str:
    rec = _video(name)
    return f"{rec.min_s} to {rec.max_s} s"


def max_length(name: str) -> str:
    return f"{_video(name).max_s} s"


def restyle_clip_length(_: str) -> str:
    """The clip lengths of the restyle model (the model a clay restyle runs on)."""
    rec = _restyle()
    return f"{rec.min_s} to {rec.max_s} s"


def restyle_max_length(_: str) -> str:
    return f"{_restyle().max_s} s"


def restyle_max_images(_: str) -> str:
    return str(_restyle().max_images)


def two_frame_length(name: str) -> str:
    rec = _video(name)
    return f"{rec.min_s} to {rec.max_two_frames_s} s"


def max_images(name: str) -> str:
    return str(_video(name).max_images)


def max_clip_cost(_: str) -> str:
    """What the longest take costs on each model that can cut within a take (a retake of a group pays all of it)."""
    recs = [r for r in model_table.VIDEO_MODELS.values() if r.cuts_in_take]
    first = recs[0]
    costs = [f"{_usd(r.max_s * r.prices[r.keeper_res])} on {r.label}" for r in recs]
    return f"a {first.max_s} s clip at {first.keeper_res} costs {_join(costs)}"


def image_price(_: str) -> str:
    return f"{_usd(_default_image().sizes[model_table.PRICE_SIZE])} an image at {model_table.PRICE_SIZE}"


def image_size_prices(_: str) -> str:
    return ", ".join(f"{size} {_usd(usd)}" for size, usd in _default_image().sizes.items())


def image_size_rounded(_: str) -> str:
    """The sizes above the price size, to the cent, as the doc's prose quotes them."""
    sizes = list(_default_image().sizes.items())
    sizes = sizes[[s for s, _ in sizes].index(model_table.PRICE_SIZE) + 1:]
    parts = [f"{size}{' logs' if i == 0 else ''} about US${usd:.2f}{' an image' if i == 0 else ''}"
             for i, (size, usd) in enumerate(sizes)]
    return _join(parts)


def image_max_refs(_: str) -> str:
    return str(_default_image().max_refs)


def tts_rate(_: str) -> str:
    return f"{_usd(model_table.OTHER_PRICES['tts_per_s'][0])} per second of speech"


def music_price(_: str) -> str:
    return f"{_usd(model_table.OTHER_PRICES['music_call'][0])} a track"


def review_call(_: str) -> str:
    return _usd(model_table.OTHER_PRICES["review_call"][0])


def film_length(_: str) -> str:
    return f"{FILM_SECONDS} s"


def _film_passes() -> tuple:
    rec = _restyle()
    return rec.keeper_res, rec.edit_prices[rec.keeper_res], rec.test_res, rec.edit_prices[rec.test_res]


def film_sums(_: str) -> str:
    keep_res, keep, test_res, test = _film_passes()
    return (f"\n  - one {keep_res} pass is about US${FILM_SECONDS * keep:.2f} ({FILM_SECONDS} × {money(keep)});"
            f"\n  - each round of {test_res} tests is about US${FILM_SECONDS * test:.2f} ({FILM_SECONDS} × {money(test)});")


def film_doubled(_: str) -> str:
    keep_res, keep, test_res, test = _film_passes()
    return (f"up to US${2 * FILM_SECONDS * keep:.2f} for the {keep_res} pass ({FILM_SECONDS * keep:.2f} × 2) and up to "
            f"US${2 * FILM_SECONDS * test:.2f} for each {test_res} round ({FILM_SECONDS * test:.2f} × 2)")


def _doctor_probes() -> tuple:
    """(US$ of the probes of a film on the default models, the records that send their own clip in place of Omni's).
    The total is the sum of the probe table's own estimates over every route, the dry run's figure for a default film."""
    from story_shorts import doctor

    cfg = Config("Default", "default", "9:16", "api", dict(DEFAULT_MODELS), prices=dict(DEFAULT_PRICES))
    total = 0.0
    for probe in doctor.PROBES.values():
        planned = probe.estimate(cfg)
        total += planned[1] if planned else 0.0
    video = model_table.VIDEO_MODELS[DEFAULT_MODELS["video"]]
    return total, [r for r in model_table.VIDEO_MODELS.values() if r.backend != video.backend]


def doctor_live_cost(_: str) -> str:
    return f"US${_doctor_probes()[0]:.2f}"


def doctor_routes(_: str) -> str:
    """The routes `doctor --live --route` takes, from the probe table, so a new route joins the docs by its row."""
    from story_shorts import doctor

    return "|".join(doctor.PROBES)


def doctor_clip_probe(_: str) -> str:
    """The clip a film on another video model sends in place of Omni's: its shortest clip at its test resolution."""
    recs = _doctor_probes()[1]
    first = recs[0]
    costs = [f"US${r.min_s * r.prices[r.test_res]:.2f}{' on ' + r.label.removeprefix(first.label).strip() if i else ''}"
             for i, r in enumerate(recs)]
    return f"a {first.min_s} s clip at {first.test_res}, about {costs[0]}, or {_join(costs[1:])}"


def toml_prices(_: str) -> str:
    lines = []
    for key, usd, comment in model_table.price_entries(DEFAULT_MODELS["image"]):
        value = money(usd) if usd >= 1e-4 else re.sub(r"e-0", "e-", f"{usd:g}")
        lines += [f"# {comment}", f"{key} = {value}"]
    return "\n" + "\n".join(lines) + "\n"


def _table(head: list, rows: list) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n" + "\n".join(out) + "\n"


def video_models_table(_: str) -> str:
    rows = []
    for name, r in model_table.VIDEO_MODELS.items():
        edit = ", ".join(f"{_usd(u)} at {res}" for res, u in r.edit_prices.items()) or "none"
        rows.append([f"`{name}`", r.backend, ", ".join(sorted(r.roles)), f"{r.min_s} to {r.max_s} s",
                     f"{r.min_s} to {r.max_two_frames_s} s", str(r.max_images),
                     f"{r.test_res} tests, {r.keeper_res} keepers",
                     ", ".join(f"{_usd(u)} at {res}" for res, u in r.prices.items()), edit])
    return _table(["Video model", "Backend", "Roles", "Clip length", "With a start and an end frame", "Images in a call",
                   "Resolutions", "Generation, per second", "Edit, per second"], rows)


def _names(names) -> str:
    return ", ".join(f'"{n}"' for n in names)


def toml_image_models(_: str) -> str:
    return ("\n# Model that paints stills and frames. Known: " + _names(model_table.IMAGE_MODELS)
            + " (the model table lists each model's sizes, prices and limits).\n")


def toml_video_models(_: str) -> str:
    return ("\n# Model that makes video clips. Known: " + _names(model_table.VIDEO_MODELS)
            + " (the model table lists each model's backend, roles, limits and prices). A model on another backend needs\n"
            "# its own key in .env. A Blender shot restyles on a model with the restyle role; if the video model has none,\n"
            "# the first model that has it restyles.\n")


def px_list(rec) -> str:
    """'2K 9:16 1530x2720 (unverified)': the pixel sizes a record lists, or 'none listed'."""
    parts = [f"{label} {aspect} {' or '.join(f'{w}x{h}' for w, h in sizes)}"
             for label, by_aspect in rec.sizes_px.items() for aspect, sizes in by_aspect.items()]
    return f"{', '.join(parts)} ({rec.px_source})" if parts else "none listed"


def image_pixel_sizes(_: str) -> str:
    return px_list(_default_image())


def image_models_table(_: str) -> str:
    rows = []
    for name, r in model_table.IMAGE_MODELS.items():
        rows.append([f"`{name}`", r.backend, str(r.max_refs) if r.max_refs else "not known",
                     ", ".join(r.aspects) or "not known",
                     ", ".join(f"{s} {_usd(u)}" for s, u in r.sizes.items()) or "the flat [prices] image", px_list(r)])
    return _table(["Image model", "Backend", "Reference images", "Aspects", "US$ per image, by size",
                   "Pixel sizes the backend returns"], rows)


BLOCKS = {
    "toml-prices": toml_prices,
    "gen-price": gen_price,
    "edit-price": edit_price,
    "price-list": price_list,
    "restyle-keeper-rate": restyle_keeper_rate,
    "clip-length": clip_length,
    "max-length": max_length,
    "restyle-clip-length": restyle_clip_length,
    "restyle-max-length": restyle_max_length,
    "restyle-max-images": restyle_max_images,
    "two-frame-length": two_frame_length,
    "max-images": max_images,
    "max-clip-cost": max_clip_cost,
    "image-price": image_price,
    "image-size-prices": image_size_prices,
    "image-size-rounded": image_size_rounded,
    "image-max-refs": image_max_refs,
    "image-pixel-sizes": image_pixel_sizes,
    "tts-rate": tts_rate,
    "music-price": music_price,
    "review-call": review_call,
    "film-length": film_length,
    "film-sums": film_sums,
    "film-doubled": film_doubled,
    "doctor-live-cost": doctor_live_cost,
    "doctor-clip-probe": doctor_clip_probe,
    "doctor-routes": doctor_routes,
    "toml-image-models": toml_image_models,
    "toml-video-models": toml_video_models,
    "video-models-table": video_models_table,
    "image-models-table": image_models_table,
}


def render(name: str, arg: str = "") -> str:
    """The text between a block's markers; `arg` is a model name for the blocks that take one."""
    if name not in BLOCKS:
        raise DocError(f"unknown block {name!r}; the blocks are {', '.join(BLOCKS)}")
    return BLOCKS[name](arg.strip())


def doc_files() -> list:
    """Every doc that may hold a block: the READMEs, the skills and agents, and the project template."""
    plugin = REPO / "plugins" / "story-shorts"
    files = [REPO / "README.md", plugin / "README.md"]
    for sub in ("skills", "agents", "src/story_shorts/templates"):
        for pat in ("*.md", "*.toml"):
            files += sorted((plugin / sub).rglob(pat))
    return [f for f in files if f.is_file() and ".venv" not in f.parts]


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n")


def blocks_in(text: str):
    """Every block in `text` as (name, arg, body, start, end of the body)."""
    for rx in (_MD, _TOML):
        for m in rx.finditer(text):
            yield m.group(1), m.group(2).strip(), m.group(3), m.start(3), m.end(3)


def rewrite(text: str) -> str:
    """`text` with every block set to its rendering."""
    text = _norm(text)
    for rx in (_MD, _TOML):
        text = rx.sub(lambda m: m.string[m.start():m.start(3)] + render(m.group(1), m.group(2)) + m.string[m.end(3):m.end()], text)
    return text


def stale(path: Path) -> list:
    """The blocks of `path` that differ from their rendering, as 'name arg'."""
    text = _norm(path.read_text(encoding="utf-8"))
    return [f"{name} {arg}".strip() for name, arg, body, _, _ in blocks_in(text) if body != render(name, arg)]


def visible(text: str) -> str:
    """`text` as a reader sees it: the block markers removed, the rendered figures kept."""
    return re.sub(r"<!-- models:(?:begin|end) [^>]*-->", "", text)


def strip_markers(text: str) -> str:
    """A template for a film's own file: the TOML marker comments are for this repo's maintainers, not the film."""
    return _TOML_MARK.sub("", text)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m story_shorts.model_docs", description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="rewrite every block from the model table")
    mode.add_argument("--check", action="store_true", help="list the blocks that differ from their rendering; exit 1 if any")
    args = ap.parse_args(argv)
    bad = 0
    for path in doc_files():
        if args.write:
            old = path.read_bytes().decode("utf-8")
            new = rewrite(old)
            if new != _norm(old):
                path.write_bytes(new.encode("utf-8"))
                print(f"wrote {path.relative_to(REPO)}")
        else:
            for label in stale(path):
                print(f"{path.relative_to(REPO)}: block {label} differs from the model table")
                bad = 1
    return bad


if __name__ == "__main__":
    sys.exit(main())
