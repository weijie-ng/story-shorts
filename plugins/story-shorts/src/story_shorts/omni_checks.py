"""Advisory checks that `story-shorts prompts` prints before it builds: where a shot's prompt goes against Google's
guidance for Omni (the camera skill's references/omni-prompting.md), or against the colours of its clay. Advice
only: they never change the exit code. Checks 9 to 11 read the shot's wording: a negative, a beat said twice, a prompt
that runs long."""
import contextlib
import io
import json
import re
from collections import Counter
from pathlib import Path

from story_shorts import clay, clay_values, folders, frame_sentence
from story_shorts.characters import _display_name, _words
from story_shorts.project import ProjectError
from story_shorts.props import named_props, prop_display_name
from story_shorts.variables import expand

# Control strings Omni's guide deprecates, and the tags only third-party sites use. Case-sensitive.
TAG = re.compile(r"<FIRST_FRAME>|<LAST_FRAME>|<IMAGE_REF_|<VIDEO_REF_|@Image|@Video|\[# Sources")
QUOTE = re.compile(r'["“”]')  # straight and curly double quotes; an apostrophe never counts
# The art designer's restyle sentence, grey or colour. It says "camera move", and the locked style's short name is
# spliced into it ("an aerial documentary look"), so it is taken out before the camera field is read for a move.
RESTYLE_SENTENCE = re.compile(r"This (?:grey|colou?r-coded) clay video is .*?exactly as in this video\.", re.S | re.I)
# The camera word map's moves (ours and Google's), in the forms a prompt writes them ("cranes up", "pushing in"):
# holding still needs no time, any other move needs its times.
# "fixed" counts only beside the camera ("fixed wide shot", "camera: fixed"), not in a beat ("her eyes stay fixed").
# No preposition may follow "fixed" ("fixed on the camera" is a gaze); the bare and comma forms refuse one too.
_FIXED_PREP = r"(?:on|at|upon|onto|to|in|into|towards?|with)\b"
STATIC = re.compile(r"\b(?:static|fixed(?:[ -](?!" + _FIXED_PREP + r")[\w-]+){0,2}[ -](?:camera|frame|framing|shot|angle|close-up)"
                    r"|(?:camera|frame|framing|shot|angle)\s+(?:is|stays?|remains?)\s*[:,]?\s+fixed"
                    r"|(?:camera|frame|framing|shot|angle)\s*[:,]?\s+fixed(?!\s+" + _FIXED_PREP + r")"
                    r"|locked[- ]off|hold(?:s|ing)? still|stay(?:s|ing)? still|no camera move)\b", re.I)
NONSTATIC = re.compile(r"\b(?:pans?|panning|tilts?|tilting|dolly(?:ing)?|dollies|truck(?:s|ing)?|pedestals?"
                       r"|zoom(?:s|ing)?|cran(?:e|es|ing)|aerial|handheld|whip pan|arc(?:s|ing)?"
                       r"|push(?:es|ing)? in|push-in|punch(?:es|ing)? in|pull(?:s|ing)? out|tracks?|tracking"
                       r"|orbit(?:s|ing)?|swing(?:s|ing)? (?:round|around)|rack focus|focus pulls?)\b", re.I)
MOVE = re.compile(f"{STATIC.pattern}|{NONSTATIC.pattern}", re.I)
# A time is a number with seconds. A bare "70s" or "1990s" is a decade: a bare two-digit multiple of ten counts only
# after at, for, by, to, from, until or between, or inside a timecode ("[0-10s]"). 100s to 999s count as times.
TIME = re.compile(r"(?<![\w'\u2019.])(?:\d+(?:\.\d+)?\s*(?:sec|secs|seconds?)|\d+(?:\.\d+)?\s+s|\d+\.\d+s"
                  r"|(?:\d|\d[1-9]|\d{3})s)\b"
                  r"|(?:(?<=\bat )|(?<=\bfor )|(?<=\bby )|(?<=\bto )|(?<=\bfrom )|(?<=\buntil )"
                  r"|(?<=\bbetween )|(?<=\[\d-)|(?<=\[\d\d-))\d0s\b", re.I)
ONE_SHOT = re.compile(r"one continuous shot|no jump cuts", re.I)
_CHARACTER_REF = re.compile(r"characters/([^/]+)/[^/]+")  # an "attach" entry that is one of a character's images
_PROP_REF = re.compile(r"props/([^/]+)/[^/]+")  # an "attach" entry that is one of a prop's images
# What the restyle sentence says the clay is, searched in the whole expanded prompt: the camera skill puts the
# sentence ({RESTYLE}) at the start of the camera field.
SAYS_GREY = re.compile(r"\bgrey clay video\b", re.I)
SAYS_COLOUR = re.compile(r"\bcolou?r-coded clay\b", re.I)
# Check 9: a word that names what must not show, which Omni then draws. A contraction counts; "No. 7" (an
# abbreviation), "not only" (it adds) and a hyphenated compound ("no-nonsense") do not.
NEGATIVE = re.compile(r"(?<![\w'\u2019-])(?:(?!No\.\s*\d)(?:no|not(?!\s+(?:only|just)\b)|never|nothing|without|cannot)"
                      r"(?![\w'\u2019-])|\w+n['\u2019]t(?!\w))", re.I)
ONE_SHOT_SENTENCE = re.compile(r"One continuous shot, no jump cuts\.", re.I)
QUOTED = re.compile(r'"[^"]*"|\u201c[^\u201d]*\u201d')  # on-screen words and speech are exact text, not a description
# Variables the check skips: the locked style and the restyle sentence by name (the camera skill declares both), and
# the art designer's locked sections by heading. A character's Moving and Cannot are limits, negative by design.
EXEMPT_NAMES = {"STYLE", "RESTYLE"}
EXEMPT_HEADINGS = {"locked style", "restyle sentence", "locked description", "moving", "cannot"}
UNSCANNED = {"voice", "sound", "text"}  # SOUND may say "No music."; VOICE is speech; ON-SCREEN TEXT is exact words
# Check 10: a sentence of four or more content words that a later field says again (at least 4 shared, 60% of the
# shorter sentence). The word reading is crude on purpose ("flies" becomes "fli", "fly" stays "fly"): a missed
# restatement costs nothing, a false alarm costs the owner's trust. Do not improve it without a noise test.
BEAT_FIELDS = ("camera", "lighting", "location", "action", "sound")
BEAT_MIN, SHARED_MIN, SHARED_SHARE, BEAT_LINES = 4, 4, 0.6, 3
STOP = set("the and but for with from into onto over under out off than that this these those then until between "
           "her his she him they them their its our your you are was were has have had who what when where while "
           "not all any can will would could should one two also just only very more most some each every "
           "second seconds starts start stays stay".split())
SHOW = 4  # phrases a message lists before "and N more"
# What each kind of prompt is checked for; a family that omits a key skips that check. Today every shot is an Omni shot.
PROMPT_RULES = {"omni": {"negatives": True, "restated": True, "max_words": 1000}}
_VARIABLE = re.compile(r"\{(\w+)\}")
REWRITE = "ask the art designer to rewrite the sentence (stage 2)"


def camera_move_gap(camera: str) -> str | None:
    """What a camera field lacks once the restyle sentence is taken out: "names no camera move", or "names a move but
    no time" (a move other than holding still needs its times). None when it lacks neither. Words are read with
    single spaces between them, as `warnings` collapses them."""
    rest = RESTYLE_SENTENCE.sub(" ", camera)
    if not MOVE.search(rest):
        return "names no camera move"
    if NONSTATIC.search(rest) and not TIME.search(rest):
        return "names a move but no time"
    return None


def warnings(root: Path, spec: dict) -> list[str]:
    """The `warn  <SID>: <message>` lines for every shot in file order, its checks in number order. `spec` is as
    prompts._load returns it. A field that is not text is skipped, never an error. The film's warnings about
    clay-values.json come once, with the first Blender shot's."""
    from story_shorts.prompts import DEFAULT_ROUTE, FIELDS, _film_aspect  # lazily: prompts imports this module

    defaults, variables = spec.get("defaults", {}), spec["variables"]
    values = _values(root)
    ties = _ties(values) if values is not None and clay_values.is_colour_film(values) else None
    film_wide = list(_missing_folders(root, values)) if ties is not None else []
    out = []
    aspect = _film_aspect(root)
    for raw in spec["shots"]:
        shot = {**defaults, **raw}
        texts = {key: re.sub(r"\s+", " ", expand(shot[key], variables)).strip()
                 for key, _label in FIELDS if isinstance(shot.get(key), str)}
        route = shot.get("route", DEFAULT_ROUTE)
        messages = list(_problems(shot, texts, route))
        if route == "blender":
            messages += _clay_problems(root, raw["id"], shot, texts, values, ties) + film_wide
            film_wide = []
        # the built prompt ends a blender shot's camera field with the portrait sentence (#40): its words count (#44)
        built = {**texts, "camera": frame_sentence.add_to_camera(texts["camera"], aspect)} \
            if route == "blender" and "camera" in texts else texts
        messages += _wording_problems(shot, texts, variables, spec.get("variable_refs", {}), prompt_family(root, shot),
                                      built, spec.get("variable_files", {}))
        out += [f"warn  {raw['id']}: {message}" for message in messages]
    return out


def prompt_family(root: Path, shot: dict) -> str:
    """Which PROMPT_RULES entry applies to the shot. Today every shot is an Omni shot."""
    return "omni"


def _clean(text: str) -> str:
    """`text` without what the wording checks leave alone: the restyle sentence, the one-shot sentence, quoted words."""
    for pattern in (RESTYLE_SENTENCE, ONE_SHOT_SENTENCE, QUOTED):
        text = pattern.sub(" ", text)
    return text


def _phrases(text: str) -> list[str]:
    """Each negative in `text` with up to four words after it, cut at the end of its clause."""
    text, found = _clean(text), []
    for m in NEGATIVE.finditer(text):
        clause = re.split(r"[.,;:!?]", text[m.start():], maxsplit=1)[0]
        found.append(" ".join(clause.split()[:5]))
    return found


def _wording_problems(shot: dict, texts: dict, variables: dict, refs: dict, family: str,
                      built: dict | None = None, files: dict | None = None) -> list[str]:
    """Checks 9 to 11 on one shot, each only for a family whose PROMPT_RULES switch it on. 9: a negative in a field
    other than VOICE, SOUND and ON-SCREEN TEXT, one message per field and origin (the shot's own text, or one
    variable) listing up to four phrases. 10: a beat said in two fields. 11: a prompt over the word limit."""
    rules = PROMPT_RULES.get(family, {})
    return ((_negatives(shot, variables, refs, files or {}) if rules.get("negatives") else [])
            + (_restated_beats(shot, variables) if rules.get("restated") else [])
            + (_length_problem(built or texts, shot, variables, rules["max_words"]) if rules.get("max_words") else []))


def _negatives(shot: dict, variables: dict, refs: dict, files: dict) -> list[str]:
    """`files`: the file each plain variable is defined in (None: shots.json's own "variables")."""
    from story_shorts.prompts import DEFAULT_VARIABLES_FROM, FIELDS  # lazily: prompts imports this module

    out = []
    for key, _label in FIELDS:
        raw = shot.get(key)
        if key in UNSCANNED or not isinstance(raw, str):
            continue
        known = [n for n in dict.fromkeys(_VARIABLE.findall(raw)) if isinstance(variables.get(n), str)]
        origins = [("the shot's own text", raw, None, None)]
        for name in known:
            ref = refs.get(name)
            heading = ref.partition("#")[2].strip().lower() if ref else ""
            if name not in EXEMPT_NAMES and heading not in EXEMPT_HEADINGS:
                origins.append((f"{{{name}}}", variables[name], ref, files.get(name, DEFAULT_VARIABLES_FROM)))
        for origin, text, ref, file in origins:
            found = _phrases(text)
            if not found:
                continue
            shown = ", ".join(f'"{p}"' for p in found[:SHOW])
            shown += f", and {len(found) - SHOW} more" if len(found) > SHOW else ""
            if ref is None and origin.startswith("{"):
                file = file or "shots.json"
                where, fix = f"{origin} ({Path(file).name})", f"reword it in {file}"
            elif ref is None:
                where, fix = origin, "reword it in shots.json"
            else:
                where, fix = f"{origin} ({ref[1:]})", "ask the art designer to reword it there"
            example = "her mouth is a closed line" if origin.startswith("the") else "the bulb is off"
            out.append(f'{key} has a negative in {where}: {shown}; say the state you want ("{example}") and '
                       f"{fix} (Omni draws what a negative names)")
    return out


def _words_of(sentence: str) -> set[str]:
    """The content words of a sentence: lowercase letters, three or more, not in STOP, with an ing, ed, es or s
    taken off when three or more letters remain."""
    found = set()
    for word in re.findall(r"[a-z]+", sentence.lower()):
        if len(word) < 3 or word in STOP:
            continue
        for end in ("ing", "ed", "es", "s"):
            if word.endswith(end) and len(word) - len(end) >= 3:
                word = word[:-len(end)]
                break
        found.add(word)
    return found


def _beats(raw: str, variables: dict) -> list[tuple[str, set[str]]]:
    """The shot's own sentences in a field (every known variable cut out, quoted and exempt sentences removed) that
    have four or more content words: (sentence, its words). Sentences end at . ! or ? before a space or the end,
    so "2.6 s" stays inside one."""
    own = _VARIABLE.sub(lambda m: "" if isinstance(variables.get(m.group(1)), str) else m.group(0), raw)
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(_clean(own).split()))
    return [(s.rstrip(".!? "), w) for s in sentences if len(w := _words_of(s)) >= BEAT_MIN]


def _restated_beats(shot: dict, variables: dict) -> list[str]:
    """Check 10: for each beat of a later field that an earlier field already gave."""
    seen: list[tuple[str, set[str]]] = []  # (field, words) of the earlier fields' beats
    out = []
    for key in BEAT_FIELDS:
        raw = shot.get(key)
        if not isinstance(raw, str):
            continue
        beats = _beats(raw, variables)
        for sentence, words in beats:
            for field, earlier in seen:
                shared = len(words & earlier)
                if shared >= SHARED_MIN and shared >= SHARED_SHARE * min(len(words), len(earlier)):
                    out.append(f'{key} restates a beat given in {field}: "{sentence}"; say each beat once, in the '
                               "field it belongs to (Google: overly descriptive prompts can lead to unintended "
                               "changes)")
                    break
        seen += [(key, words) for _s, words in beats]
    return out[:BEAT_LINES]


def _length_problem(texts: dict, shot: dict, variables: dict, limit: int) -> list[str]:
    """Check 11: the prompt as `story-shorts prompts` builds it (labels count) is over `limit` words."""
    from story_shorts.prompts import FIELDS  # lazily: prompts imports this module

    total = sum(len(f"{label}: {texts[key]}".split()) for key, label in FIELDS if key in texts)
    if total <= limit:
        return []
    pasted: Counter = Counter()
    for key, _label in FIELDS:
        raw = shot.get(key)
        for name in _VARIABLE.findall(raw) if isinstance(raw, str) else []:
            if isinstance(variables.get(name), str):
                pasted[name] += len(variables[name].split())
    pasted_words = sum(pasted.values())
    own = total - pasted_words
    head = f"the prompt is {total:,} words (own text {own:,}, pasted {pasted_words:,}"
    if own >= pasted_words:
        return [f"{head}). Google warns that overly descriptive prompts can lead to unintended changes. "
                "Say each beat once and drop what the references already show."]
    biggest = ", ".join(f"{{{name}}} {n:,}" for name, n in pasted.most_common(3))
    return [f"{head}: {biggest}). Ask the art designer to shorten those paragraphs; the camera pastes them as written."]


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
               "Google's guide allows two, up to three images each (the plugin still sends up to 6); "
               "the camera skill says to keep each character's sheet and pose and take one 360p test first")


def _values(root) -> dict | None:
    """clay-values.json, or None when it is missing or unreadable, or its rules are not a list of objects: checks 7
    and 8 then skip what they would read from it, quietly, as clay_check.make_ctx skips a missing file."""
    try:
        values = clay_values.load(Path(root) / clay_values.VALUES)
    except (ProjectError, OSError, ValueError):
        return None
    rules = values.get("rules")
    return values if isinstance(rules, list) and all(isinstance(r, dict) for r in rules) else None


def _clay_kind(root, sid: str, values: dict | None) -> str | None:
    """"colour" or "grey": what the shot's clay.json records (no clay_kind key is grey), else, when the clay is not
    rendered yet or its clay.json cannot be read, what the values file makes. None when there is neither."""
    try:
        data = json.loads(clay.clay_paths(root, sid).json.read_text(encoding="utf-8"))
    except (ProjectError, OSError, ValueError):
        data = None
    if isinstance(data, dict):
        return clay.clay_kind(data)
    if values is None:
        return None
    return "colour" if clay_values.is_colour_film(values) else "grey"


def _ties(values: dict) -> dict:
    """{"character": {folder: colour}, "prop": {folder: colour}} from the rules that carry a palette colour and a
    character or prop folder; for a folder named twice the first rule wins, as it does for an object."""
    ties: dict = {"character": {}, "prop": {}}
    for rule in values["rules"]:
        colour = rule.get("colour")
        if not (isinstance(colour, str) and colour in clay_values.PALETTE):
            continue
        for key, by in ties.items():
            if isinstance(rule.get(key), str):
                by.setdefault(rule[key], colour)
    return ties


def _missing_folders(root, values: dict):
    """A rule's character or prop that has no folder in 02_references: once per film."""
    for rule in values["rules"]:
        for key, base in (("character", folders.CHARACTERS), ("prop", folders.PROPS)):
            name = rule.get(key)
            if isinstance(name, str) and name and not (Path(root) / base / name).is_dir():
                yield (f'clay-values.json rule "{rule.get("match")}" names {key} {name}, '
                       f"which has no folder {base}/{name}")


def _clay_problems(root, sid: str, shot: dict, texts: dict, values: dict | None, ties: dict | None) -> list[str]:
    """Checks 7 and 8 on one Blender shot. 7: the restyle sentence says grey clay on colour clay, or colour-coded
    clay on grey clay. 8 (`ties` is None unless this is a colour film; skipped for a shot whose own clay is grey):
    each of the shot's characters and props that a rule gives a colour needs a tie-line in the action with that
    colour ("The red figure is Mira")."""
    out = []
    kind, whole = _clay_kind(root, sid, values), " ".join(texts.values())
    if kind == "colour" and SAYS_GREY.search(whole):
        out.append(f"the clay is colour-coded but the restyle sentence says grey clay; {REWRITE}")
    elif kind == "grey" and SAYS_COLOUR.search(whole):
        # In a colour film the sentence is right and this shot's clay predates the switch: a render records colour.
        fix = (f"the film is colour now, so have layout render the clay again with `story-shorts clay {sid}` "
               "(stage 9) and the user approve it again") if ties is not None else REWRITE
        out.append(f"the clay is grey but the restyle sentence says colour-coded clay; {fix}")
    action = texts.get("action")
    if ties is None or action is None or kind == "grey":  # a grey shot: check 7 says to render it again
        return out
    attach = shot.get("attach")
    entries = [e for e in attach if isinstance(e, str)] if isinstance(attach, list) else []
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # shot_characters prints its own notes
            cast = clay._shot_character_names(root, sid)
    except (ProjectError, OSError, ValueError):
        cast = []
    shown = {"character": cast + [m.group(1) for e in entries if (m := _CHARACTER_REF.fullmatch(e))],
             "prop": [d.name for d in named_props(root, action)]
             + [m.group(1) for e in entries if (m := _PROP_REF.fullmatch(e))]}
    for key, base, display in (("character", folders.CHARACTERS, _display_name),
                               ("prop", folders.PROPS, prop_display_name)):
        for folder in dict.fromkeys(shown[key]):
            colour = ties[key].get(folder)
            if colour is None:
                continue
            try:
                heading = display(Path(root) / base / folder)
            except (OSError, ValueError):
                heading = ""
            name = heading or re.sub(r"[-_]+", " ", folder)
            found = _tie_line_colours(action, [folder, heading])
            if not found:
                out.append(f'action has no "The {colour} ... is {name}" tie-line for {name} '
                           f"({colour} in clay-values.json)")
            elif not any(colour in colours for colours in found):
                out.append(f"action calls {name}'s shape {found[0][0]}, but clay-values.json makes it {colour}")
    return out


def _tie_line_colours(action: str, names: list[str]) -> list[list[str]]:
    """The palette colours of each tie-line in `action` for a character or prop called any of `names` (a folder
    name's - and _ read as spaces). A tie-line: "the", one to four words, "is" or "are", then the name within 40
    characters with no . or : and no other is or are between ("The small red ball is the compass"). A match whose
    words hold no palette colour ("The old door is next to Mira") is left out. Matches may overlap, so one never
    hides the next."""
    pattern = "|".join(_words(n) for n in names if re.search(r"\w", n))
    if not pattern:
        return []
    tie = re.compile(rf"\bthe\b(?=((?:\s+[\w-]+){{1,4}}?)\s+(?:is|are)\b"
                     rf"(?:(?!\b(?:is|are)\b)[^.:]){{0,40}}?\b(?:{pattern})\b)", re.I)
    found = ([w.lower() for w in m.group(1).split() if w.lower() in clay_values.PALETTE] for m in tie.finditer(action))
    return [colours for colours in found if colours]
