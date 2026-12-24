"""`story-shorts approve <id>`: approve a frame, a shot's clay (`<shot>:clay`) or driver render (`<shot>:driver`), or
the `pilot` or `animatic` gate, or a real person's reference image by its path (see approvals.approve)."""
from story_shorts.approvals import FRAMES, approve
from story_shorts.folders import REFERENCES
from story_shorts.project import find_root


def register(sub) -> None:
    p = sub.add_parser("approve", help=f"Approve a frame ({FRAMES}) by its id, a shot's <shot>:clay or <shot>:driver, "
                                       "or the pilot or animatic gate.")
    p.add_argument("id", help="the frame id, e.g. S01_start, or <shot>:clay, <shot>:driver, pilot, animatic, or the "
                              f"path of a real person's reference image in {REFERENCES}/")
    p.add_argument("--override", metavar="REASON",
                   help="approve a clay or driver although its checks have must-fix flags, or a reference image under "
                        "its person's likeness line; only when the user decided to accept it (REASON is recorded)")
    p.add_argument("--face-free", action="store_true",
                   help="<shot>:driver only: record that the USER confirmed no real face and no private text is "
                        "visible in it, since a driver take may put the file on a public URL")
    p.add_argument("--shots", metavar="S01,S04",
                   help="pilot only: the shots whose kept (else newest) takes the pilot covers")


def run(args) -> int:
    shots = None if args.shots is None else [s.strip() for s in args.shots.split(",") if s.strip()]
    print(approve(find_root(), args.id, args.override, face_free=args.face_free, shots=shots))
    return 0
