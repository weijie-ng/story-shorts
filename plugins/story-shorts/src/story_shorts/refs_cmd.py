"""`story-shorts refs`: generate the reference images listed in 02_references/refs.json."""
from story_shorts import folders
from story_shorts.jobs import add_job_flags, run_command

JOBS_FILE = f"{folders.REFERENCES}/refs.json"


def register(sub) -> None:
    add_job_flags(sub.add_parser("refs", help=f"Generate the reference images in {JOBS_FILE}."))


def run(args) -> int:
    return run_command(args, JOBS_FILE, "refs")
