"""The group check (check_group.py): the free cut flags, the review of the whole grouped take, the report."""
import json

import pytest
from PIL import Image

from conftest import spend_lines
from fakes import FakeReviewer
from helpers import make_clip, make_color_clip
from helpers_look import colour_script, location, refs, style_md
from story_shorts import check_group as cg
from story_shorts import look_light
from story_shorts.project import ProjectError
from story_shorts.shotfile import piece_note
from test_shot import build_film, film_with_shots  # noqa: F401

pytestmark = pytest.mark.ffmpeg

REPLY = {"verdict": "keep", "score": 8, "summary": "holds", "issues": [
    {"t": 1.0, "category": "position", "severity": "high", "what": "the lamp is on the other side", "between": "S01/S02"},
    {"t": 2.5, "category": "identity", "severity": "low", "what": "hat paler"}]}
PROMPT = "ONE TAKE: 3 s, 3 shots.\nSTYLE: soft clay look\nLIGHTING: warm lamp\n0-1s: SHOT & CAMERA: push."


def _png(path, color=(9, 9, 9)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 40), color).save(path)


def _group(root, colors=("red", "red", "red"), cuts=((1.0, 1.0), (2.0, 2.0)), found=(True, True), gid="G01", run="R01", total=3.0):
    """A grouped take of S01..S03 (one second each) as the split leaves it: the whole clip, a clip and a Takes row for
    each piece, G01.md and the sidecar. `cuts`: (planned_s, found_s) of the two cuts."""
    gen = root / "06_generations"
    make_clip(gen / "_groups" / f"{gid}_{run}_360p.mp4", seconds=total)
    ids = ["S01", "S02", "S03"]
    pieces = []
    for i, (sid, colour) in enumerate(zip(ids, colors)):
        make_color_clip(gen / f"{sid}_T01_360p.mp4", colour, seconds=1.0)
        a = 0.0 if i == 0 else cuts[i - 1][1]
        b = total if i == 2 else cuts[i][1]
        pa = 0.0 if i == 0 else cuts[i - 1][0]
        pb = total if i == 2 else cuts[i][0]
        note = piece_note(gid, run, i + 1, 3, a, b, pa, pb)
        f = root / "05_prompts" / f"{sid}.md"
        f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + f"\n| T01 | 360p |  | {note}, api |\n", encoding="utf-8")
        pieces.append({"shot": sid, "take": "T01", "from_s": a, "to_s": b, "planned_s": pb - pa, "length_s": b - a,
                       "trim_s": None})
    (root / "05_prompts" / f"{gid}.md").write_text(
        f"# {gid} · 3s · Frames→Video (group of 3: S01, S02, S03)\n\n"
        "**Group:** S01 0-1s · S02 1-2s · S03 2-3s\n**Attach:** `02_references/hero.png`\n\n"
        f"## Prompt (20 words)\n\n```\n{PROMPT}\n```\n\n## Runs\n\n| Run | Res | Pieces | Notes |\n|---|---|---|---|\n",
        encoding="utf-8")
    side = {"group": gid, "run": run, "res": "360p", "clip": f"06_generations/_groups/{gid}_{run}_360p.mp4",
            "job": "j", "cost_usd": 0.3, "seconds": total,
            "cuts": [{"after": ids[i], "before": ids[i + 1], "planned_s": cuts[i][0], "found_s": cuts[i][1],
                      "found": found[i], "step": 30.0} for i in range(2)], "pieces": pieces}
    (gen / "_groups" / f"{gid}_{run}_360p.json").write_text(json.dumps(side), encoding="utf-8")
    return side


def _report(root, item="G01_R01"):
    return json.loads((root / "qc" / "groups" / f"{item}.json").read_text(encoding="utf-8"))


def _cats(root, item="G01_R01"):
    return [(f["category"], f["severity"]) for f in _report(root, item)["flags"]]


def test_the_check_reads_the_sidecar_and_writes_the_report_files(film_with_shots):
    _group(film_with_shots)
    paths = cg.check_group(film_with_shots, "G01", local_only=True)
    assert paths == [film_with_shots / "qc" / "groups" / "G01_R01.md"]
    data = _report(film_with_shots)
    assert data["clip"].endswith("G01_R01_360p.mp4") and len(data["cuts"]) == 2 and len(data["pieces"]) == 3
    assert (film_with_shots / "qc" / "groups" / "G01_R01.json").exists()


def test_a_cut_06s_off_its_plan_is_a_timing_flag_and_05s_is_not(film_with_shots):
    _group(film_with_shots, cuts=((1.0, 1.6), (2.0, 2.5)))
    cg.check_group(film_with_shots, "G01", local_only=True)
    texts = [f["text"] for f in _report(film_with_shots)["flags"] if f["category"] == "timing"]
    assert len(texts) == 1 and "between S01 and S02 landed at 1.6 s" in texts[0] and "0.6 s after its plan" in texts[0]


def test_a_cut_not_found_is_a_timing_flag(film_with_shots):
    _group(film_with_shots, found=(True, False))
    cg.check_group(film_with_shots, "G01", local_only=True)
    flags = [f for f in _report(film_with_shots)["flags"] if f["category"] == "timing"]
    assert len(flags) == 1 and flags[0]["severity"] == "medium" and "no cut found near its plan" in flags[0]["text"]


def test_cuts_on_their_plan_have_no_timing_flag(film_with_shots):
    _group(film_with_shots)
    cg.check_group(film_with_shots, "G01", local_only=True)
    assert "timing" not in {c for c, _ in _cats(film_with_shots)}


def test_a_colour_jump_at_a_cut_adds_the_look_and_light_flags_of_look_light(film_with_shots):
    _group(film_with_shots, colors=("red", "blue", "blue"))
    cg.check_group(film_with_shots, "G01", local_only=True)
    flags = [f for f in _report(film_with_shots)["flags"] if f["category"] in ("look", "light")]
    assert flags and all("at the cut between S01 and S02" in f["text"] for f in flags)
    assert {f["category"]: f["severity"] for f in flags} == {"light": "high", "look": "medium"}  # a 20 L* jump
    from story_shorts.review import imread
    from story_shorts import media
    a = imread(media.last_frame(film_with_shots / "06_generations" / "S01_T01_360p.mp4", film_with_shots / "a.png"))
    b = imread(media.frame_at(film_with_shots / "06_generations" / "S02_T01_360p.mp4", film_with_shots / "b.png", 0.0))
    want = look_light.compare(film_with_shots, look_light.read_spec(film_with_shots), "S01", "S02", a, b, at=1.0,
                              where="at the cut between S01 and S02")
    assert sorted(f["text"] for f in flags) == sorted(f.text for f in want.flags)
    assert any("tone shift" in n for n in _report(film_with_shots)["notes"])


def test_a_change_the_colour_script_plans_is_not_flagged(film_with_shots):
    _group(film_with_shots, colors=("red", "blue", "blue"))
    colour_script(film_with_shots, [("S01", "warm", "start", ""), ("S02", "cool", "change", "place")],
                  {"warm": "warm grade", "cool": "cool grade"})
    cg.check_group(film_with_shots, "G01", local_only=True)
    assert not [f for f in _report(film_with_shots)["flags"] if f["category"] in ("look", "light")]
    assert any("colour script: place change at S02" in n for n in _report(film_with_shots)["notes"])


def test_a_missing_piece_clip_skips_its_cut_with_a_note(film_with_shots):
    _group(film_with_shots, colors=("red", "blue", "blue"))
    (film_with_shots / "06_generations" / "S02_T01_360p.mp4").unlink()
    cg.check_group(film_with_shots, "G01", local_only=True)
    notes = _report(film_with_shots)["notes"]
    assert any("S02_T01_360p.mp4 is missing" in n for n in notes)
    assert not [f for f in _report(film_with_shots)["flags"] if f["category"] in ("look", "light")]


def _review(root, **kw):
    _png(root / "02_references" / "hero.png")
    _group(root, **kw)
    rev = FakeReviewer(REPLY)
    cg.check_group(root, "G01", reviewer=rev)
    return rev


def test_the_review_legend_lists_stills_close_ups_references_and_sheets_in_order(film_with_shots):
    root = film_with_shots
    sheet = root / "02_references" / "characters" / "pip_robot"
    _png(sheet / "character-sheet.png")
    _png(sheet / "pose-sheet.png")
    f = root / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    spec["shots"][1]["action"] = "The pip_robot walks."
    f.write_text(json.dumps(spec), encoding="utf-8")
    rev = _review(root, cuts=((2.0, 2.0), (4.0, 4.0)), total=6.0)
    images, prompt = rev.calls[0]
    legend = [ln.split(". ", 1)[1] for ln in prompt.splitlines() if ln[:1].isdigit() and ". " in ln[:4]]
    assert len(images) == len(legend)
    kinds = [("GROUP" if t.startswith("GROUP") else "CUT" if t.startswith("CUT") else "REF" if t.startswith("REFERENCES")
              else "SHEET" if t.startswith("CHARACTER") else "other") for t in legend]
    assert kinds == sorted(kinds, key=["GROUP", "CUT", "REF", "SHEET", "other"].index)
    assert kinds.count("GROUP") == 9 and kinds.count("CUT") >= 8 and kinds.count("REF") == 1 and kinds.count("SHEET") == 1
    assert legend[0] == "GROUP S01 (0-2 s) at 0.5 s" and legend[1] == "GROUP S01 (0-2 s) at 1.0 s"
    assert legend[8] == "GROUP S03 (4-6 s) at 5.5 s"
    assert "pip_robot/pose-sheet.png" in legend[-1]


def test_the_prompt_holds_the_group_text_the_identity_sentence_and_the_cut_list(film_with_shots):
    rev = _review(film_with_shots)
    prompt = rev.calls[0][1]
    assert "STYLE: soft clay look" in prompt and "LIGHTING: warm lamp" in prompt
    assert "compare the first shot's stills (S01) with the last shot's stills (S03)" in prompt
    assert "- S01 to S02: planned at 1 s, found at 1 s" in prompt and "- S02 to S03: planned at 2 s" in prompt
    assert "POSITION AND SCREEN DIRECTION" in prompt and "screen direction" in prompt
    assert "Compare the shots with each other, not only with the references" in prompt
    from story_shorts.check_clip import look_light_text
    assert look_light_text(None) in prompt


def test_the_style_frame_mood_key_and_colour_key_images_are_in_the_review_when_the_files_exist(film_with_shots):
    root = film_with_shots
    style_md(root)
    location(root, "attic", {"Dusk": "Orange light.", "Night": "Blue light."})
    refs(root, {"DUSK": "@02_references/locations/attic/location.md#Dusk"})
    colour_script(root, [("S01", "warm", "start", "")], {"warm": "warm grade"})
    _png(root / look_light.STYLE_FRAME)
    _png(root / "02_references/locations/attic/color-keys.png")
    _png(root / look_light.COLOUR_KEY_DIR / "warm.png")
    f = root / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    for s in spec["shots"]:
        s.update(scene="attic", mood="warm", lighting="{DUSK}")
    spec["shots"][2]["mood"] = "cold"
    f.write_text(json.dumps(spec), encoding="utf-8")
    rev = _review(root)
    images, prompt = rev.calls[0]
    legend = [ln for ln in prompt.splitlines() if ln[:1].isdigit() and ". " in ln[:4]]
    assert len(images) == len(legend)
    assert sum("STYLE FRAME" in t for t in legend) == 1 and sum("MOOD KEY image (warm)" in t for t in legend) == 1
    assert sum("LOCATION COLOUR KEYS" in t for t in legend) == 1
    assert 'The shot\'s MOOD KEY is its grade on top of the base look: "warm grade"' in prompt
    assert 'Shot S03 has mood key "cold" and light state "Dusk".' in prompt
    assert set(_report(root)["look"]["images"]) == {look_light.STYLE_FRAME, "02_references/style/colour-script/warm.png",
                                                    "02_references/locations/attic/color-keys.png"}


def test_one_spend_line_for_the_group_review_none_for_local_only(film_with_shots):
    root = film_with_shots
    _review(root)
    assert [(s["item"], s["usd"]) for s in spend_lines(root)] == [("G01_R01", 0.01)]
    cg.check_group(root, "G01", local_only=True)
    assert len(spend_lines(root)) == 1


def test_local_only_keeps_a_stored_verdict(film_with_shots):
    root = film_with_shots
    _review(root)
    before = _report(root)
    cg.check_group(root, "G01", local_only=True)
    after = _report(root)
    assert after["review"] == before["review"] and after["adjusted_verdict"] == before["adjusted_verdict"]
    assert any("stored review verdict is kept" in n for n in after["notes"])


def test_adjusted_verdict_turns_keep_into_fix_with_a_high_flag(film_with_shots):
    root = film_with_shots
    _review(root)
    data = _report(root)
    assert data["review"]["verdict"] == "keep" and data["adjusted_verdict"] == "fix"
    assert "1 high flag(s) remain" in data["verdict_change_reason"]
    assert data["summary"].startswith("fix 8/10")
    assert any(f["text"].startswith("(between S01/S02)") for f in data["flags"])


def test_a_review_error_is_reported_and_billed_only_when_billed(film_with_shots):
    root = film_with_shots
    _png(root / "02_references" / "hero.png")
    _group(root)
    cg.check_group(root, "G01", reviewer=FakeReviewer(RuntimeError("boom")))
    assert _report(root)["review"]["verdict"] == "error" and _report(root)["review"]["billed"] is False
    assert spend_lines(root) == []
    from story_shorts.review import ReviewFailed
    cg.check_group(root, "G01", reviewer=FakeReviewer(ReviewFailed("bad json", billed=True)))
    assert len(spend_lines(root)) == 1 and _report(root)["review"]["billed"] is True


def test_pending_runs(film_with_shots):
    root = film_with_shots
    assert cg.pending_runs(root, False) == []
    _group(root)
    assert cg.pending_runs(root, False) == [("G01", "R01")]
    assert cg.pending_runs(root, True) == [("G01", "R01")]
    cg.check_group(root, "G01", local_only=True)
    assert cg.pending_runs(root, True) == [] and cg.pending_runs(root, False) == [("G01", "R01")]


def test_the_newest_run_is_checked_by_default(film_with_shots):
    root = film_with_shots
    _group(root)
    make_clip(root / "06_generations" / "_groups" / "G01_R02_360p.mp4", seconds=3.0)
    side = json.loads((root / "06_generations/_groups/G01_R01_360p.json").read_text(encoding="utf-8"))
    side["run"] = "R02"
    side["clip"] = "06_generations/_groups/G01_R02_360p.mp4"
    (root / "06_generations/_groups/G01_R02_360p.json").write_text(json.dumps(side), encoding="utf-8")
    assert cg.check_group(root, "G01", local_only=True) == [root / "qc" / "groups" / "G01_R02.md"]
    with pytest.raises(ProjectError, match="no run R09"):
        cg.check_group(root, "G01", "R09", local_only=True)


def test_a_run_id_is_matched_by_its_number_not_its_width(film_with_shots):
    root = film_with_shots
    _group(root)
    assert cg.check_group(root, "G01", "R1", local_only=True) == [root / "qc" / "groups" / "G01_R01.md"]


def test_dry_run_prints_one_review_call_and_sends_nothing(film_with_shots, capsys):
    root = film_with_shots
    _group(root)
    assert cg.check_group(root, "G01", dry_run=True) == []
    out = capsys.readouterr().out
    assert "check  G01_R01" in out and "1 review call(s)" in out and "dry run: nothing sent" in out
    assert not (root / "qc" / "groups" / "G01_R01.json").exists() and spend_lines(root) == []


def test_the_schema_and_categories_have_no_limit_of_their_own():
    assert cg.GROUP_CATEGORIES == ["identity", "look", "light", "position", "screen_direction", "other"]
    assert cg.SCHEMA["properties"]["issues"]["items"]["properties"]["category"]["enum"] == cg.GROUP_CATEGORIES
    assert "between" in cg.SCHEMA["properties"]["issues"]["items"]["properties"]
    assert not [n for n in dir(cg) if n.startswith("PROVISIONAL")]
