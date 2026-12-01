"""`story-shorts frames`: generate the start and end frames listed in 04_frames/frames.json."""
from story_shorts import folders
from story_shorts.jobs import add_job_flags, run_command

JOBS_FILE = f"{folders.FRAMES}/frames.json"


def register(sub) -> None:
    add_job_flags(sub.add_parser("frames", help=f"Generate the frames in {JOBS_FILE}."))


def run(args) -> int:
    return run_command(args, JOBS_FILE, "frames")
