"""`story-shorts approve <id>`: approve a frame, or a shot's clay as `<shot>:clay` (see approvals.approve)."""
from story_shorts.approvals import FRAMES, approve
from story_shorts.project import find_root


def register(sub) -> None:
    p = sub.add_parser("approve", help=f"Approve a frame ({FRAMES}) by its id, or a shot's clay as <shot>:clay.")
    p.add_argument("id", help="the frame id, e.g. S01_start, or <shot>:clay, e.g. S04:clay")
    p.add_argument("--override", metavar="REASON",
                   help="approve a clay although its checks have must-fix flags; only when the user decided to "
                        "accept them (REASON is recorded). Applies to <shot>:clay only.")


def run(args) -> int:
    print(approve(find_root(), args.id, args.override))
    return 0
