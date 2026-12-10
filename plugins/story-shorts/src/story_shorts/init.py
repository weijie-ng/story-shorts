"""`story-shorts init`: write a project folder from the packaged template."""
import fnmatch
import json
from importlib.resources import files
from pathlib import Path

from story_shorts import __version__, model_docs
from story_shorts.project import CONFIG_NAME, ProjectError, _slugify

_TEXT_SUFFIXES = (".md", ".toml", ".txt")


def _walk(node, prefix=""):
    for child in sorted(node.iterdir(), key=lambda p: p.name):
        if child.name == "__pycache__":
            continue
        rel = prefix + child.name
        if child.is_dir():
            yield from _walk(child, rel + "/")
        else:
            yield rel, child


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _substitute(text: str, subs: dict) -> str:
    for k, v in subs.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def _check_folders_free(dest: Path, folders: list) -> None:
    """Refuse, naming the file, when a plain file sits where the template needs a folder."""
    path = dest
    for part in folders:
        path = path / part
        if path.exists() and not path.is_dir():
            raise ProjectError(f"{path} is a file, but the film needs a folder with that name: "
                               "rename or move the file, then run `story-shorts init .` again")


def _copy_tree(src, dest: Path, subs: dict, written: list, skipped: list | None = None) -> None:
    """Copy the template into `dest`. With `skipped` given (init in a folder that is already used), a file that
    exists is left exactly as it is and listed there instead of being written."""
    dest.mkdir(parents=True, exist_ok=True)
    for rel, node in _walk(src):
        parts = rel.split("/")
        name = parts[-1]
        _check_folders_free(dest, parts[:-1])
        if name == ".gitkeep":
            dest.joinpath(*parts[:-1]).mkdir(parents=True, exist_ok=True)
            continue
        if name.startswith("dot."):
            name = name[3:]
        out_rel = parts[:-1] + [name]
        target = dest.joinpath(*out_rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        if skipped is not None and target.exists():
            skipped.append(target)
            continue
        if name.endswith(_TEXT_SUFFIXES):
            text_subs = subs
            if name.endswith(".toml"):  # the title lands in a TOML string: quote and escape it
                text_subs = {**subs, "title": json.dumps(subs["title"], ensure_ascii=False)}
            text = node.read_text(encoding="utf-8")
            if name.endswith(".toml"):  # the marker comments are for this repo's maintainers, not the film
                text = model_docs.strip_markers(text)
            _write(target, _substitute(text, text_subs))
        else:
            target.write_bytes(node.read_bytes())
        written.append(target)


def env_is_ignored(gitignore: Path) -> bool:
    """True when a .gitignore file has a line that covers `.env`."""
    try:
        lines = gitignore.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return False
    patterns = [l.strip().lstrip("/") for l in lines if l.strip() and not l.lstrip().startswith(("#", "!"))]
    return any(fnmatch.fnmatch(".env", pat) for pat in patterns)


def init_project(
    target: Path,
    with_example: bool = False,
    title: str | None = None,
    adopt: bool = False,
    skipped: list | None = None,
) -> list[Path]:
    """Write the template into `target` and return the paths written.

    `adopt` (`story-shorts init .`) lets the folder already hold files: the template is added around them, no
    file that exists is changed, and each one left alone is appended to `skipped`."""
    target = Path(target)
    if (target / CONFIG_NAME).exists():
        raise ProjectError(f"{target} is already a story-shorts project")
    if not adopt and target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ProjectError(f"{target} is not empty: to use a folder that already has files, "
                           "cd into it and run `story-shorts init .`")
    if skipped is None and adopt:
        skipped = []
    title = " ".join((title or target.resolve().name).split())
    subs = {"title": title, "slug": _slugify(title), "version": __version__}
    written: list[Path] = []
    templates = files("story_shorts") / "templates"
    skip = skipped if adopt else None
    _copy_tree(templates / "project", target, subs, written, skip)
    if with_example:
        _copy_tree(templates / "example", target, subs, written, skip)
    return written


def register(sub) -> None:
    p = sub.add_parser("init", help="Create a new film project folder, or set up the current one (`init .`).")
    p.add_argument("dir", help='folder to create (must be new or empty); "." sets up the current folder, '
                               "which may already hold files: none is changed")
    p.add_argument("--with-example", action="store_true", help="also copy the example film")
    p.add_argument("--title", default=None, help="film title (default: the folder name)")


def run(args) -> int:
    target = Path(args.dir)
    adopt = args.dir == "."
    skipped: list[Path] = []
    written = init_project(target, args.with_example, args.title, adopt=adopt, skipped=skipped)
    if not adopt:
        print(f"Created {target}.")
    else:
        print(f"Set up {target.resolve()}: added {len(written)} files, left {len(skipped)} that were already there.")
        for p in skipped:
            print(f"skip  {p.relative_to(target).as_posix()} (exists, not changed)")
        if target / "CLAUDE.md" in skipped:
            print("warn  CLAUDE.md already existed, so the folder map was not written: see "
                  "templates/project/CLAUDE.md in the plugin (or 'The film folder' in the README), and ask the director to add it to your CLAUDE.md only if you say yes")
        gitignore = target / ".gitignore"
        if gitignore in skipped and not env_is_ignored(gitignore):
            print("warn  .gitignore does not ignore .env: add a line `.env` so your API key is never committed "
                  "(the file was not changed)")
    print("Next: open it in Claude Code and ask it to start the film.")
    return 0
