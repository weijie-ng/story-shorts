"""`story-shorts frames`: generate the start and end frames listed in 04_frames/frames.json."""
from story_shorts import folders
from story_shorts.jobs import add_job_flags, run_command

JOBS_FILE = f"{folders.FRAMES}/frames.json"


def register(sub) -> None:
    p = sub.add_parser("frames", help=f"Generate the frames in {JOBS_FILE}.")
    add_job_flags(p)
    p.add_argument("--allow-missing-refs", action="store_true",
                   help="make a frame that names a locked prop which has a hero image but none attached")


def run(args) -> int:
    return run_command(args, JOBS_FILE, "frames")
