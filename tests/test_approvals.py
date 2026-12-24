import hashlib
import json

import pytest
from PIL import Image

from story_shorts.approvals import FRAMES, approve, is_approved
from story_shorts.cli import main
from story_shorts.project import ProjectError


def _frames(film, *, with_image=True):
    out = film / "04_frames" / "S01_start.png"
    if with_image:
        Image.new("RGB", (90, 160), (5, 6, 7)).save(out)
    (film / FRAMES).write_text(json.dumps({"note": "café", "jobs": [
        {"id": "S01_start", "out": "04_frames/S01_start.png", "prompt": "the porch"},
        {"id": "S02_start", "out": "04_frames/S02_start.png", "prompt": "the gate"}]}), encoding="utf-8")
    return out


def test_approve_frame(film):
    img = _frames(film)
    assert "S01_start" in approve(film, "S01_start")
    raw = (film / FRAMES).read_bytes()
    data = json.loads(raw)
    job = data["jobs"][0]
    assert job["status"] == "approved"
    assert job["approved_hash"] == hashlib.sha256(img.read_bytes()).hexdigest()
    assert "status" not in data["jobs"][1] and data["note"] == "café"
    assert b"\r\n" not in raw and "café".encode("utf-8") in raw
    assert is_approved(job, film)
    Image.new("RGB", (90, 160), (9, 9, 9)).save(img)
    assert not is_approved(job, film)  # the image changed after approval


def test_approve_frame_needs_the_image(film):
    _frames(film, with_image=False)
    with pytest.raises(ProjectError, match="04_frames/S01_start.png"):
        approve(film, "S01_start")


def test_approve_unknown_id_raises(film):
    _frames(film)
    with pytest.raises(ProjectError, match="S01_start, S02_start"):
        approve(film, "P9")


def test_approve_clay_needs_a_render(film):
    with pytest.raises(ProjectError, match="S04 has no clay yet; run story-shorts clay S04"):
        approve(film, "S04:clay")


def test_approve_cli(film, monkeypatch, capsys):
    _frames(film)
    monkeypatch.chdir(film)
    assert main(["approve", "S01_start"]) == 0
    assert "approved S01_start" in capsys.readouterr().out
    assert main(["approve", "P7"]) == 2


# --- frame_problems / frame_states: are the frames a shot sends the ones the user approved? ---

def _three_frames(film):
    """S01_start approved, S02_start made but never approved, S03_start approved and then replaced."""
    for name, shade in (("S01_start", 5), ("S02_start", 6), ("S03_start", 7)):
        Image.new("RGB", (90, 160), (shade, 6, 7)).save(film / "04_frames" / f"{name}.png")
    (film / FRAMES).write_text(json.dumps({"jobs": [
        {"id": n, "out": f"04_frames/{n}.png", "prompt": "p"} for n in ("S01_start", "S02_start", "S03_start")]}),
        encoding="utf-8")
    approve(film, "S01_start")
    approve(film, "S03_start")
    Image.new("RGB", (90, 160), (200, 200, 200)).save(film / "04_frames" / "S03_start.png")


def test_frame_problems_names_unapproved_and_changed_frames(film):
    from story_shorts.approvals import frame_problems

    _three_frames(film)
    paths = [film / "04_frames" / f"{n}.png" for n in ("S01_start", "S02_start", "S03_start")]
    assert frame_problems(film, paths) == [
        ("S02_start", "04_frames/S02_start.png", "not approved"),
        ("S03_start", "04_frames/S03_start.png", "changed after it was approved")]


def test_frame_problems_does_not_judge_an_image_no_job_lists(film):
    from story_shorts.approvals import frame_problems

    _three_frames(film)
    Image.new("RGB", (90, 160)).save(film / "04_frames" / "hand_made.png")
    assert frame_problems(film, [film / "04_frames" / "hand_made.png"]) == []


def test_frame_problems_without_a_frames_file_is_empty(film):
    from story_shorts.approvals import frame_problems

    assert frame_problems(film, [film / "04_frames" / "x.png"]) == []


def test_frame_states_lists_what_status_reports(film):
    from story_shorts.approvals import frame_states

    _three_frames(film)
    assert frame_states(film) == (["S02_start"], ["S03_start"])  # unapproved, changed after approval


def test_frame_states_ignores_a_job_with_no_image_yet(film):
    from story_shorts.approvals import frame_states

    (film / FRAMES).write_text(json.dumps({"jobs": [{"id": "a", "out": "04_frames/a.png", "prompt": "p"}]}),
                               encoding="utf-8")
    assert frame_states(film) == ([], [])


# --- inputs: an approval records what the frame was built from ---

MIRA_MD = "02_references/characters/mira/character.md"


def _character_frames(film):
    """S01_start names mira and attaches a reference image; S02_start names pip. Both approved."""
    from cast import write_character

    write_character(film, "mira")
    write_character(film, "pip")
    Image.new("RGB", (30, 30), (1, 1, 1)).save(film / "04_frames" / "pose.png")
    for n in ("S01_start", "S02_start"):
        Image.new("RGB", (90, 160), (5, 6, 7)).save(film / "04_frames" / f"{n}.png")
    (film / FRAMES).write_text(json.dumps({"jobs": [
        {"id": "S01_start", "out": "04_frames/S01_start.png", "prompt": "mira on the porch",
         "refs": ["04_frames/pose.png"]},
        {"id": "S02_start", "out": "04_frames/S02_start.png", "prompt": "pip at the gate"}]}), encoding="utf-8")
    approve(film, "S01_start")
    approve(film, "S02_start")


def test_approving_a_frame_records_its_inputs(film):
    _character_frames(film)
    jobs = {j["id"]: j for j in json.loads((film / FRAMES).read_text(encoding="utf-8"))["jobs"]}
    inputs = jobs["S01_start"]["inputs"]
    sections = ("Locked description", "Proportions", "Moving", "Cannot", "User notes", "Never changes")
    assert {f"{MIRA_MD}#{s}" for s in sections} <= set(inputs)
    assert inputs[f"{MIRA_MD}#Never changes"] != "absent"
    assert "04_frames/pose.png" in inputs
    assert not any("pip" in k for k in inputs)
    assert all("mira" not in k for k in jobs["S02_start"]["inputs"])


def test_editing_a_rule_flags_the_frames_that_name_the_character(film):
    from cast import edit_rule
    from story_shorts.approvals import frame_problems, frame_review, frame_states

    _character_frames(film)
    edit_rule(film, "mira", "at most 45 degrees", "at most 30 degrees")
    assert frame_review(film) == [f"S01_start frame: Moving in {MIRA_MD} changed since the approval"
                                  "; have the reviewer check it against the change, then, after the user's yes, approve it again "
                                  "(story-shorts approve S01_start)"]
    assert frame_states(film) == ([], [])  # not unapproved, not changed: its own image is the approved one
    problems = frame_problems(film, [film / "04_frames" / "S01_start.png", film / "04_frames" / "S02_start.png"])
    assert [p[0] for p in problems] == ["S01_start"] and "Moving in" in problems[0][2]
    approve(film, "S01_start")  # approving again records the new inputs
    assert frame_review(film) == [] and frame_problems(film, [film / "04_frames" / "S01_start.png"]) == []


def test_rewrapping_a_rule_flags_no_frame(film):
    from cast import edit_rule
    from story_shorts.approvals import frame_review

    _character_frames(film)
    edit_rule(film, "mira", "- the head turns at most 45 degrees from the body.",
              "- the head turns\n   at most 45 degrees\nfrom the body.")
    assert frame_review(film) == []


def test_a_changed_reference_image_flags_the_frame(film):
    from story_shorts.approvals import frame_review

    _character_frames(film)
    Image.new("RGB", (30, 30), (200, 1, 1)).save(film / "04_frames" / "pose.png")
    assert frame_review(film) == ["S01_start frame: 04_frames/pose.png changed since the approval; have the "
                                  "reviewer check it against the change, then, after the user's yes, approve it again "
                                  "(story-shorts approve S01_start)"]


def test_a_crop_frames_source_is_an_input(film):
    from story_shorts.approvals import frame_review

    Image.new("RGB", (90, 160), (9, 9, 9)).save(film / "04_frames" / "wide.png")
    Image.new("RGB", (40, 60), (5, 6, 7)).save(film / "04_frames" / "S03_end.png")
    (film / FRAMES).write_text(json.dumps({"jobs": [
        {"id": "S03_end", "out": "04_frames/S03_end.png", "prompt": "",
         "crop": {"image": "04_frames/wide.png", "box": [0, 0, 40, 60]}}]}), encoding="utf-8")
    approve(film, "S03_end")
    job = json.loads((film / FRAMES).read_text(encoding="utf-8"))["jobs"][0]
    assert "04_frames/wide.png" in job["inputs"]
    Image.new("RGB", (90, 160), (200, 9, 9)).save(film / "04_frames" / "wide.png")
    assert frame_review(film) == ["S03_end frame: 04_frames/wide.png changed since the approval; have the "
                                  "reviewer check it against the change, then, after the user's yes, approve it again "
                                  "(story-shorts approve S03_end)"]


def test_a_frame_approved_without_a_record_is_left_alone(film):
    from cast import edit_rule
    from story_shorts.approvals import frame_problems, frame_review

    _character_frames(film)
    data = json.loads((film / FRAMES).read_text(encoding="utf-8"))
    for j in data["jobs"]:
        del j["inputs"]  # approved by an older story-shorts
    (film / FRAMES).write_text(json.dumps(data), encoding="utf-8")
    edit_rule(film, "mira", "at most 45 degrees", "at most 30 degrees")
    assert frame_review(film) == []
    assert frame_problems(film, [film / "04_frames" / "S01_start.png"]) == []


# ---------------------------------------------------------------- a '#' in an input key

def test_a_file_name_with_a_hash_is_a_file_not_a_section(film):
    from story_shorts import approvals

    ref = film / "02_references" / "mira #2.png"
    ref.write_bytes(b"first")
    rec = approvals.record_inputs(film, ["02_references/mira #2.png"])
    assert rec["02_references/mira #2.png"] == hashlib.sha256(b"first").hexdigest()  # not "absent"
    assert approvals.review_reasons(film, rec) == []
    ref.write_bytes(b"second")
    assert approvals.review_reasons(film, rec) == ["02_references/mira #2.png changed since the approval"]


def test_only_a_markdown_file_and_a_known_section_make_a_section_key(film):
    from story_shorts import approvals

    assert approvals._describe("a/character.md#Moving") == "Moving in a/character.md"
    assert approvals._describe("a/notes.md#Chapter 2") == "a/notes.md#Chapter 2"  # not one of SECTIONS: a file
    assert approvals._describe("a/pic.png#Moving") == "a/pic.png#Moving"  # not markdown: a file
    md = film / "character.md"
    md.write_text("# Mira\n\n## Moving\n\nwalks\n", encoding="utf-8")
    assert approvals._input_hash(film, "character.md#Moving") == approvals.section_hash(md, "Moving")
    assert approvals._input_hash(film, "character.md#Chapter 2") == approvals.ABSENT  # a file that is not there


def test_the_changed_sections_of_one_file_are_one_reason(film):
    from story_shorts import approvals

    md = film / "character.md"
    md.write_text("# Mira\n\n## Moving\n\nwalks\n\n## Cannot\n\nfly\n\n## User notes\n\nred\n", encoding="utf-8")
    (film / "ref.png").write_bytes(b"first")
    record = approvals.record_inputs(film, ["character.md#Moving", "character.md#Cannot", "ref.png",
                                            "character.md#User notes"])
    md.write_text("# Mira\n\n## Moving\n\nruns\n\n## Cannot\n\nswim\n\n## User notes\n\nblue\n", encoding="utf-8")
    (film / "ref.png").write_bytes(b"second")
    assert approvals.review_reasons(film, record) == [
        "Moving, Cannot and User notes in character.md changed since the approval",
        "ref.png changed since the approval"]

def test_editing_never_changes_flags_the_frame_but_an_older_record_is_left_alone(film):
    from cast import edit_rule
    from story_shorts.approvals import frame_review

    _character_frames(film)
    edit_rule(film, "mira", "the scarf stays red", "the scarf turns blue")
    assert frame_review(film) == [f"S01_start frame: Never changes in {MIRA_MD} changed since the approval; have "
                                  "the reviewer check it against the change, then, after the user's yes, approve it again "
                                  "(story-shorts approve S01_start)"]
    approve(film, "S01_start")
    data = json.loads((film / FRAMES).read_text(encoding="utf-8"))
    for j in data["jobs"]:  # a record made before the section was recorded holds no key for it
        j["inputs"].pop(f"{MIRA_MD}#Never changes", None)
    (film / FRAMES).write_text(json.dumps(data), encoding="utf-8")
    edit_rule(film, "mira", "the scarf turns blue", "the scarf is gone")
    assert frame_review(film) == []


def test_a_blank_override_reason_is_refused(film):
    for blank in ("", "   "):
        with pytest.raises(ProjectError, match="--override needs a reason"):
            approve(film, "S04:clay", override=blank)


def test_override_is_for_a_clay_only(film):
    _frames(film)
    with pytest.raises(ProjectError, match="--override applies only to <shot>:clay"):
        approve(film, "S01_start", override="because")
    assert json.loads((film / FRAMES).read_text(encoding="utf-8"))["jobs"][0].get("approved_hash") is None
    with pytest.raises(ProjectError, match="S04 has no clay yet"):  # a clay id takes it, and still needs a render
        approve(film, "S04:clay", override="because")


def test_file_state_of_each_state_and_of_an_unrelated_file(film):
    from story_shorts import approvals

    img = _frames(film)
    assert approvals.file_state(film, "04_frames/S01_start.png").state == "unapproved"
    approve(film, "S01_start")
    assert approvals.file_state(film, "04_frames/S01_start.png").state == "ok"
    Image.new("RGB", (90, 160), (9, 9, 9)).save(img)
    fs = approvals.file_state(film, "04_frames/S01_start.png")
    assert (fs.state, fs.id, fs.command) == ("changed", "S01_start", "story-shorts approve S01_start")
    assert approvals.file_state(film, "04_frames/S02_start.png") is None  # no image yet
    for kind in approvals.APPROVABLE:
        assert kind.resolve(film, "notes/readme.md") is None


def test_each_approvable_kind_declares_its_resolver_and_approver_and_approve_uses_them(film, monkeypatch):
    from story_shorts import approvals

    kinds = approvals.APPROVABLE
    assert len({k.kind for k in kinds}) == len(kinds)
    assert all(callable(k.resolve) and callable(k.owns) and callable(k.approve) for k in kinds)
    seen = []
    fake = approvals.Approvable("new", lambda r, rel: None, lambda i: i.startswith("new:"),
                                lambda root, i, o: seen.append(i) or "ok")
    monkeypatch.setattr(approvals, "APPROVABLE", (fake, *kinds))
    assert approvals.approve(film, "new:1") == "ok" and seen == ["new:1"]


def test_every_state_has_a_sentence():
    from story_shorts import approvals

    for state in approvals.STATES:
        fs = approvals.FileState("k", "X", state, "story-shorts approve X", ("why",))
        assert "X" in approvals.describe(fs)
    assert len({approvals.describe(approvals.FileState("k", "X", s, "c")) for s in approvals.STATES}) == len(approvals.STATES)
