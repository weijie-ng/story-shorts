"""`story-shorts off-spec FILM [FILM ...]`: how often paid results were not what was asked for, pooled over several films.

One film makes too few calls to say whether a prompt change or a resolution lowers a miss rate. This reads the spend log
of each film (or of every film in a folder) and prints the lines `status` prints for one film (status.spec_report),
pooled by task, model and resolution. Free, read-only, no network. Folders are named as given on the command line: no
title is read from a film."""
from pathlib import Path

from story_shorts import spend, status
from story_shorts.project import CONFIG_NAME, ProjectError


def find_films(paths) -> list[tuple[str, Path]]:
    """(name as given, folder) for each film the paths name: a path that holds a story-shorts.toml is a film, a folder
    whose children (one level down only) hold one is expanded into them. A film named twice counts once."""
    films: dict[Path, str] = {}
    for given in paths:
        path = Path(given)
        if (path / CONFIG_NAME).is_file():
            found = [(given, path)]
        elif path.is_dir():
            found = [(f"{given}/{child.name}", child) for child in sorted(path.iterdir())
                     if child.is_dir() and (child / CONFIG_NAME).is_file()]
        else:
            found = []
        if not found:
            raise ProjectError(f"{given} is not a film (no {CONFIG_NAME}) and holds no films")
        for name, folder in found:
            films.setdefault(folder.resolve(), name)
    return [(name, folder) for folder, name in films.items()]


def read_film(folder: Path):
    """The film's spend entries, tagged with the film; or (None, why) when its log cannot be used at all."""
    log = folder / spend.LOG
    try:
        lines = [x for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]
    except FileNotFoundError:
        return None, "no spend log"
    except (OSError, UnicodeDecodeError):
        return None, "no spend log (unreadable)"
    entries = spend.entries(folder)
    return entries, ("" if len(entries) == len(lines) else
                     f"{len(lines) - len(entries)} unreadable line{'' if len(lines) - len(entries) == 1 else 's'} left out")


def report(paths, *, by_film: bool = False) -> list[str]:
    films = find_films(paths)
    pooled: list[dict] = []
    notes: list[str] = []
    per_film: list[tuple[str, list[dict]]] = []
    for name, folder in films:
        entries, note = read_film(folder)
        if entries is None:
            notes.append(f"{name}: {note}; left out.")
            continue
        if note:
            notes.append(f"{name}: {note}.")
        tagged = [{**e, status.FILM_KEY: name} for e in entries]
        per_film.append((name, tagged))
        pooled += tagged
    calls = sum(status._result_call(e) is not None for e in pooled)
    used = sum(any(status._result_call(e) is not None for e in tagged) for _, tagged in per_film)
    lines = [f"Pooled over {used} film{'' if used == 1 else 's'}, {calls} paid result{'' if calls == 1 else 's'}."]
    lines += status.spec_report(pooled, pooled=True) or ["No paid result to rate."]
    lines += notes
    if by_film:
        for name, tagged in per_film:
            if any(status._result_call(e) is not None for e in tagged):
                lines += [f"{name}:"] + ["  " + x for x in status.spec_report(tagged)]
    return lines


def register(sub) -> None:
    p = sub.add_parser("off-spec", help="Pool the Off spec counts of several films' spend logs (free, read-only).")
    p.add_argument("films", nargs="+", metavar="FILM",
                   help="a film folder, or a folder of films (looked at one level down)")
    p.add_argument("--by-film", action="store_true", help="after the pooled lines, print each film's own lines")


def run(args) -> int:
    for line in report(args.films, by_film=args.by_film):
        print(line)
    return 0
