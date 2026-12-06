"""Advisory checks that `story-shorts prompts` prints before it builds: where a shot's prompt goes against Google's
guidance for Omni (the camera skill's references/omni-prompting.md). Advice only: they never change the exit code."""
import re
from collections import Counter
from pathlib import Path

from story_shorts.variables import expand

# Control strings Omni's guide deprecates, and the tags only third-party sites use. Case-sensitive.
TAG = re.compile(r"<FIRST_FRAME>|<LAST_FRAME>|<IMAGE_REF_|<VIDEO_REF_|@Image|@Video|\[# Sources")
QUOTE = re.compile(r'["“”]')  # straight and curly double quotes; an apostrophe never counts
# The art designer's restyle sentence, grey or colour. It says "camera move", and the locked style's short name is
# spliced into it ("an aerial documentary look"), so it is taken out before the camera field is read for a move.
RESTYLE_SENTENCE = re.compile(r"This (?:grey|colou?r-coded) clay video is .*?exactly as in this video\.", re.S | re.I)
# The camera word map's moves (ours and Google's): holding still needs no time, any other move needs its times.
STATIC = re.compile(r"\b(?:static|locked[- ]off|holds? still|stays? still|no camera move)\b", re.I)
NONSTATIC = re.compile(r"\b(?:pans?|panning|tilts?|tilting|dolly|dollies|trucks?|pedestal|zoom(?:s|ing)?|crane|aerial"
                       r"|handheld|whip pan|arcs?|push(?:es)? in|push-in|pulls? out|tracks?|tracking|orbits?"
                       r"|swings? (?:round|around)|rack focus|focus pulls?)\b", re.I)
MOVE = re.compile(f"{STATIC.pattern}|{NONSTATIC.pattern}", re.I)
TIME = re.compile(r"\b\d+(?:\.\d+)?\s*(?:s|sec|secs|seconds?)\b", re.I)
ONE_SHOT = re.compile(r"one continuous shot|no jump cuts", re.I)
_CHARACTER_REF = re.compile(r"characters/([^/]+)/[^/]+")  # an "attach" entry that is one of a character's images


def camera_move_gap(camera: str) -> str | None:
    """What a camera field lacks once the restyle sentence is taken out: "names no camera move", or "names a move but
    no time" (a move other than holding still needs its times). None when it lacks neither."""
    rest = RESTYLE_SENTENCE.sub(" ", camera)
    if not MOVE.search(rest):
        return "names no camera move"
    if NONSTATIC.search(rest) and not TIME.search(rest):
        return "names a move but no time"
    return None


def warnings(root: Path, spec: dict) -> list[str]:
    """The `warn  <SID>: <message>` lines for every shot in file order, its checks in number order. `spec` is as
    prompts._load returns it. A field that is not text is skipped, never an error."""
    from story_shorts.prompts import DEFAULT_ROUTE, FIELDS  # lazily: prompts imports this module

    defaults, variables = spec.get("defaults", {}), spec["variables"]
    out = []
    for raw in spec["shots"]:
        shot = {**defaults, **raw}
        texts = {key: re.sub(r"\s+", " ", expand(shot[key], variables)).strip()
                 for key, _label in FIELDS if isinstance(shot.get(key), str)}
        route = shot.get("route", DEFAULT_ROUTE)
        out += [f"warn  {raw['id']}: {message}" for message in _problems(shot, texts, route)]
    return out


def _problems(shot: dict, texts: dict, route: str):
    """Checks 1 to 6 on one shot (`texts`: its expanded text fields), in number order: each message it earns."""
    for key, text in texts.items():  # 1
        tags = list(dict.fromkeys(TAG.findall(text)))
        if tags:
            yield (f"{key} has a tag that Omni's guide deprecates or only third-party sites use ({', '.join(tags)}); "
                   'say it in plain words ("the red figure is Mira")')
    if QUOTE.search(texts.get("voice", "")):  # 2
        yield ("VOICE puts quotation marks around speech; write Mira says: <line> "
               "(Google: quoted words may appear on screen)")
    if texts.get("sound") == "":  # 3
        yield 'SOUND is empty; Omni invents sound when it is (ambience, one timed effect, music or "No music.")'
    camera = texts.get("camera")
    if camera is not None and route == "blender":  # 4
        gap = camera_move_gap(camera)
        if gap:
            yield (f'camera field {gap}; name the move with its times ("swings round her between 0.4 s and 2.6 s"), '
                   "or say it holds still (word map: the camera skill's references/omni-prompting.md)")
    if camera is not None and route == "frames" and not ONE_SHOT.search(camera):  # 5
        yield 'camera field does not say "One continuous shot, no jump cuts."'
    attach = shot.get("attach")  # 6
    refs = Counter()  # character folder -> its images in "attach"; any other entry is ignored
    for entry in attach if isinstance(attach, list) else []:
        m = _CHARACTER_REF.fullmatch(entry) if isinstance(entry, str) else None
        if m:
            refs[m.group(1)] += 1
    if len(refs) > 2 or any(n > 3 for n in refs.values()):
        listed = ", ".join(f"{name}: {n} image{'s' if n != 1 else ''}" for name, n in refs.items())
        yield (f"references from {len(refs)} character{'s' if len(refs) != 1 else ''} ({listed}); "
               "Google's guide allows two, up to three images each (the plugin still sends up to 6)")
