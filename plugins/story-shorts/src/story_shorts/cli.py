"""Command-line entry point. Subcommand modules register themselves here."""
import argparse
import importlib
import sys

from story_shorts import __version__
from story_shorts.project import ProjectError, force_utf8

# command name -> module path; each module exposes register(sub) and run(args)
SUBCOMMANDS: dict[str, str] = {
    "init": "story_shorts.init",
    "migrate": "story_shorts.migrate",
    "doctor": "story_shorts.doctor",
    "status": "story_shorts.status",
    "off-spec": "story_shorts.off_spec",
    "refs": "story_shorts.refs_cmd",
    "approve": "story_shorts.approve_cmd",
    "frames": "story_shorts.frames_cmd",
    "prompts": "story_shorts.prompts",
    "shot": "story_shorts.shot",
    "edit": "story_shorts.edit",
    "check-clip": "story_shorts.check_clip",
    "cut": "story_shorts.cut",
    "check-cuts": "story_shorts.check_cuts",
    "flaw": "story_shorts.flaw_cmd",
    "narrate": "story_shorts.narrate",
    "music": "story_shorts.music",
    "restore": "story_shorts.restore_cmd",
    "export": "story_shorts.export",
    "timing": "story_shorts.timing",
    "blender": "story_shorts.blender",
    "clay": "story_shorts.clay",
    "driver": "story_shorts.driver",
    "check-motion": "story_shorts.motion_check",
    "check-clay": "story_shorts.clay_check",
    "check-standin": "story_shorts.standin",
    "check-frame": "story_shorts.check_frame",
    "take": "story_shorts.take_cmd",
    "animatic": "story_shorts.animatic",
    "check-faces": "story_shorts.faces",
    "check-props": "story_shorts.check_props",
    "fix-frame": "story_shorts.fix_frame",
    "patch": "story_shorts.patch_take",
    "sfx": "story_shorts.sfx",
    "delete-requests": "story_shorts.stored_requests",
}


def _build_parser() -> tuple[argparse.ArgumentParser, dict]:
    parser = argparse.ArgumentParser(
        prog="story-shorts", description="Make AI short films from a story."
    )
    parser.add_argument("--version", action="version", version=f"story-shorts {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    modules = {}
    for name, path in SUBCOMMANDS.items():
        module = importlib.import_module(path)
        module.register(sub)
        modules[name] = module
    return parser, modules


def main(argv: list[str] | None = None) -> int:
    force_utf8()
    parser, modules = _build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    passthrough: list[str] = []
    if "--" in argv:  # everything after the first -- is passed on untouched (blender run)
        i = argv.index("--")
        argv, passthrough = argv[:i], argv[i + 1:]
    try:
        args = parser.parse_args(argv)
        args.passthrough = passthrough
    except SystemExit as e:
        if e.code in (0, None):  # --version / --help finished normally
            return 0
        raise
    if args.command is None:
        parser.print_help()
        return 0
    try:
        return modules[args.command].run(args)
    except ProjectError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
