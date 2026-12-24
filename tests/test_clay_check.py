"""clay_check: intents, severity, the size check, the report, state and gate, check-clay (pure, no Blender)."""
from pathlib import Path
from dataclasses import asdict
import math
import hashlib
import json

import pytest

from story_shorts import clay_check as cc
from story_shorts import clay_values
from story_shorts.cli import main
from story_shorts.project import ProjectError

STEP = 2 / 24


def char(h, depth=3.0, seen=1.0, visible=True, behind=False):
    if behind:
        return {"visible": True, "behind": True, "box": None, "h": 0, "w": 0, "seen": 0, "depth_m": None}
    return {"visible": visible, "behind": False, "box": [0.4, 0.2, 0.5, 0.2 + h], "h": h, "w": 0.1, "seen": seen,
            "depth_m": depth, "depth_near_m": depth - 0.1, "world": [0, depth, 0.5], "ext_m": [0.3, 0.3, 0.6],
            "box_source": "verts"}


def measure(rows, step=2, names=("mira", "chaser"), cameras=None, unmeasured=()):
    """rows: one dict of {name: sample} per drawing."""
    drawings = []
    for i, chars in enumerate(rows):
        local = 1 + i * step
        drawings.append({"i": i, "frame": local, "t": (local - 1) / 24, "camera": (cameras or {}).get(i, "Camera"),
                         "chars": chars, "set": {}})
    return {"schema": 1, "frame_start": 1, "step": step, "size": [1280, 720], "unit_scale": 1.0,
            "camera_names": ["Camera"], "drawings": drawings,
            "characters": {n: {"instances": [n], "facing_source": None, "found_by": "collection",
                               "unmeasured": n in unmeasured} for n in names}, "set_objects": {}}


def sizes(ask=1.3, nearer=False):
    return cc.parse_intents({"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": ask, "nearer": nearer}]}, "w")


def ctx(**kw):
    return {"sid": "S04", "step_s": STEP, "fps": 24, "spec": {}, "heights": {}, **kw}


def run_size(rows, ask=1.3, heights=None, **mkw):
    m = measure(rows, **mkw)
    return cc.evaluate_flags(m, sizes(ask), ctx(heights=heights or {}))


# ---------------------------------------------------------------- parse_intents

def test_parse_intents_empty_and_full():
    empty = cc.parse_intents(None, "w")
    assert empty["sizes"] == [] and empty["exclude"] == [] and empty["facing"] == {}
    out = cc.parse_intents({"sizes": [{"bigger": "Chaser", "than": "MIRA", "min_ratio": 1.3, "nearer": True}],
                            "exclude": ["mira_cup*"]}, "w")
    assert out["sizes"] == [{"bigger": "chaser", "than": "mira", "min_ratio": 1.3, "nearer": True}]
    assert out["exclude"] == ["mira_cup*"]


@pytest.mark.parametrize("raw", [
    "text", [], {"unknown": 1}, {"sizes": "x"}, {"sizes": ["x"]},
    {"sizes": [{"than": "mira", "min_ratio": 1.3}]},  # no bigger
    {"sizes": [{"bigger": "a", "min_ratio": 1.3}]},  # no than
    {"sizes": [{"bigger": "a", "than": "b"}]},  # no min_ratio
    {"sizes": [{"bigger": "a", "than": "b", "min_ratio": 1}]},
    {"sizes": [{"bigger": "a", "than": "b", "min_ratio": 0.8}]},
    {"sizes": [{"bigger": "a", "than": "b", "min_ratio": "1.3"}]},
    {"sizes": [{"bigger": "a", "than": "b", "min_ratio": True}]},
    {"sizes": [{"bigger": 3, "than": "b", "min_ratio": 1.3}]},
    {"sizes": [{"bigger": "a", "than": "a", "min_ratio": 1.3}]},
    {"sizes": [{"bigger": "a", "than": "b", "min_ratio": 1.3, "extra": 1}]},
    {"sizes": [{"bigger": "a", "than": "b", "min_ratio": 1.3, "nearer": "yes"}]},
    {"exclude": "mira_cup*"}, {"exclude": [3]},
    {"glide": "mira"}, {"glide": [3]}, {"glide": [""]}, {"float": "ghost"}, {"float": [None]},
])
def test_parse_intents_rejects_malformed(raw):
    with pytest.raises(ProjectError, match="S04.*clay_checks"):
        cc.parse_intents(raw, "S04")


def test_parse_intents_contact_modes_take_names_and_globs_in_lower_case():
    out = cc.parse_intents({"glide": ["Mira", " chaser_FOOT_* "], "float": ["Ghost"]}, "w")
    assert out["glide"] == ["mira", "chaser_foot_*"] and out["float"] == ["ghost"]
    assert cc.parse_intents(None, "w")["glide"] == [] and cc.parse_intents({}, "w")["float"] == []
    with pytest.raises(ProjectError, match="glide"):
        cc.parse_intents({"unknown": 1}, "S04")


def test_every_intent_key_is_documented_where_it_is_parsed_and_asked_for():
    import re

    doc = cc.parse_intents.__doc__
    camera = Path(cc.__file__).parents[2] / "skills" / "camera" / "SKILL.md"
    row = next(l for l in camera.read_text(encoding="utf-8").splitlines() if l.startswith("| `clay_checks`"))
    for key in cc.INTENT_KEYS:
        assert re.search(rf"\b{key}\b", doc), key
        assert f'"{key}"' in row, key
    assert set(cc.CONTACT_MODES) <= set(cc.INTENT_KEYS)
    for mode, checks in cc.CONTACT_MODES.items():
        assert checks and set(checks) <= set(cc.FEET_CHECKS), mode


def test_intent_character_names_gathers_every_character_an_intent_names():
    intents = cc.parse_intents({"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": 1.3}],
                                "facing": {"Bo": "front"}, "depth": {"subject": "mira"},
                                "glide": ["ned", "chaser_foot_*"], "float": ["ghost"]}, "w")
    assert cc.intent_character_names(intents) == ["chaser", "mira", "bo", "ned", "ghost"]


# ---------------------------------------------------------------- severity

def test_severity_rule():
    assert cc.severity(18, 72, 0.1) == "high"  # a quarter of the judged drawings
    assert cc.severity(17, 72, 0.1) is None  # under a quarter, run too short
    assert cc.severity(1, 4, 0.0833) == "high"
    assert cc.severity(6, 100, 0.5) == "high"  # a 0.5 s run
    assert cc.severity(3, 100, 0.25) == "medium"  # a 0.25 s run
    assert cc.severity(2, 100, 0.2) is None  # isolated drawings
    assert cc.severity(0, 10, 0) is None and cc.severity(0, 0, 0) is None


# ---------------------------------------------------------------- the size check

def test_size_ok_gives_a_fact_and_no_flag():
    flags, notes, facts = run_size([{"mira": char(0.3), "chaser": char(0.45)}] * 10)
    assert flags == [] and facts == ["chaser reads 1.50 times mira's height"]


def test_size_slack_boundary():
    edge = 1.3 * (1 - cc.SIZE_SLACK)  # 1.235
    assert run_size([{"mira": char(0.2), "chaser": char(0.2 * edge)}] * 12)[0] == []  # exactly at it: not flagged
    flags = run_size([{"mira": char(0.2), "chaser": char(0.2 * edge * 0.999)}] * 12)[0]
    assert [f.severity for f in flags] == ["high"]


def test_size_skips_clipped_behind_and_unseen_drawings():
    rows = ([{"mira": char(0.3), "chaser": char(0.3, seen=0.4)}] * 4  # chaser mostly out of frame
            + [{"mira": char(0.3, behind=True), "chaser": char(0.3)}] * 4  # behind the camera
            + [{"mira": char(0.3), "chaser": char(0.3, visible=False)}] * 4  # hidden this drawing
            + [{"mira": char(0.3), "chaser": char(0.5)}] * 2)  # the only judged ones, fine
    flags, notes, facts = run_size(rows)
    assert flags == []
    assert any("12 of 14 drawings not judged" in n for n in notes)
    assert facts == ["chaser reads 1.67 times mira's height"]


def test_size_min_median_max_and_worst_in_the_message():
    hs = [0.26, 0.28, 0.30, 0.32, 0.45, 0.50]  # chaser heights over mira 0.25: ratios 1.04 .. 2.0
    rows = [{"mira": char(0.25), "chaser": char(h)} for h in hs]
    (flag,), _n, _f = run_size(rows, ask=1.3)
    assert flag.id == "S04:size:chaser>mira" and flag.check == "size"
    assert "reads 1.04 to 2.00 times mira's height, 1.24 at the median" in flag.message
    assert "asks for at least 1.3" in flag.message
    assert "under the ask on 3 of 6 drawings (0.0 s to 0.2 s)" in flag.message
    assert flag.worst["i"] == 0 and flag.worst["ratio"] == pytest.approx(1.04)
    assert flag.share == pytest.approx(0.5) and flag.longest_run_s == pytest.approx(3 * STEP)


def test_size_true_ratio_reads_height_cm_and_depth():
    rows = [{"mira": char(0.3, depth=3.0), "chaser": char(0.31, depth=3.15)}] * 20
    (flag,), _n, _f = run_size(rows, heights={"chaser": 90, "mira": 60})
    assert "(90 cm and 60 cm) give 1.50 at equal distance; here chaser is 1.05 times mira's distance" in flag.message
    assert "too far or its pose too low" in flag.fix
    assert "cannot reach the ask" not in flag.fix


def test_size_infeasible_ask_says_the_plan_must_change():
    rows = [{"mira": char(0.3), "chaser": char(0.31)}] * 20
    (flag,), _n, _f = run_size(rows, ask=1.7, heights={"chaser": 90, "mira": 60})
    assert "give 1.50 at equal distance; here chaser is 1.00 times mira's distance from the camera. The ask is above the true ratio." in flag.message
    assert "caps the ratio" not in flag.message and "1.58" not in flag.message
    assert "cannot reach the ask at equal distance; the plan or the ask must change first" in flag.fix


def test_size_ones_and_twos_give_the_same_seconds_and_severity():
    bad = {"mira": char(0.3), "chaser": char(0.3)}
    good = {"mira": char(0.3), "chaser": char(0.6)}
    (f2,) = run_size([bad] * 6 + [good] * 30, step=2)[0]
    (f1,) = run_size([bad] * 12 + [good] * 60, step=1)[0]
    # 6 drawings on twos and 12 on ones are the same 0.5 s: must-fix by the run, not by the 14% share
    assert f2.severity == f1.severity == "high"
    assert f2.longest_run_s == pytest.approx(f1.longest_run_s) == pytest.approx(0.5)
    assert f2.ranges_s == [[0.0, 0.5]] and f1.ranges_s == [[0.0, 0.5]]


def test_size_short_run_is_should_fix_and_isolated_drawings_do_not_flag():
    good = {"mira": char(0.3), "chaser": char(0.6)}
    bad = {"mira": char(0.3), "chaser": char(0.3)}
    (flag,), _n, _f = run_size([bad] * 3 + [good] * 57)  # 0.25 s, 5%
    assert flag.severity == "medium"
    assert run_size(([bad] + [good] * 9) * 6)[0] == []  # six single drawings


def test_size_runs_break_at_a_camera_cut():
    good = {"mira": char(0.3), "chaser": char(0.6)}
    bad = {"mira": char(0.3), "chaser": char(0.3)}
    rows = [bad] * 10 + [good] * 90
    assert run_size(rows)[0][0].longest_run_s == pytest.approx(10 * STEP)
    cams = {i: ("A" if i < 5 else "B") for i in range(100)}  # a cut in the middle of the bad stretch
    flag = run_size(rows, cameras=cams)[0][0]
    assert flag.longest_run_s == pytest.approx(5 * STEP)
    assert flag.severity == "medium"  # 10 of 100 drawings, and no run reaches 0.5 s


def test_size_reproduces_the_issue_numbers():
    """Chaser's height 0.34-0.49 of the frame against mira's 0.36-0.40, with the plan asking 1.3."""
    n = 72
    rows = []
    for i in range(n):
        k = i / (n - 1)
        rows.append({"mira": char(0.36 + 0.04 * k), "chaser": char(0.34 + 0.15 * (1 - (1 - 2 * k) ** 2))})
    (flag,), _n, _f = run_size(rows, ask=1.3, heights={"chaser": 90, "mira": 60})
    assert flag.severity == "high"
    assert flag.share > 0.5
    assert "(90 cm and 60 cm)" in flag.message and "1.50" in flag.message


def test_size_unmeasured_character_is_must_fix_only_when_named():
    m = measure([{"mira": char(0.3)}] * 10, names=("mira", "chaser"), unmeasured=("chaser",))
    (flag,), _n, _f = cc.evaluate_flags(m, sizes(), ctx())
    assert flag.severity == "high" and flag.id == "S04:size:unmeasured:chaser"
    assert "named in clay_checks but not found in the .blend" in flag.message
    assert "append_collection" in flag.fix
    assert "`chaser_root`" in flag.fix and "{name}" not in flag.fix
    # not named in any intent: no flag at all
    assert cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx()) == ([], [], [])


def test_a_character_outside_the_cast_and_one_missing_from_the_blend_are_told_apart():
    rows = [{"mira": char(0.3)}] * 10
    out = cc.parse_intents({"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": 1.3}],
                            "facing": {"chaser": "front"}, "depth": {"subject": "chaser"}}, "w")
    m = measure(rows, names=("mira",))  # chaser is not in the measured cast at all
    flags, _n, _f = cc.evaluate_flags(m, out, ctx())
    unmeasured = [f for f in flags if ":unmeasured:" in f.id]
    assert len(unmeasured) == 1 and unmeasured[0].must_fix  # three checks name chaser, one flag
    assert "not in the shot's cast" in unmeasured[0].message and "{" not in unmeasured[0].fix
    assert '"characters" list in shots.json' in unmeasured[0].fix and "characters/chaser/" in unmeasured[0].fix
    assert "collection" not in unmeasured[0].fix
    m = measure(rows, names=("mira", "chaser"), unmeasured=("chaser",))  # in the cast, not in the .blend
    flags, _n, _f = cc.evaluate_flags(m, out, ctx())
    [flag] = [f for f in flags if ":unmeasured:" in f.id]
    assert "not found in the .blend" in flag.message and "append_collection" in flag.fix


def test_size_character_never_visible_is_should_fix():
    rows = [{"mira": char(0.3), "chaser": char(0.3, visible=False)}] * 10
    (flag,), _n, _f = run_size(rows)
    assert flag.severity == "medium" and "never visible" in flag.message


def test_size_names_match_case_insensitively():
    m = measure([{"Mira": char(0.3), "Chaser": char(0.6)}] * 4, names=("Mira", "Chaser"))
    assert cc.evaluate_flags(m, sizes(), ctx())[0] == []


def test_evaluate_returns_plain_dicts_and_sorts_must_fix_first():
    m = measure([{"mira": char(0.3), "chaser": char(0.3)}] * 20)
    out = cc.evaluate(m, sizes(), ctx())
    assert set(out) == {"flags", "notes", "facts", "evaluated_at"}
    assert out["flags"][0]["severity"] == "high"
    json.dumps(out)


# ---------------------------------------------------------------- clay_values additions

def test_role_of_and_rule_measured_and_check_spec_ignores_measure():
    spec = {"background": 0.5, "rules": [{"match": "sky*", "role": "sky", "grey": 0.9, "measure": False},
                                         {"match": "log*", "role": "set", "grey": 0.3}]}
    assert clay_values.role_of("Log.001", spec) == ("set", 0.3)
    assert clay_values.role_of("tree", spec) is None
    assert clay_values.rule_measured("sky_dome", spec) is False
    assert clay_values.rule_measured("log", spec) is True
    assert clay_values.rule_measured("tree", spec) is True
    assert clay_values.check_spec(spec) == []


# ---------------------------------------------------------------- the report, state and gate

def _film(film, rows, intents=True, mp4=b"clay-bytes", write_report=True, **mkw):
    (film / "05_prompts").mkdir(exist_ok=True)
    shot = {"id": "S04", "dur": "6s"}
    if intents is True:
        shot["clay_checks"] = {"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": 1.3}]}
    elif intents:
        shot["clay_checks"] = intents
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": [shot]}), encoding="utf-8")
    clay = film / "03_blender" / "shots" / "S04" / "clay"
    clay.mkdir(parents=True, exist_ok=True)
    (clay / "S04_clay.mp4").write_bytes(mp4)
    sha = hashlib.sha256(mp4).hexdigest()
    (clay / "clay.json").write_text(json.dumps({"shot": "S04", "sha256": sha}), encoding="utf-8")
    m = measure(rows, **mkw)
    if write_report:
        cc.record_measurement(film, "S04", m, clay_sha256=sha, blend_sha256="b" * 64)
    return sha, m


GOOD = [{"mira": char(0.3), "chaser": char(0.6)}] * 10
BAD = [{"mira": char(0.3), "chaser": char(0.3)}] * 10


def test_record_measurement_writes_json_and_md_bound_to_the_sha(film):
    sha, m = _film(film, BAD)
    report = cc.load_report(film, "S04")
    assert cc.qc_path(film, "S04") == film / "qc" / "clay" / "S04.json"
    assert report["version"] == 1 and report["measured"] is True and report["measured_by"] == "render"
    assert report["clay_sha256"] == sha and report["blend_sha256"] == "b" * 64
    assert report["step"] == 2 and report["fps"] == 24 and report["size"] == [1280, 720]
    assert len(report["drawings"]) == 10 and report["drawings"][0]["chars"]["mira"]["h"] == 0.3
    assert report["summary"]["mira"]["h"] == {"min": 0.3, "median": 0.3, "max": 0.3}
    assert report["summary"]["chaser"]["depth"]["median"] == 3.0
    assert report["checks"]["flags"][0]["severity"] == "high" and report["set_objects"] == {}
    md = (film / "qc" / "clay" / "S04.md").read_text(encoding="utf-8")
    assert "1 must-fix, 0 should-fix" in md and "MUST-FIX" in md and "chaser reads" in md


def test_report_rounds_boxes_to_four_decimals(film):
    rows = [{"mira": {**char(0.3), "box": [0.123456789, 0.2, 0.5, 0.5]}, "chaser": char(0.6)}]
    _film(film, rows)
    assert cc.load_report(film, "S04")["drawings"][0]["chars"]["mira"]["box"][0] == 0.1235


def test_record_measurement_with_an_error_is_unmeasured(film):
    sha, _m = _film(film, GOOD, write_report=False)
    report, warning = cc.record_measurement(film, "S04", {"schema": 1, "error": "boom"}, clay_sha256=sha)
    assert report["measured"] is False and report["error"] == "boom" and "boom" in warning
    assert cc.state(film, "S04") == "missing"
    assert "Not measured: boom" in (film / "qc" / "clay" / "S04.md").read_text(encoding="utf-8")


def test_record_measurement_with_bad_intents_keeps_raw_data_and_warns(film):
    sha, m = _film(film, GOOD, intents={"sizes": [{"bigger": "chaser"}]}, write_report=False)
    report, warning = cc.record_measurement(film, "S04", m, clay_sha256=sha)
    assert "clay_checks" in warning and report["drawings"] and report["checks"]["error"] == warning
    g = cc.gate(film, "S04")
    assert g.status == "invalid" and g.refuse and "clay_checks" in g.message


def test_state_none_missing_stale_fresh(film):
    _film(film, GOOD, intents=None, write_report=False)
    assert cc.state(film, "S04") == "none"
    _film(film, GOOD, intents=True, write_report=False)
    assert cc.state(film, "S04") == "missing"  # intents, no report
    _film(film, GOOD)
    assert cc.state(film, "S04") == "fresh"
    (film / "03_blender/shots/S04/clay/S04_clay.mp4").write_bytes(b"another render")  # the mp4 changed
    assert cc.state(film, "S04") == "stale"
    _film(film, GOOD)
    path = film / "qc/clay/S04.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["clay_sha256"] = "0" * 64  # measured on a different render than clay.json describes
    path.write_text(json.dumps(data), encoding="utf-8")
    assert cc.state(film, "S04") == "stale"


def test_state_report_without_intents_is_still_judged_for_staleness(film):
    _film(film, GOOD, intents=None)
    assert cc.state(film, "S04") == "fresh"


def test_gate_none_fresh_refuse_override_and_should_fix(film):
    _film(film, GOOD, intents=None, write_report=False)
    assert cc.gate(film, "S04").status == "none"
    _film(film, GOOD)
    g = cc.gate(film, "S04")
    assert g.status == "fresh" and not g.refuse and g.flags == [] and g.warnings == []
    _film(film, BAD)
    g = cc.gate(film, "S04")
    assert g.refuse and "must-fix" in g.message and "--override" in g.message
    g = cc.gate(film, "S04", override="the director accepts it")
    assert not g.refuse and g.overridden == ["S04:size:chaser>mira"]
    assert cc.override_record(g, "the director accepts it") == {
        "reason": "the director accepts it", "flags": ["S04:size:chaser>mira"]}
    _film(film, [BAD[0]] * 3 + [GOOD[0]] * 57)
    g = cc.gate(film, "S04")
    assert not g.refuse and len(g.warnings) == 1 and g.overridden == []


def test_gate_refuses_missing_and_stale_only_with_intents(film):
    _film(film, GOOD, write_report=False)
    g = cc.gate(film, "S04")
    assert g.status == "missing" and g.refuse and "story-shorts clay S04" in g.message
    _film(film, GOOD)
    (film / "03_blender/shots/S04/clay/S04_clay.mp4").write_bytes(b"x")
    g = cc.gate(film, "S04")
    assert g.status == "stale" and g.refuse and "older render" in g.message
    # no clay_checks: never refused, a warning only
    _film(film, GOOD, intents=None)
    (film / "03_blender/shots/S04/clay/S04_clay.mp4").write_bytes(b"x")
    g = cc.gate(film, "S04")
    assert g.status == "stale" and not g.refuse and g.warnings


def test_gate_words_a_failed_measurement_by_whether_the_shot_declares_clay_checks(film):
    sha, _m = _film(film, GOOD, write_report=False)
    cc.record_measurement(film, "S04", {"schema": 1, "error": "boom"}, clay_sha256=sha)
    g = cc.gate(film, "S04")
    assert g.refuse and "S04 declares clay_checks but its clay was not measured (boom); run story-shorts clay S04" in g.message
    assert "report it" in g.message and "without the measured checks" in g.message and "clay_checks is removed" in g.message
    _film(film, GOOD, intents=None, write_report=False)
    cc.record_measurement(film, "S04", {"schema": 1, "error": "boom"}, clay_sha256=sha)
    g = cc.gate(film, "S04")
    assert not g.refuse and g.warnings == ["S04: the clay was not measured (boom); the clay itself is fine"]


def test_gate_without_intents_never_refuses_on_flags(film):
    _film(film, BAD, intents=None)
    g = cc.gate(film, "S04")
    assert g.status == "fresh" and not g.refuse


def test_gate_reevaluates_and_ignores_stored_checks(film):
    _film(film, BAD)
    path = film / "qc/clay/S04.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["checks"] = {"flags": [], "notes": [], "facts": []}  # a doctored pass
    path.write_text(json.dumps(data), encoding="utf-8")
    assert cc.gate(film, "S04").refuse
    # a changed intent is re-checked against the stored drawings with no new render
    shots = film / "05_prompts" / "shots.json"
    shots.write_text(json.dumps({"shots": [{"id": "S04", "dur": "6s", "clay_checks": {"sizes": [
        {"bigger": "chaser", "than": "mira", "min_ratio": 1.02}]}}]}), encoding="utf-8")
    assert not cc.gate(film, "S04").refuse  # ratio 1.0 against 1.02 * 0.95


def test_uncovered_lists_must_fix_flags_the_record_misses():
    f = cc.Flag("S04:size:a>b", "size", "high", 1, 1, [], {}, "m")
    g = cc.Flag("S04:size:c>d", "size", "medium", 1, 1, [], {}, "m")
    assert cc.uncovered({"flags": ["S04:size:a>b"]}, [f, g]) == []
    assert cc.uncovered({"flags": []}, [f, g]) == [f]
    assert cc.uncovered(None, [f]) == [f]


def test_uncovered_now_reads_the_approval_record(film):
    _film(film, BAD)
    assert [f.id for f in cc.uncovered_now(film, "S04")] == ["S04:size:chaser>mira"]
    clay_json = film / "03_blender/shots/S04/clay/clay.json"
    data = json.loads(clay_json.read_text(encoding="utf-8"))
    data["check_override"] = {"reason": "accepted", "flags": ["S04:size:chaser>mira"]}
    clay_json.write_text(json.dumps(data), encoding="utf-8")
    assert cc.uncovered_now(film, "S04") == []
    _film(film, BAD, intents=None)
    assert cc.uncovered_now(film, "S04") == []  # no clay_checks: nothing to be uncovered by


# ---------------------------------------------------------------- check-clay

def test_check_clay_cli(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["check-clay", "S04"]) == 2  # nothing yet
    assert "S04 has no measurement; run story-shorts clay S04" in capsys.readouterr().err
    _film(film, BAD)
    assert main(["check-clay", "S04"]) == 1  # must-fix
    out = capsys.readouterr().out
    assert "Clay checks S04: 1 must-fix, 0 should-fix (qc/clay/S04.json)" in out
    assert "mira: height 0.30 of frame, depth 3.0 m" in out and "MUST-FIX" in out and "Fix:" in out
    _film(film, GOOD)
    assert main(["check-clay", "S04", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["checks"]["flags"] == [] and data["shot"] == "S04"


def test_check_clay_reevaluates_after_a_shots_json_edit(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    rows = [{"mira": char(0.3), "chaser": char(0.36)}] * 10  # ratio 1.2: under 1.3
    _film(film, rows)
    assert main(["check-clay", "S04"]) == 1
    capsys.readouterr()
    shots = film / "05_prompts" / "shots.json"
    shots.write_text(json.dumps({"shots": [{"id": "S04", "dur": "6s", "clay_checks": {"sizes": [
        {"bigger": "chaser", "than": "mira", "min_ratio": 1.2}]}}]}), encoding="utf-8")
    assert main(["check-clay", "S04"]) == 0  # no render, no runner
    assert "0 must-fix" in capsys.readouterr().out


def test_check_clay_stale_and_unmeasured_messages(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    sha, _ = _film(film, BAD)
    (film / "03_blender/shots/S04/clay/S04_clay.mp4").write_bytes(b"changed")
    assert main(["check-clay", "S04"]) == 2
    assert "this was measured on an older render; run story-shorts clay S04" in capsys.readouterr().err
    cc.record_measurement(film, "S04", {"schema": 1, "error": "no cameras"}, clay_sha256=sha)
    assert main(["check-clay", "S04"]) == 2
    assert "no cameras" in capsys.readouterr().err


# ---------------------------------------------------------------- the stage-5 warning helpers

def test_feasibility_and_warnings(film):
    assert cc.feasibility(90, 60, 1.7) == "impossible"
    assert cc.feasibility(90, 60, 1.4) == "tight"
    assert cc.feasibility(90, 60, 1.1) == "ok"
    refs = {"jobs": [{"id": "lineup", "lineup": {"items": [
        {"name": "chaser", "height_cm": 90, "image": "x/chaser/a.png"},
        {"name": "mira", "height_cm": 60, "image": "x/mira/a.png"}]}}]}
    (film / "02_references").mkdir(exist_ok=True)
    (film / "02_references" / "refs.json").write_text(json.dumps(refs), encoding="utf-8")

    def spec(ask, **extra):
        return {"shots": [{"id": "S04", "clay_checks": {"sizes": [
            {"bigger": "chaser", "than": "mira", "min_ratio": ask, **extra}]}}]}

    assert "cannot be met at equal distance" in cc.feasibility_warnings(film, spec(1.7))[0]
    assert "little room for a pose" in cc.feasibility_warnings(film, spec(1.4))[0]
    assert cc.feasibility_warnings(film, spec(1.7, nearer=True)) == []
    assert cc.feasibility_warnings(film, spec(1.1)) == []


# ---------------------------------------------------------------- facing (#23)

def face_char(deg, h=0.3, seen=1.0, visible=True):
    return {**char(h, seen=seen, visible=visible), "facing_deg": deg,
            "facing_label": cc.geo.facing_label(deg)}


def face_intents(**plans):
    return cc.parse_intents({"facing": plans}, "w")


def run_facing(degs, plan, name="chaser", step=2, **mkw):
    rows = [{name: face_char(d)} for d in degs]
    m = measure(rows, step=step, names=(name,), **mkw)
    return cc.evaluate_flags(m, face_intents(**{name: plan}), ctx())


def test_parse_facing_forms():
    out = cc.parse_intents({"facing": {"Mira": "profile_right", "chaser": 55, "log": "-90",
                                       "hero": {"face": "three quarter left", "tolerance_deg": 30,
                                                "from_s": 0, "to_s": 4.5}}}, "w")["facing"]
    assert out["mira"] == {"face": 90, "plan": "profile_right", "tolerance_deg": 25.0, "from_s": None, "to_s": None}
    assert out["chaser"]["face"] == 55 and out["chaser"]["plan"] is None
    assert out["log"]["face"] == -90
    assert out["hero"] == {"face": -45, "plan": "three_quarter_left", "tolerance_deg": 30.0, "from_s": 0.0, "to_s": 4.5}


@pytest.mark.parametrize("raw", [
    "profile_right", ["mira"], {"mira": "sideways"}, {"mira": None}, {"mira": True}, {"mira": {}},
    {"mira": {"face": "front", "extra": 1}}, {"mira": {"face": "front", "tolerance_deg": 4}},
    {"mira": {"face": "front", "tolerance_deg": 91}}, {"mira": {"face": "front", "tolerance_deg": "30"}},
    {"mira": {"face": "front", "from_s": -1}}, {"mira": {"face": "front", "to_s": "9"}},
    {"mira": {"face": "front", "from_s": 3, "to_s": 3}}, {"": "front"},
])
def test_parse_facing_rejects_malformed(raw):
    with pytest.raises(ProjectError, match="S04.*clay_checks"):
        cc.parse_intents({"facing": raw}, "S04")


def test_facing_reproduces_the_issue_three_quarter_when_profile_was_planned():
    flags, _notes, facts = run_facing([55.0] * 72, "profile_right")
    [f] = flags
    assert f.id == "S04:facing:chaser" and f.severity == cc.HIGH and f.must_fix
    assert "chaser faces three quarter right (median 55 deg) and the plan says profile right" in f.message
    assert "more than 25 degrees off on 72 of 72 drawings (0.0 s to 6.0 s)" in f.message
    assert f.fix == "Turn chaser's body (or its `chaser_facing` empty) to face profile right (about 90 degrees; 0 faces the camera, 90 is profile facing screen right), and render again."
    assert f.worst["off_deg"] == 35.0
    assert facts == ["chaser faces three quarter right (median 55 deg)"]


def test_facing_on_target_gives_a_fact_and_no_flag():
    flags, notes, facts = run_facing([80, 87, 95, 87] * 5, "profile_right")
    assert flags == [] and notes == []
    assert facts == ["chaser faces profile right (median 87 deg), within 8 deg either side"]


def test_facing_tolerance_edges():
    assert run_facing([115.0] * 20, "profile_right")[0] == []  # exactly 25 off
    assert run_facing([115.5] * 20, "profile_right")[0] != []
    flags, _n, _f = run_facing([125.0] * 20, {"face": "profile_right", "tolerance_deg": 35})
    assert flags == []
    assert run_facing([126.0] * 20, {"face": "profile_right", "tolerance_deg": 35})[0] != []


def test_facing_wraps_around_the_back():
    assert run_facing([179.0, -179.0] * 10, "back")[0] == []
    assert run_facing([179.0, -179.0] * 10, 180)[0] == []
    [f] = run_facing([179.0, -179.0] * 10, "front")[0]
    assert "away" in f.fix or "camera" in f.fix


def test_facing_window_judges_only_the_planned_part():
    # a planned turn: profile right until 2 s, then the character turns to the front
    degs = [90.0] * 24 + [0.0] * 24
    assert run_facing(degs, {"face": "profile_right", "to_s": 2.0})[0] == []
    [f] = run_facing(degs, {"face": "profile_right"})[0]
    assert f.severity == cc.HIGH
    flags, _n, facts = run_facing(degs, {"face": "front", "from_s": 2.0})
    assert flags == [] and facts == ["chaser faces front (median 0 deg)"]


def test_facing_a_single_hop_spike_gives_no_flag():
    degs = [90.0] * 30
    degs[10] = -40.0
    assert run_facing(degs, "profile_right")[0] == []


def test_facing_short_run_is_should_fix():
    degs = [90.0] * 40 + [10.0] * 3 + [90.0] * 40  # 3 drawings = 0.25 s
    [f] = run_facing(degs, "profile_right")[0]
    assert f.severity == cc.MEDIUM


def test_facing_skips_unseen_and_unknown_and_notes_them():
    rows = [{"chaser": face_char(0.0, seen=0.2)}] * 4 + [{"chaser": face_char(None)}] * 2 + [{"chaser": face_char(90.0)}] * 10
    m = measure(rows, names=("chaser",))
    flags, notes, facts = cc.evaluate_flags(m, face_intents(chaser="profile_right"), ctx())
    assert flags == [] and any("2 of 16 drawings have no angle" in n for n in notes)
    assert facts == ["chaser faces profile right (median 90 deg)"]


def test_facing_facts_without_an_intent_and_unknown_source_note():
    m = measure([{"mira": face_char(-85.0)}] * 6, names=("mira",))
    flags, notes, facts = cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx())
    assert flags == [] and facts == ["mira faces profile left (median -85 deg)"]
    m = measure([{"mira": face_char(None)}] * 6, names=("mira",))
    m["characters"]["mira"]["facing_source"] = None
    assert cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx())[1][0].startswith("facing mira: not measured")


def test_facing_named_character_not_found_or_never_visible():
    m = measure([{"mira": face_char(0.0)}] * 6, names=("mira", "chaser"), unmeasured=("chaser",))
    [f] = cc.evaluate_flags(m, face_intents(chaser="front"), ctx())[0]
    assert f.id == "S04:facing:unmeasured:chaser" and f.must_fix
    m = measure([{"mira": face_char(0.0), "chaser": face_char(None, visible=False)}] * 6)
    [f] = cc.evaluate_flags(m, face_intents(chaser="front"), ctx())[0]
    assert f.id == "S04:facing:invisible:chaser" and not f.must_fix


def test_facing_ones_and_twos_give_the_same_seconds():
    degs = [20.0] * 6 + [90.0] * 20
    f2 = run_facing(degs, "profile_right", step=2)[0][0]
    f1 = run_facing(degs, "profile_right", step=1)[0][0]
    assert f2.longest_run_s == pytest.approx(6 * 2 / 24) and f1.longest_run_s == pytest.approx(6 / 24)


def test_character_lines_say_the_facing():
    m = measure([{"mira": face_char(88.0)}] * 4, names=("mira",))
    rep = cc.build_report("S04", m, clay_sha256="x")
    assert rep["summary"]["mira"]["facing"] == {"median": 88.0, "label": "profile_right"}
    assert cc.character_lines(rep) == ["mira: height 0.30 of frame, depth 3.0 m, facing profile right (median 88 deg)"]


# ---------------------------------------------------------------- depth and travel (#24)

def mass(box, depth, behind=False, seen=1.0):
    return {"box": None if behind else box, "seen": None if behind else seen, "depth_range": list(depth),
            "behind": behind}


def meta(grey=0.5, role="set", kind="mass", **extra):
    return {"role": role, "grey": grey, "kind": kind, "moved_m": 0.0, "ground": kind == "ground", **extra}


LOG = ([0.2, 0.5, 0.8, 0.9], (3.8, 4.2))
ROCK = ([0.4, 0.5, 0.6, 0.7], (8.5, 9.5))
SUBJECT_BOX = [0.45, 0.4, 0.55, 0.8]
BESIDE = [0.9, 0.5, 0.95, 0.7]  # a rock box beside the log: no overlap


def depth_measure(n=10, step=2, log=LOG, rock=ROCK, subject_box=SUBJECT_BOX, rock_meta=None, log_meta=None,
                  cameras=None, subject_visible=True):
    """n drawings with the subject mira, a log and a rock; set_objects log and rock (both mass, one grey)."""
    rows = []
    for _ in range(n):
        c = char(0.4, visible=subject_visible)
        c["box"] = subject_box
        rows.append({"mira": c})
    m = measure(rows, step=step, names=("mira",), cameras=cameras)
    for d in m["drawings"]:
        d["set"] = {"log": mass(*log), "rock": mass(*rock)}
    m["set_objects"] = {"log": log_meta or meta(), "rock": rock_meta or meta()}
    return m


COLOUR_SPEC = {"rules": [{"match": "*", "role": "compass", "colour": "yellow"}]}


def run_depth(m, travel=False, subject=None, spec=None):
    raw = {"depth": {"travel": travel, **({"subject": subject} if subject else {})}}
    return cc.evaluate_flags(m, cc.parse_intents(raw, "w"), ctx(spec=spec or {}))


def grey_flags(m, **kw):
    return [f for f in run_depth(m, **kw)[0] if f.check == "same_grey"]


def test_parse_depth_forms_and_defaults():
    assert cc.parse_intents(None, "w")["depth"] == {"subject": None, "travel": False}
    assert cc.parse_intents({"depth": {"subject": "Mira", "travel": True}}, "w")["depth"] == \
        {"subject": "mira", "travel": True}
    assert cc.parse_intents({"depth": {}}, "w")["depth"] == {"subject": None, "travel": False}


@pytest.mark.parametrize("raw", [
    {"depth": "mira"}, {"depth": {"travel": "yes"}}, {"depth": {"subject": 3}}, {"depth": {"subject": " "}},
    {"depth": {"speed": 2}}, {"depth": []},
])
def test_parse_depth_rejects_malformed(raw):
    with pytest.raises(ProjectError, match="clay_checks"):
        cc.parse_intents(raw, "w")


def test_same_grey_flags_overlapping_pair_with_the_subject_touching():
    [f] = grey_flags(depth_measure())
    assert f.id == "S04:same_grey:log+rock" and f.severity == "medium" and f.check == "same_grey"
    assert "at least 0.12 from every other role it overlaps (the tool's own floor is 0.05)" in f.fix
    assert "log and rock share one grey (role set)" in f.message
    assert "10 drawings" in f.message and "4.0 m and 9.0 m" in f.message and "(mira) touching" in f.message
    assert "read as one flat shape" in f.message
    assert "log" in f.fix and "its own role and grey" in f.fix and "stale" in f.fix


def test_same_grey_travel_escalates_to_must_fix_and_default_is_should_fix():
    assert grey_flags(depth_measure(), travel=True)[0].must_fix
    assert not grey_flags(depth_measure())[0].must_fix
    # 3 of 10 drawings is 30 percent of the judged ones: must-fix by share with travel, should-fix without
    m = depth_measure(n=10)
    for d in m["drawings"][3:]:
        d["set"]["rock"]["box"] = BESIDE
    [f] = grey_flags(m, travel=True)
    assert f.severity == "high" and f.share == pytest.approx(3 / 10)
    assert grey_flags(m)[0].severity == "medium"
    # 3 of 30 drawings is a 0.25 s run: should-fix even with travel
    m = depth_measure(n=30)
    for d in m["drawings"][3:]:
        d["set"]["rock"]["box"] = BESIDE
    [f] = grey_flags(m, travel=True)
    assert f.severity == "medium" and f.longest_run_s == pytest.approx(3 * STEP)


def test_same_grey_runs_with_no_depth_intent_at_all():
    m = depth_measure()
    flags = cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx())[0]
    assert [f.id for f in flags] == ["S04:same_grey:log+rock"]


def test_same_grey_different_roles_with_almost_the_same_grey_say_so():
    [f] = grey_flags(depth_measure(rock_meta=meta(0.53, "stone")))
    assert "almost the same grey (role set 0.5, role stone 0.53)" in f.message


def test_same_colour_message_names_the_colour_and_fix_says_0_15():
    yellow = meta(grey=0.83, role="compass", colour="yellow")
    [f] = grey_flags(depth_measure(log_meta=yellow, rock_meta=dict(yellow)), spec=COLOUR_SPEC)
    assert "log and rock share one colour (role compass, yellow)" in f.message
    assert "at least 0.15 from every other role it overlaps (the tool's own floor is 0.05)" in f.fix
    assert "its own role and colour" in f.fix and "stale" in f.fix


def test_grey_masses_in_a_colour_film_keep_grey_words_with_0_15():
    [f] = grey_flags(depth_measure(), spec=COLOUR_SPEC)
    assert "log and rock share one grey (role set)" in f.message
    assert "its own role and grey" in f.fix and "at least 0.15" in f.fix


def test_two_roles_one_coloured_say_brightness():
    [f] = grey_flags(depth_measure(log_meta=meta(0.41, "mira_prop", colour="red"), rock_meta=meta(0.43, "stone")))
    assert "almost the same brightness (role mira_prop red, role stone 0.43)" in f.message
    assert "its own role and colour" in f.fix and "at least 0.12" in f.fix  # a grey film keeps the 0.12


def test_old_report_without_colour_keys_still_evaluates_in_a_colour_film():
    m = depth_measure(rock_meta=meta(0.53, "stone"))
    for v in m["set_objects"].values():
        assert "colour" not in v
    [f] = grey_flags(m, spec=COLOUR_SPEC)
    assert "almost the same grey (role set 0.5, role stone 0.53)" in f.message


@pytest.mark.parametrize("what", ["overlap", "gap", "ratio", "subject", "grey", "behind", "subject_gone"])
def test_same_grey_each_condition_off_gives_no_flag(what):
    kw: dict = {}
    if what == "overlap":
        kw["rock"] = (BESIDE, ROCK[1])
    elif what == "gap":  # one long mass along the view axis
        kw.update(log=([0.2, 0.5, 0.8, 0.9], (1.0, 3.0)), rock=([0.4, 0.5, 0.6, 0.7], (2.8, 4.0)))
    elif what == "ratio":  # 1.3 m apart at 20 m
        kw.update(log=([0.2, 0.5, 0.8, 0.9], (19.0, 19.4)), rock=([0.4, 0.5, 0.6, 0.7], (20.3, 20.9)))
    elif what == "subject":
        kw["subject_box"] = [0.0, 0.0, 0.05, 0.05]
    elif what == "grey":
        kw["rock_meta"] = meta(0.6)
    elif what == "subject_gone":
        kw["subject_visible"] = False
    m = depth_measure(**kw)
    if what == "behind":
        for d in m["drawings"]:
            d["set"]["rock"] = mass(None, ROCK[1], behind=True)
    assert grey_flags(m, travel=True) == []


def test_same_grey_just_inside_the_thresholds_still_flags():
    m = depth_measure(log=([0.2, 0.5, 0.8, 0.9], (3.0, 3.2)), rock=([0.2, 0.4, 0.6, 0.6], (3.8, 4.2)))
    assert [f.id for f in grey_flags(m)] == ["S04:same_grey:log+rock"]  # gap 0.6 m, ratio 1.29
    m = depth_measure(rock=([0.76, 0.5, 0.96, 0.7], ROCK[1]))
    assert grey_flags(m) != []  # 0.04 of 0.2 wide is 0.2 of the rock's box: over OVERLAP_MIN
    m = depth_measure(rock=([0.785, 0.5, 0.985, 0.7], ROCK[1]))
    assert grey_flags(m) == []  # 0.015 of 0.2 wide is 0.075: under OVERLAP_MIN


@pytest.mark.parametrize("kind", ["ground", "backdrop", "moving", "excluded"])
def test_same_grey_never_pairs_ground_backdrop_moving_or_excluded(kind):
    assert grey_flags(depth_measure(rock_meta=meta(kind=kind)), travel=True) == []
    assert grey_flags(depth_measure(log_meta=meta(kind=kind)), travel=True) == []


def test_same_grey_ignores_masses_dropped_from_the_samples():
    assert grey_flags(depth_measure(rock_meta=meta(sampled=False))) == []


def test_same_grey_needs_min_drawings_and_a_long_enough_run():
    m = depth_measure(n=10)
    for d in m["drawings"][2:]:
        d["set"]["rock"]["box"] = BESIDE
    assert grey_flags(m, travel=True) == []  # two drawings
    m = depth_measure(n=20, step=1)
    for d in m["drawings"][3:]:
        d["set"]["rock"]["box"] = BESIDE
    assert grey_flags(m) == []  # three drawings on ones are 0.125 s, 15 percent: no flag
    m = depth_measure(n=20, step=2)
    for d in m["drawings"][3:]:
        d["set"]["rock"]["box"] = BESIDE
    assert len(grey_flags(m)) == 1  # on twos the same three drawings are 0.25 s


def test_same_grey_runs_break_at_a_camera_cut():
    def case(cameras):
        m = depth_measure(n=20, cameras=cameras)
        for d in m["drawings"][4:]:
            d["set"]["rock"]["box"] = BESIDE
        return grey_flags(m)

    assert len(case(None)) == 1  # four drawings in one run: 0.33 s
    assert case({2: "Other", 3: "Other"}) == []  # cut in the middle: two runs of 0.17 s


def test_same_grey_a_named_subject_that_is_not_found_is_one_must_fix_flag():
    flags, _n, _f = run_depth(depth_measure(), subject="ghost")
    assert [f.id for f in flags if f.check == "depth"] == ["S04:depth:unmeasured:ghost"]
    assert flags[0].must_fix and not [f for f in flags if f.check == "same_grey"]


def test_same_grey_without_a_measured_character_has_no_subject_and_no_flag():
    m = depth_measure()
    for d in m["drawings"]:
        d["chars"] = {}
    m["characters"] = {}
    assert grey_flags(m) == []


# --- travel

def travel_measure(n=12, move=0.3, xs=None, hs=None, masses=None, cameras=None, step=2, ext=(0.3, 0.3, 0.6)):
    """The subject mira walks `move` metres per drawing; its box centre x is xs[i], its height hs[i]. `masses` is
    {name: [box centre x per drawing]}."""
    rows = []
    for i in range(n):
        x = xs[i] if xs else 0.5
        h = hs[i] if hs else 0.3
        c = char(h)
        c["box"] = [x - 0.05, 0.3, x + 0.05, 0.3 + h]
        c["world"] = [i * move, 4.0, 0.3]
        c["ext_m"] = list(ext)
        rows.append({"mira": c})
    m = measure(rows, step=step, names=("mira",), cameras=cameras)
    masses = {} if masses is None else masses
    for i, d in enumerate(m["drawings"]):
        d["set"] = {k: mass([v[i] - 0.1, 0.5, v[i] + 0.1, 0.7], (4.0, 4.4)) for k, v in masses.items()}
    m["set_objects"] = {k: meta(grey=0.1 * (j + 2)) for j, k in enumerate(masses)}
    return m


def travel_flags(m, travel=False, subject=None):
    return [f for f in run_depth(m, travel=travel, subject=subject)[0] if f.check == "travel"]


STILL = [0.5] * 12


def test_travel_subject_that_does_not_travel_is_skipped_with_a_note_when_asked_for():
    m = travel_measure(move=0.0)
    assert travel_flags(m, travel=True) == []
    notes = run_depth(m, travel=True)[1]
    assert any("travel: skipped; mira does not travel" in n for n in notes)
    assert not any(n.startswith("travel") for n in cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx())[1])


def test_travel_nothing_moves_is_a_flag_with_the_numbers():
    m = travel_measure(masses={"log": STILL})
    [f] = travel_flags(m)
    assert f.id == "S04:travel" and f.severity == "medium"
    assert "mira travels 3.3 m (5.5 body lengths) but stays within 0.00 of the frame width" in f.message
    assert "no set object moves more than 0.00 of the frame width" in f.message and "will not read" in f.message
    assert "separate masses at several depths" in f.fix
    assert travel_flags(m, travel=True)[0].must_fix
    assert any("mira travels 3.3 m" in t for t in run_depth(m)[2])


def test_travel_no_masses_has_its_own_message():
    [f] = travel_flags(travel_measure())
    assert "no separate set objects to measure" in f.message and "Build masses" in f.fix and "separate objects" in f.fix


def test_travel_subject_moving_across_the_frame_reads():
    xs = [0.2 + 0.4 * i / 11 for i in range(12)]
    assert travel_flags(travel_measure(xs=xs)) == []
    xs = [0.2 + 0.24 * i / 11 for i in range(12)]
    assert travel_flags(travel_measure(xs=xs)) != []  # 0.24 is under 0.25


def test_travel_a_static_mass_streaming_past_reads():
    stream = [0.7 - 0.2 * i / 11 for i in range(12)]
    assert travel_flags(travel_measure(masses={"log": stream})) == []
    slow = [0.7 - 0.08 * i / 11 for i in range(12)]
    assert travel_flags(travel_measure(masses={"log": slow})) != []  # 0.08 is under 0.10


def test_travel_a_mass_wider_than_the_frame_still_streams_past():
    stream = [0.7 - 0.2 * i / 11 for i in range(12)]
    m = travel_measure(masses={"log": stream})
    for d in m["drawings"]:  # a treeline wider than the frame: its box is never half in frame
        d["set"]["log"]["seen"] = 0.3
    assert travel_flags(m, travel=True) == []


def test_travel_a_mass_seen_on_too_few_drawings_does_not_count():
    m = travel_measure(masses={"log": [0.7 - 0.05 * i for i in range(12)]})
    for d in m["drawings"][2:]:
        d["set"]["log"]["seen"] = 0.0  # off screen but for two drawings
    assert travel_flags(m) != []


def test_travel_a_subject_scale_change_reads():
    hs = [0.2 + 0.2 * i / 11 for i in range(12)]  # twice as big
    assert travel_flags(travel_measure(hs=hs, masses={"log": STILL})) == []
    hs = [0.2 + 0.07 * i / 11 for i in range(12)]  # 1.35 times
    assert travel_flags(travel_measure(hs=hs, masses={"log": STILL})) != []


def test_travel_a_camera_cut_breaks_the_sums():
    xs = [0.30 + 0.15 * i / 5 for i in range(6)] + [0.55 + 0.15 * i / 5 for i in range(6)]
    cut = {i: "Other" for i in range(6, 12)}
    assert travel_flags(travel_measure(xs=xs, masses={"log": STILL})) == []  # one take: 0.40 across
    assert travel_flags(travel_measure(xs=xs, masses={"log": STILL}, cameras=cut)) != []  # two takes: 0.15 each


def test_travel_follows_the_character_that_moves_furthest_unless_named():
    m = travel_measure(masses={"log": STILL})
    for d in m["drawings"]:
        c = char(0.3)
        c["world"] = [9.0, 1.0, 0.3]
        c["ext_m"] = [0.3, 0.3, 0.6]
        d["chars"]["chaser"] = c
    m["characters"]["chaser"] = {"instances": ["chaser"], "facing_source": None, "found_by": "collection",
                                 "unmeasured": False}
    [f] = travel_flags(m)
    assert "mira travels" in f.message
    assert travel_flags(m, subject="chaser") == []  # chaser stands still
    assert any("chaser does not travel" in n for n in run_depth(m, subject="chaser")[1])


def test_travel_named_subject_not_found_is_one_must_fix_flag_and_a_note():
    m = travel_measure(masses={"log": STILL})
    flags, notes, _f = run_depth(m, subject="ghost")
    assert [f.id for f in flags if f.must_fix] == ["S04:depth:unmeasured:ghost"]
    assert any("travel: skipped; the subject ghost is not in the shot's cast" in n for n in notes)


def test_travel_ones_and_twos_give_the_same_verdict():
    for step in (1, 2):
        [f] = travel_flags(travel_measure(masses={"log": STILL}, step=step))
        assert f.longest_run_s == pytest.approx(12 * step / 24)


# ---------------------------------------------------------------- review follow-ups

def test_facing_declared_but_never_judged_is_a_flag_not_silence():
    # seen only 0.3 on every drawing: nothing could be judged
    m = measure([{"mira": face_char(0.0, seen=0.3)}] * 20, names=("mira",))
    [f] = cc.evaluate_flags(m, face_intents(mira="profile_right"), ctx())[0]
    assert f.id == "S04:facing:notjudged:mira" and f.severity == cc.MEDIUM
    assert "declared but not judged" in f.message and "never at least half in frame" in f.message
    # a window past the end of the shot
    [f] = run_facing([90.0] * 20, {"face": "profile_right", "from_s": 10, "to_s": 12})[0]
    assert f.id == "S04:facing:notjudged:chaser" and "window" in f.message
    # no angle on any drawing
    m = measure([{"mira": face_char(None)}] * 20, names=("mira",))
    [f] = cc.evaluate_flags(m, face_intents(mira="front"), ctx())[0]
    assert "no drawing has an angle" in f.message


def test_size_declared_but_never_judged_is_a_flag():
    rows = [{"mira": char(0.3), "chaser": char(0.36, seen=0.3)}] * 20
    (f,), notes, _f = run_size(rows)
    assert f.id == "S04:size:notjudged:chaser>mira" and f.severity == cc.MEDIUM and notes
    assert "declared but not judged" in f.message


def test_facing_window_ends_before_to_s():
    degs = [90.0] * 24 + [0.0]  # the last drawing sits exactly at 2.0 s
    assert run_facing(degs, {"face": "profile_right", "to_s": 2.0})[0] == []


def test_facing_a_cut_between_opposite_facings_is_not_one_label():
    degs = [0.0] * 10 + [180.0] * 10
    flags, _n, facts = run_facing(degs, "front")
    assert facts == ["chaser turns between front and back (readings from 0 to 180 deg)"]
    assert "profile right" not in facts[0]


def test_facing_back_does_not_print_a_wrapped_range():
    _flags, _n, facts = run_facing([175.0, -175.0, 180.0] * 4, "back")
    assert facts == ["chaser faces back (median 180 deg), within 5 deg either side"]
    assert "-175" not in facts[0]
    # no label fits between two named directions
    _flags, _n, facts = run_facing([67.0] * 12, "profile_right")
    assert "faces unknown" not in facts[0]


def test_evaluate_puts_must_fix_first_even_when_a_should_fix_runs_and_sorts_first():
    m = measure([{"a": face_char(None, visible=False)}] * 6, names=("a", "b"), unmeasured=("b",))
    flags, _n, _f = cc.evaluate_flags(m, face_intents(a="front", b="front"), ctx())
    assert [f.severity for f in flags] == [cc.HIGH, cc.MEDIUM]
    assert flags[0].id == "S04:facing:unmeasured:b"


def test_check_clay_json_exits_one_on_must_fix(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    _film(film, BAD)
    assert main(["check-clay", "S04", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["checks"]["flags"]


def test_an_ask_between_the_true_ratio_and_the_slack_is_not_impossible():
    rows = [{"mira": char(0.3), "chaser": char(0.31)}] * 20
    (flag,), _n, _f = run_size(rows, ask=1.55, heights={"chaser": 90, "mira": 60})
    assert "too far or its pose too low" in flag.fix and "caps the ratio" not in flag.message


def test_same_grey_a_small_depth_gap_does_not_flag():
    m = depth_measure(log=([0.2, 0.5, 0.8, 0.9], (3.0, 3.2)), rock=([0.4, 0.5, 0.6, 0.7], (3.5, 4.5)))
    assert grey_flags(m) == []  # ratio 1.29 but the gap is 0.3 m


def test_same_grey_subject_a_little_off_a_mass_is_not_touching():
    m = depth_measure(subject_box=[0.85, 0.5, 0.95, 0.9])  # 0.05 from the log's edge
    assert grey_flags(m) == []


# ---------------------------------------------------------------- the reveal check (#41)

AREA = 640 * 360
PLANK_BOX = [0.4, 0.5, 0.6, 0.6]


def share(s):
    """A number of pixels that is `s` of the frame at 640 x 360."""
    return round(s * AREA)


def reveal_measure(rows, held=None, mover="door_leaf", step=2, corners=0.0, name="plank", kind="mass",
                   cameras=None, **meta_extra):
    """One still piece (`name`, a mass unless `kind` says otherwise) and one moving set object. `rows` has one entry
    per drawing: `(covered, uncovered)` pixels the mover takes from the piece against the held pass (an int is
    `covered` alone, a dict is the whole `by`, None: the pass counted no pixel of the piece there). `held` is the
    pixels the held pass shows of the piece (default 3% of the frame)."""
    m = measure([{} for _ in rows], step=step, cameras=cameras)
    for d, r in zip(m["drawings"], rows):
        if r is not None:
            by, unc = (r, 0) if isinstance(r, (int, dict)) else r
            by = by if isinstance(by, dict) else ({mover: by} if by else {})
            unc = unc if isinstance(unc, dict) else ({mover: unc} if unc else {})
            held_px = share(0.03) if held is None else held
            d["cover"] = {name: {"vis_px": held_px - sum(by.values()) + sum(unc.values()), "held_px": held_px,
                                 "by": by, "unc": unc}}
    m["set_objects"] = {name: meta(kind=kind, corners_moved_m=corners, **meta_extra),
                        mover: meta(kind="moving", moved_m=2.0, corners_moved_m=2.0)}
    m["vis_size"] = [640, 360]
    return m


def reveal(m, intents=None):
    flags, notes, facts = cc.evaluate_flags(m, intents or cc.parse_intents(None, "w"), ctx())
    return [f for f in flags if f.check == "reveal"], [n for n in notes if n.startswith("reveal")]


def test_reveal_flags_a_still_mass_that_a_mover_uncovers_and_names_the_mover():
    m = reveal_measure([0] * 4 + [(0, share(0.02))] * 6)
    (f,), _notes = reveal(m)
    assert f.id == "S04:reveal:plank" and f.check == "reveal"
    assert "at 0.3 s what door_leaf hides of it differs from the same view with every moving object at its first pose" in f.message
    assert "0.0% of the frame covered and 2.0% uncovered" in f.message and "plank stands still" in f.message
    assert "door_leaf" in f.fix and "plank" in f.fix and '"measure": false' in f.fix
    assert f.worst["i"] == 4 and f.worst["covered_px"] == 0 and f.worst["uncovered_px"] == share(0.02)
    assert f.ranges_s == [[pytest.approx(4 / 12), pytest.approx(10 / 12)]]


def test_reveal_a_mover_that_arrives_covers_the_piece():
    (f,), _ = reveal(reveal_measure([0] * 4 + [share(0.02)] * 6))
    assert "2.0% of the frame covered and 0.0% uncovered" in f.message


def test_reveal_judges_every_drawing_and_says_nothing_about_the_camera():
    # the measure holds no camera data: the same rows are judged the same whatever the camera did
    flags, notes = reveal(reveal_measure([0] * 4 + [(share(0.01), share(0.02))] * 6))
    assert [f.id for f in flags] == ["S04:reveal:plank"] and notes == []
    assert "1.0% of the frame covered and 2.0% uncovered" in flags[0].message
    assert reveal(reveal_measure([0] * 10)) == ([], [])  # a held pass equal to the full one: nothing changed


def _with_apart(m, far=None, edge=None, name="plank", mover="door_leaf"):
    for d in m["drawings"]:
        row = (d.get("cover") or {}).get(name)
        if row and row["unc"]:
            if far:
                row["far"] = {mover: far}
            if edge:
                row["edge"] = {mover: edge}
    return m


def test_reveal_reports_what_a_mover_uncovers_away_from_itself_and_along_an_edge_without_flagging():
    rows = [0] * 4 + [(0, share(0.0005))] * 6  # the net change is too small to flag
    plain = reveal_measure(rows)
    m = _with_apart(reveal_measure(rows), far=share(0.01), edge=share(0.004))
    assert reveal(plain) == ([], [])
    flags, notes = reveal(m)
    assert flags == []
    assert notes == ["reveal (not calibrated): door_leaf uncovers 1.0% of the frame of plank away from itself, 0.4% "
                     "along an edge. It is not a flag yet."]


def test_reveal_note_leaves_flags_exit_code_and_gate_as_they_were():
    rows = [0] * 4 + [(0, share(0.02))] * 6
    before = cc.evaluate_flags(reveal_measure(rows), cc.parse_intents(None, "w"), ctx())
    after = cc.evaluate_flags(_with_apart(reveal_measure(rows), far=share(0.02), edge=share(0.02)),
                              cc.parse_intents(None, "w"), ctx())
    assert [asdict(f) for f in before[0]] == \
        [asdict(f) for f in after[0]]
    assert before[2] == after[2]


def test_reveal_note_is_silent_below_the_minimum_share_or_with_no_counts():
    rows = [0] * 4 + [(0, share(0.02))] * 6
    assert reveal(_with_apart(reveal_measure(rows), far=share(0.001), edge=share(0.001)))[1] == []
    assert reveal(reveal_measure(rows))[1] == []


def test_reveal_judges_the_net_change_not_the_sum_of_cover_and_uncover():
    # a fan that turns, a cart that crosses a wall: as much covered as uncovered, the piece shows the same
    assert reveal(reveal_measure([0] * 4 + [(share(0.02), share(0.02))] * 6, held=share(0.1))) == ([], [])
    # the difference reaches the need (20% of 3% = 0.6% of the frame)
    (f,), _ = reveal(reveal_measure([0] * 4 + [(share(0.03), share(0.02))] * 6))
    assert "3.0% of the frame covered and 2.0% uncovered, so it shows 1.0% of the frame less" in f.message
    (f,), _ = reveal(reveal_measure([0] * 4 + [(share(0.02), share(0.03))] * 6))
    assert "so it shows 1.0% of the frame more" in f.message
    assert reveal(reveal_measure([0] * 4 + [(share(0.025), share(0.02))] * 6)) == ([], [])


@pytest.mark.parametrize("changed,flagged", [(0.0038, False), (0.0042, True)])
def test_reveal_change_boundary_20_percent_of_a_small_piece(changed, flagged):
    # the piece shows 2% of the frame in the held pass, so 20% of it is 0.4% of the frame
    m = reveal_measure([0] * 4 + [(0, share(changed))] * 6, held=share(0.02))
    assert bool(reveal(m)[0]) is flagged


def test_reveal_ignores_a_tiny_patch():
    assert reveal(reveal_measure([0] * 4 + [(0, share(0.0019))] * 6, held=share(0.0005))) == ([], [])
    assert reveal(reveal_measure([0] * 4 + [(0, share(0.0021))] * 6, held=share(0.0005)))[0]


def test_reveal_judges_a_big_floor_by_the_share_of_the_frame():
    # a floor of 40% of the frame: 20% of it would be 8%, but a swinging door that hides 2.5% of the frame is a reveal
    m = reveal_measure([0] * 4 + [share(0.025)] * 6, held=share(0.4), name="set_hall_floor", kind="ground")
    (f,), _ = reveal(m)
    assert f.id == "S04:reveal:set_hall_floor" and "set_hall_floor stands still" in f.message
    assert reveal(reveal_measure([0] * 4 + [share(0.015)] * 6, held=share(0.4), name="set_hall_floor",
                                 kind="ground")) == ([], [])


def test_reveal_names_every_mover_that_changes_it_most_changing_first():
    rows = [{}] * 4 + [{"door_leaf": share(0.01), "cart": share(0.02)}] * 6
    (f,), _ = reveal(reveal_measure(rows))
    assert "what cart, door_leaf hides of it" in f.message and f.fix.startswith("Place or time cart ")


def test_reveal_severity_follows_the_share_and_the_longest_run():
    (long_run,), _ = reveal(reveal_measure([0] * 4 + [share(0.02)] * 36))  # a 3 s run
    assert long_run.severity == cc.HIGH
    (mid,), _ = reveal(reveal_measure([0] * 14 + [share(0.02)] * 4 + [0] * 14))  # 0.33 s of 32 drawings
    assert mid.severity == cc.MEDIUM
    assert reveal(reveal_measure([0] * 10 + [share(0.02)] * 2)) == ([], [])  # 0.17 s: no flag


def test_reveal_runs_do_not_cross_a_camera_cut():
    cut = {i: "B" for i in range(6, 12)}
    # each take's first drawing is its own base pose: a take that starts changed has no earlier drawing to flag
    assert reveal(reveal_measure([0] * 5 + [share(0.02)] + [0] * 6, cameras=cut)) == ([], [])
    (f,), _ = reveal(reveal_measure([0] * 6 + [0] * 3 + [share(0.02)] * 3, cameras=cut))
    assert f.worst["i"] == 9


def test_reveal_is_silent_for_an_object_that_moves_itself():
    rows = [0] * 4 + [share(0.02)] * 6
    assert reveal(reveal_measure(rows, corners=0.05)) == ([], [])
    assert reveal(reveal_measure(rows, corners=0.02))[0]  # exactly OBJ_STATIC_M: still steady
    assert reveal(reveal_measure(rows, corners=None)) == ([], [])  # an old report has no record: not judged


def test_reveal_is_silent_when_nothing_changes_or_the_pass_counted_nothing():
    assert reveal(reveal_measure([0] * 10)) == ([], [])
    assert reveal(reveal_measure([None] * 10)) == ([], [])


def test_reveal_needs_a_still_piece_and_ignores_backdrops_and_excluded_pieces():
    for extra in ({"kind": "backdrop"}, {"kind": "excluded"}, {"sampled": False}, {"kind": "moving"}):
        assert reveal(reveal_measure([0] * 4 + [share(0.02)] * 6, **extra)) == ([], []), extra


def test_reveal_skips_drawings_with_no_count():
    rows = [0] * 4 + [None] * 3 + [share(0.02)] * 3
    (f,), _ = reveal(reveal_measure(rows))
    assert f.worst["i"] == 7


def test_reveal_ones_and_twos_give_the_same_verdict():
    twos = reveal(reveal_measure([0] * 4 + [share(0.02)] * 6, step=2))[0][0]
    ones = reveal(reveal_measure([0] * 8 + [share(0.02)] * 12, step=1))[0][0]
    assert (ones.severity, ones.message) == (twos.severity, twos.message)
    assert ones.ranges_s[0] == pytest.approx(twos.ranges_s[0]) and ones.worst["t"] == pytest.approx(twos.worst["t"])


def test_reveal_old_report_without_cover_data_is_silent_and_a_vis_error_is_one_note():
    m = reveal_measure([0] * 4 + [share(0.02)] * 6)
    old = {**m, "drawings": [{k: v for k, v in d.items() if k != "cover"} for d in m["drawings"]]}
    assert reveal(old) == ([], [])
    del m["vis_size"]
    assert reveal(m) == ([], [])
    m["vis_error"] = "RuntimeError: boom"
    assert reveal(m) == ([], ["reveal: not checked; the visible-area pass failed (RuntimeError: boom)"])


def test_an_instanced_mover_with_cover_data_is_judged_like_a_plain_one_and_needs_no_note():
    m = reveal_measure([0] * 4 + [(0, share(0.02))] * 6, mover="doors/leaf")
    flags, notes = reveal(m)
    assert [f.id for f in flags] == ["S04:reveal:plank"] and notes == []
    assert "doors/leaf" in flags[0].message


def test_reveal_names_what_the_pass_gave_no_id_and_an_old_report_is_silent():
    m = reveal_measure([0] * 4 + [share(0.02)] * 6, mover="doors/leaf")
    m["vis_uncounted"] = ["doors/leaf", "mira_foot_L"]  # a foot is not a set object: the reveal does not name it
    flags, notes = reveal(m)
    assert len(notes) == 1 and "doors/leaf has no id in the pass" in notes[0] and "mira_foot_L" not in notes[0]
    assert "inside a collection instance" not in notes[0]
    del m["vis_uncounted"]
    assert reveal(m)[1] == []  # a report that has per-instance ids and no list: nothing is missing
    m["vis_uncounted"] = ["unknown"]
    assert reveal(m)[1] == []


def test_a_report_from_before_instanced_objects_had_ids_still_warns_that_the_mover_is_not_measured():
    m = reveal_measure([0] * 4 + [share(0.02)] * 6, mover="doors/leaf")
    for v in m["set_objects"].values():
        del v["ground"]  # what a 0.16 report has
    notes = reveal(m)[1]
    assert len(notes) == 1 and "doors/leaf moves inside a collection instance" in notes[0]
    m["vis_uncounted"] = ["doors/leaf"]  # the list names it already: one note, not two
    assert len(reveal(m)[1]) == 1


def test_build_report_keeps_cover_vis_size_and_vis_error():
    m = reveal_measure([0] * 4 + [share(0.02)] * 6)
    r = cc.build_report("S04", m, clay_sha256="a" * 64)
    assert r["vis_size"] == [640, 360] and "vis_error" not in r and "vis_uncounted" not in r
    m["vis_uncounted"] = ["x/y"]
    assert cc.build_report("S04", m, clay_sha256="a" * 64)["vis_uncounted"] == ["x/y"]
    del m["vis_uncounted"]
    assert r["drawings"][4]["cover"]["plank"]["by"] == {"door_leaf": share(0.02)}
    assert r["drawings"][4]["cover"]["plank"]["held_px"] == share(0.03)
    flags, _n, _f = cc.evaluate_flags(r, cc.parse_intents(None, "w"), ctx())  # the check runs on the built report
    assert [f.id for f in flags if f.check == "reveal"] == ["S04:reveal:plank"]
    del m["vis_size"]
    m["vis_error"] = "RuntimeError: boom"
    r = cc.build_report("S04", m, clay_sha256="a" * 64)
    assert r["vis_error"] == "RuntimeError: boom" and "vis_size" not in r


def test_a_report_from_before_the_held_pass_still_runs_the_check():
    """An old report holds `cam_pv`, `movers` and a `cover` of the open pass (no `held_px`, no `unc`): it is read
    and the reveal is silent, as it is when the report has no `cover` at all."""
    m = reveal_measure([0] * 4 + [share(0.02)] * 6)
    for d in m["drawings"]:
        d["cover"] = {"plank": {"vis_px": share(0.01), "by": {"door_leaf": share(0.02)}}}
        d["cam_pv"], d["movers"] = [0.0] * 16, {"door_leaf": [0.3, 0.3, 0.5, 0.9]}
        d["set"] = {"plank": {"box": PLANK_BOX, "seen": 1.0, "depth_range": [5.0, 6.0], "behind": False, "vis_px": 5}}
    assert reveal(m) == ([], [])


# the low step

def step_measure(piece=(0.0, 0.0, 0.0, 1.0, 0.12, 0.03), mover=(1.0, 0.0, 0.02, 2.0, 1.0, 2.0), floor_top=0.0,
                 n=10, shown=share(0.003), kind="mass", **own):
    """A floor (ground, top at `floor_top`), a low `piece` and a mover that sweeps `mover`, a world box
    [x0, y0, z0, x1, y1, z1] in metres; the piece shows `shown` pixels on every drawing."""
    m = measure([{} for _ in range(n)])
    for d in m["drawings"]:
        d["cover"] = {"sill": {"vis_px": shown, "held_px": shown, "by": {}, "unc": {}}}
    m["set_objects"] = {
        "floor": meta(kind="ground", corners_moved_m=0.0, world_box=[-5, -5, -0.1, 5, 5, floor_top]),
        "sill": meta(**{"kind": kind, "corners_moved_m": 0.0, "world_box": list(piece), **own}),
        "door_leaf": meta(kind="moving", moved_m=1.0, corners_moved_m=1.0, world_box=list(mover))}
    m["vis_size"] = [640, 360]
    return m


def steps(m):
    return [f for f in reveal(m)[0] if f.id.startswith("S04:reveal:step:")]


def test_low_step_flags_a_still_sill_beside_a_mover_and_says_it_is_a_should_fix():
    (f,) = steps(step_measure())
    assert f.id == "S04:reveal:step:sill" and f.severity == cc.MEDIUM
    assert "sill is a low step (3.0 cm high) 0 cm from where door_leaf moves" in f.message
    assert "a step that grows" in f.message and "door_leaf" in f.fix and "level with the floor" in f.fix
    assert f.worst == {"height_cm": 3.0, "gap_cm": 0.0, "mover": "door_leaf"}


@pytest.mark.parametrize("height,flagged", [(0.004, False), (0.005, True), (0.08, True), (0.09, False)])
def test_low_step_height_bounds(height, flagged):
    assert bool(steps(step_measure(piece=(0.0, 0.0, 0.0, 1.0, 0.12, height)))) is flagged


@pytest.mark.parametrize("x0,flagged", [(1.04, True), (1.06, False)])
def test_low_step_near_means_within_a_few_cm_of_the_swept_box(x0, flagged):
    m = step_measure(piece=(0.0, 0.0, 0.0, 1.0, 0.12, 0.03), mover=(x0, 0.0, 0.02, x0 + 1.0, 1.0, 2.0))
    assert bool(steps(m)) is flagged


def test_low_step_must_stand_on_the_ground():
    assert steps(step_measure(piece=(0.0, 0.0, 0.5, 1.0, 0.12, 0.53), mover=(1.0, 0.0, 0.5, 2.0, 1.0, 2.0))) == []
    # a piece sunk into a thick floor stands on it when its top is a step above the floor's top
    assert steps(step_measure(piece=(0.0, 0.0, -0.2, 1.0, 0.12, 0.03)))


def test_low_step_is_measured_from_the_ground_top_not_from_zero():
    m = step_measure(piece=(0.0, 0.0, 1.0, 1.0, 0.12, 1.03), mover=(1.0, 0.0, 1.0, 2.0, 1.0, 3.0), floor_top=1.0)
    assert [f.id for f in steps(m)] == ["S04:reveal:step:sill"]


def test_low_step_a_ground_piece_raised_above_the_floor_is_a_step_too():
    m = step_measure(kind="ground")
    assert [f.id for f in steps(m)] == ["S04:reveal:step:sill"]


def test_a_floor_that_moves_is_a_mover_and_names_itself_in_the_reveal():
    m = reveal_measure([0] * 4 + [share(0.025)] * 6, held=share(0.4), name="set_hall_floor", kind="ground",
                       mover="trapdoor")
    m["set_objects"]["trapdoor"]["ground"] = True  # a floor panel that slides: ground by what it is, moving by what it does
    (f,), _ = reveal(m)
    assert f.id == "S04:reveal:set_hall_floor" and "what trapdoor hides of it" in f.message


def test_low_step_the_ground_reference_ignores_a_floor_that_moves():
    m = step_measure()
    m["set_objects"]["lift_floor"] = meta(kind="moving", ground=True, moved_m=2.0, corners_moved_m=2.0,
                                          world_box=[-5, -5, -2.1, 5, 5, -2.0])
    assert [f.id for f in steps(m)] == ["S04:reveal:step:sill"]  # the still floor's top stays the reference
    for v in m["set_objects"].values():
        v.pop("ground", None)  # an old report has no flag: its kinds say the same
    assert [f.id for f in steps(m)] == ["S04:reveal:step:sill"]


def test_low_step_the_floor_itself_and_a_tall_piece_are_not_steps():
    assert steps(step_measure(piece=(0.0, 0.0, 0.0, 1.0, 1.0, 0.0))) == []
    assert steps(step_measure(piece=(0.0, 0.0, 0.0, 1.0, 1.0, 1.0))) == []


def test_low_step_needs_a_mover_a_visible_piece_and_a_still_piece():
    m = step_measure()
    del m["set_objects"]["door_leaf"]
    assert steps(m) == []
    assert steps(step_measure(shown=5)) == []                      # 5 px: not seen
    assert steps(step_measure(corners_moved_m=0.5)) == []         # it moves itself
    old = step_measure()
    for o in old["set_objects"].values():
        o.pop("world_box")
    assert steps(old) == []                                        # an old report has no world boxes


def test_low_step_shows_for_long_enough_to_count():
    m = step_measure()
    for d in m["drawings"][1:]:
        d["cover"] = {}
    assert steps(m) == []  # one drawing, 0.17 s


def test_build_report_keeps_world_box():
    r = cc.build_report("S04", step_measure(), clay_sha256="a" * 64)
    assert r["set_objects"]["sill"]["world_box"] == [0.0, 0.0, 0.0, 1.0, 0.12, 0.03]


# ---------------------------------------------------------------- the feet check (#42)

def feet_measure(feet, step=2, cameras=None):
    """One character `mira`. `feet` is {part: one entry per drawing}; an entry is a sole height in metres (a foot in
    frame, 50 px visible, no support height), a (sole, seen, vis_px[, support]) tuple, or None (the part is not on this drawing)."""
    feet = feet if isinstance(feet, dict) else {"mira_foot_L": feet}
    rows = []
    for i in range(max(len(v) for v in feet.values())):
        c = char(0.3)
        c["feet"] = {part: ([e, 1.0, 50] if isinstance(e, (int, float)) else list(e))
                     for part, series in feet.items() for e in [series[i]] if e is not None}
        rows.append({"mira": c})
    m = measure(rows, step=step, names=("mira",), cameras=cameras)
    m["vis_size"] = [640, 360]
    return m


def feet_flags(m, kind=None):
    flags, notes, _facts = cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx())
    return [f for f in flags if f.check == "feet" and (kind is None or f.id.split(":")[2] == kind)], notes


HIDDEN = (0.0, 0.0, 0)  # a foot behind a door leaf: no pixels
PLANTED = [0.0] * 10


def test_feet_first_seen_in_the_air_flags_with_the_lift_and_time():
    (f,), _ = feet_flags(feet_measure([HIDDEN] * 4 + [0.06] + PLANTED))
    assert f.id == "S04:feet:entry:mira" and f.check == "feet" and f.severity == cc.MEDIUM  # 6 cm: under the 8 cm that is must-fix
    assert "mira's foot_L first shows 6 cm above the surface under it at 0.3 s, as it comes into the frame." in f.message
    assert "contact part in the air" in f.message and "reads as a jump or a drop" in f.message
    assert "entries in all" not in f.message and "foot" not in f.message.split("foot_L", 1)[1]
    assert "contact parts" in f.fix and "sliding in" in f.fix and "2 cm" in f.fix
    assert f.worst == {"i": 4, "t": pytest.approx(4 / 12), "foot": "mira_foot_L", "lift_cm": 6.0}
    assert f.ranges_s == [[pytest.approx(4 / 12), pytest.approx(5 / 12)]] and f.share == 1.0


def test_feet_entering_standing_is_clean():
    # the issue's working fix: planted at the frame edge, then lifts of 1.5 cm at 3 steps a second
    cycle = [0.0, 0.015, 0.015, 0.0]
    assert feet_flags(feet_measure([HIDDEN] * 3 + [0.0] * 3 + cycle * 3)) == ([], [])


@pytest.mark.parametrize("lift,seen,expect", [(0.030, 1.0, None), (0.035, 1.0, cc.MEDIUM), (0.08, 1.0, cc.HIGH),
                                               (0.08, 0.4, cc.MEDIUM), (0.079, 1.0, cc.MEDIUM)])
def test_feet_entry_lift_edges(lift, seen, expect):
    flags, _ = feet_flags(feet_measure([HIDDEN] * 2 + [(lift, seen, 50)] + PLANTED))
    assert [f.severity for f in flags] == ([expect] if expect else [])


@pytest.mark.parametrize("vis", [[0] * 6 + [40] * 7,  # behind something, then uncovered
                                 [40] * 3 + [11] * 3 + [40] * 7,  # small in mid-jump: under the threshold, then over
                                 [40] * 13], ids=["uncovered", "flicker", "there from the start"])
def test_feet_a_part_that_did_not_come_from_outside_the_frame_is_no_entry(vis):
    sole = [0.0] * 6 + [0.05] * 3 + [0.0] * 4
    assert feet_flags(feet_measure([(z, 1.0, v) for z, v in zip(sole, vis)])) == ([], [])
    assert feet_flags(feet_measure([(0.09, 1.0, v) for v in vis])) == ([], [])  # in the air the whole time


@pytest.mark.parametrize("before", [(0.06, 0.0, 0), (0.06, 0.4, 3)], ids=["outside", "partly outside"])
def test_feet_a_part_from_beyond_the_edge_that_is_first_hidden_still_counts(before):
    (f,), _ = feet_flags(feet_measure([before] * 2 + [(0.06, 1.0, 0)] * 2 + [(0.06, 1.0, 50)] + PLANTED))
    assert f.worst["i"] == 4


def test_feet_a_part_cut_by_the_edge_that_flickers_is_no_entry():
    assert feet_flags(feet_measure([(0.09, 0.6, v) for v in (40, 40, 3, 3, 40, 40, 40, 40)])) == ([], [])


def test_feet_hidden_then_uncovered_standing_is_clean():
    assert feet_flags(feet_measure([(0.0, 1.0, 0)] * 6 + [(0.0, 1.0, 40)] * 6)) == ([], [])


def test_feet_without_vis_px_fall_back_to_seen():
    m = feet_measure([(0.0, 0.0, None)] * 4 + [(0.06, 0.5, None)] + [(0.0, 1.0, None)] * 8)
    (f,), _ = feet_flags(m)
    assert f.worst["i"] == 4  # seen above 0 counts as in frame when there are no pixel counts
    assert feet_flags(feet_measure([(0.0, 0.0, None)] * 6 + [(0.0, 1.0, None)] * 6)) == ([], [])


def test_feet_minimum_is_a_share_of_the_id_frame_not_a_pixel_count():
    ref = [(0.0, 0.0, 0)] * 3 + [(0.06, 1.0, 12)] + [(0.0, 1.0, 12)] * 8  # 12 px of 640 x 360 is in frame
    assert len(feet_flags(feet_measure(ref))[0]) == 1
    assert feet_flags(feet_measure([(0.0, 0.0, 0)] * 3 + [(0.06, 1.0, 11)] + [(0.0, 1.0, 11)] * 8)) == ([], [])
    for size, px, flagged in (([320, 180], 3, 1), ([320, 180], 2, 0), ([1280, 720], 48, 1), ([1280, 720], 47, 0)):
        m = feet_measure([(0.0, 0.0, 0)] * 3 + [(0.06, 1.0, px)] + [(0.0, 1.0, px)] * 8)
        m["vis_size"] = size
        assert len(feet_flags(m)[0]) == flagged, (size, px)


def test_feet_rows_are_copied_not_changed_by_the_share_reading():
    m = feet_measure([0.0] * 4)
    cc._foot_rows(m, "mira")
    assert m["drawings"][0]["chars"]["mira"]["feet"]["mira_foot_L"][2] == 50


def test_low_step_minimum_is_a_share_of_the_id_frame():
    for size, px, flagged in (([640, 360], 12, 1), ([640, 360], 11, 0), ([320, 180], 3, 1), ([320, 180], 2, 0)):
        m = step_measure(shown=px)
        m["vis_size"] = size
        assert len(steps(m)) == flagged, (size, px)
    m = step_measure(shown=50)
    del m["vis_size"]
    assert steps(m) == []  # no frame size: the count cannot be judged


def test_no_pixel_count_constant_in_clay_check():
    """Every count threshold on the id pass is a share of the id frame; a new one must be declared as a share."""
    assert [n for n in vars(cc) if n.endswith("_PX")] == []
    from story_shorts import clay_ids
    assert [n for n in vars(clay_ids) if n.endswith(("_PX", "_REACH"))] == []
    assert cc._min_px({"vis_size": [320, 180]}, cc.FOOT_MIN_SHARE) == 3
    assert cc._min_px({"vis_size": [1, 1]}, cc.FOOT_MIN_SHARE) == 1 and cc._min_px({}, 0.1) is None


def test_feet_one_sunk_sample_does_not_move_the_floor():
    sole = [0.0] * 8 + [-0.02] + [0.0] * 8
    assert feet_flags(feet_measure(sole)) == ([], [])  # the floor stays 0, so no foot reads 2 cm up either
    flags, _ = feet_flags(feet_measure([HIDDEN] * 2 + [0.05] + sole))
    assert len(flags) == 1 and flags[0].worst["lift_cm"] == 5.0


def test_feet_floor_is_the_robust_low_of_the_shot():
    series = [(-0.10, 0.0, 0)] * 2 + [-0.05] + [-0.10] * 8  # a floor 10 cm below zero: the 5 cm lift is from it
    (f,), _ = feet_flags(feet_measure(series))
    assert f.worst["lift_cm"] == 5.0 and f.worst["i"] == 2
    assert feet_flags(feet_measure([-0.10] * 12)) == ([], [])  # everything planted: nothing is lifted


def test_feet_in_the_air_on_the_first_drawing_is_not_an_entry():
    assert feet_flags(feet_measure([0.05] + PLANTED)) == ([], [])


def test_feet_a_foot_leaving_and_reentering_is_judged_again():
    series = PLANTED + [HIDDEN] * 3 + [0.06] + PLANTED
    (f,), _ = feet_flags(feet_measure(series))
    assert f.worst["i"] == 13 and "entries in all" not in f.message and f.share == 1.0


def test_feet_a_camera_cut_starts_afresh():
    cameras = {i: "Cam2" for i in range(10, 15)}
    assert feet_flags(feet_measure(PLANTED + [0.06] + PLANTED[:4], cameras=cameras)) == ([], [])  # there at the cut
    assert feet_flags(feet_measure([HIDDEN] * 10 + [0.06] + PLANTED[:4], cameras=cameras)) == ([], [])  # and before it
    (f,), _ = feet_flags(feet_measure(PLANTED + [HIDDEN, 0.06] + PLANTED[:3], cameras=cameras))
    assert f.worst["i"] == 11


def test_feet_step_rate_five_landings_in_one_second_flags_and_four_do_not():
    cycle = [0.015, 0.0]  # a landing every second drawing: every 1/6 s
    five = feet_measure([0.0] * 3 + cycle * 5 + [0.0] * 4)
    (f,), _ = feet_flags(five, "rate")
    assert f.id == "S04:feet:rate:mira" and f.worst["steps"] == 5
    assert "land 5 times in one second" in f.message and "more than 4 a second reads as a scurry" in f.message
    assert "child" not in f.message and "3 a second or fewer" in f.fix
    four = feet_measure([0.0] * 3 + cycle * 4 + [0.0] * 8)
    assert feet_flags(four, "rate") == ([], [])


def test_feet_a_1_5_cm_six_steps_a_second_scurry_flags_on_twos():
    (f,), _ = feet_flags(feet_measure([0.0] + [0.015, 0.0] * 12), "rate")  # 6 landings a second for 2 s
    assert f.severity == cc.HIGH and f.worst["steps"] == 6
    assert feet_flags(feet_measure([0.0] + [0.015, 0.0, 0.0, 0.0] * 6), "rate") == ([], [])  # 3 a second


def test_feet_a_two_cm_apex_three_steps_a_second_on_twos_counts_three():
    sole = [0.0] + [0.014, 0.014, 0.0, 0.0] * 3 + [0.0] * 2  # sampled apex 1.4 cm of a 2 cm lift, 4 drawings a cycle
    m = feet_measure(sole)
    assert [i for i, _t in cc.foot_landings(m, "mira")] == [3, 7, 11]
    assert feet_flags(m) == ([], [])


def test_feet_step_rate_twos_and_ones_agree():
    twos = feet_measure([0.0] + [0.015, 0.0] * 12, step=2)
    ones = feet_measure([z for z in [0.0] + [0.015, 0.0] * 12 for _ in (0, 1)], step=1)  # the same walk, every frame
    (a,), _ = feet_flags(twos, "rate")
    (b,), _ = feet_flags(ones, "rate")
    assert (a.severity, a.worst["steps"]) == (b.severity, b.worst["steps"])
    assert a.ranges_s[0][0] == pytest.approx(b.ranges_s[0][0], abs=0.1)


def test_feet_lifts_under_one_centimetre_are_not_steps():
    m = feet_measure([0.0, 0.007] * 12)
    assert cc.foot_landings(m, "mira") == [] and feet_flags(m) == ([], [])


def test_feet_hysteresis_counts_a_chatter_around_the_line_once():
    m = feet_measure([0.0] * 3 + [0.009, 0.007, 0.009, 0.006, 0.009, 0.0] + [0.0] * 3)
    assert [i for i, _t in cc.foot_landings(m, "mira")] == [8]


def test_feet_out_of_frame_samples_are_ignored_for_steps():
    off = (0.015, 0.0, 0)
    m = feet_measure([0.0] * 3 + [off, (0.0, 0.0, 0)] * 8 + [0.0] * 3)  # lifting and landing out of frame
    assert cc.foot_landings(m, "mira") == [] and feet_flags(m) == ([], [])


def test_feet_without_data_is_silent_no_note():
    m = measure([{"mira": char(0.3)}] * 12, names=("mira",))
    assert cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx()) == ([], [], [])
    assert feet_flags(feet_measure([0.0, 0.0])) == ([], [])  # fewer than 3 foot samples: not judged


def test_evaluate_runs_reveal_and_feet_after_travel():
    assert [n for n, _fn in cc.CHECKS] == ["size", "facing", "same_grey", "travel", "reveal", "feet", "off_lens"]
    m = feet_measure([HIDDEN] * 2 + [0.05] + PLANTED)
    flags, _n, _f = cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx())
    assert [f.id for f in flags] == ["S04:feet:entry:mira"]


def test_feet_step_rate_a_four_legged_walk_is_not_a_scurry():
    paws = {f"mira_paw_{k}": [[0, 0, 0, 0, 0, 0.02, 0.02, 0][(i + o) % 8] for i in range(36)]
            for k, o in zip(["FL", "FR", "BL", "BR"], [0, 4, 2, 6])}
    assert feet_flags(feet_measure(paws), "rate") == ([], [])


def test_feet_step_rate_a_four_legged_scurry_scales_the_limit():
    paws = {f"mira_paw_{k}": [[0, 0, 0.02, 0][(i + o) % 4] for i in range(36)]
            for k, o in zip(["FL", "FR", "BL", "BR"], [0, 2, 1, 3])}
    (f,), _ = feet_flags(feet_measure(paws), "rate")
    assert f.severity == cc.HIGH and f.worst["steps"] > 8
    assert "4 contact parts" in f.message and "more than 8 a second" in f.message and "6 a second or fewer" in f.fix


def test_feet_a_whole_foot_entry_stays_must_fix_beside_a_higher_edge_entry():
    m = feet_measure({"mira_foot_R": [HIDDEN] * 2 + [(0.09, 1.0, 50)] + PLANTED,
                      "mira_foot_L": [HIDDEN] * 4 + [(0.12, 0.4, 50)] + PLANTED[:8]})
    (f,), _ = feet_flags(m)
    assert f.severity == cc.HIGH and f.worst["foot"] == "mira_foot_R" and f.worst["lift_cm"] == 9.0
    assert "foot_R first shows 9 cm" in f.message and "2 entries in all" in f.message


def test_feet_entries_that_are_all_partly_in_frame_stay_should_fix():
    m = feet_measure({"mira_foot_R": [HIDDEN] * 2 + [(0.09, 0.4, 50)] + PLANTED,
                      "mira_foot_L": [HIDDEN] * 4 + [(0.12, 0.4, 50)] + PLANTED[:8]})
    (f,), _ = feet_flags(m)
    assert f.severity == cc.MEDIUM and f.worst["foot"] == "mira_foot_L"


def test_feet_a_step_onto_a_raised_floor_is_not_a_lift():
    # the sole rises 10 cm as the part steps up onto a platform: the support under it rises with it
    sole = [(0.0, 1.0, 50, 0.0)] * 4 + [(0.10, 1.0, 50, 0.10)] * 8
    assert feet_flags(feet_measure(sole)) == ([], [])
    assert cc.foot_landings(feet_measure(sole), "mira") == []


def test_feet_entering_onto_a_raised_floor_is_not_an_air_entry():
    series = [HIDDEN] * 3 + [(0.10, 1.0, 50, 0.10)] * 4 + [(0.10, 1.0, 50, 0.10)] * 4
    assert feet_flags(feet_measure(series)) == ([], [])


def test_feet_entering_in_the_air_over_a_raised_floor_is_still_a_lift():
    series = [HIDDEN] * 3 + [(0.16, 1.0, 50, 0.10)] + [(0.10, 1.0, 50, 0.10)] * 7
    (f,), _ = feet_flags(feet_measure(series))
    assert f.worst["i"] == 3 and f.worst["lift_cm"] == 6.0  # 6 cm over the platform, not 16 over the floor


def test_feet_steps_on_a_raised_floor_count_from_the_local_lift():
    cycle = [(0.115, 1.0, 50, 0.10), (0.10, 1.0, 50, 0.10)]  # 1.5 cm lifts on a 10 cm platform
    m = feet_measure([(0.0, 1.0, 50, 0.0)] * 3 + cycle * 6)
    assert [i for i, _t in cc.foot_landings(m, "mira")] == [4, 6, 8, 10, 12, 14]


def test_feet_with_no_support_under_a_part_fall_back_to_the_floor():
    # over a void the ray hits nothing (None): the character's own low sole is the floor, as for older files
    series = [(0.0, 0.0, 0, None)] * 4 + [(0.06, 1.0, 50, None)] + [(0.0, 1.0, 50, None)] * 8
    (f,), _ = feet_flags(feet_measure(series))
    assert f.worst["i"] == 4 and f.worst["lift_cm"] == 6.0


def test_feet_one_part_with_support_and_one_without_are_each_judged_their_own_way():
    m = feet_measure({"mira_foot_L": [(0.10, 1.0, 50, 0.10)] * 12, "mira_foot_R": [(0.0, 1.0, 50, None)] * 12})
    assert feet_flags(m) == ([], [])


# ---------------------------------------------------------------- skating and sinking (#42)

def _on(sole, support=0.0, x=0.0):
    return (sole, 1.0, 50, support, [x, 0.0])


def test_feet_a_planted_part_that_slides_along_its_support_is_skating():
    slide = [_on(0.0, x=0.02 * i) for i in range(10)]  # 18 cm over 10 drawings, never lifted
    (f,), _ = feet_flags(feet_measure(slide), "skate")
    assert f.id == "S04:feet:skate:mira" and f.severity == cc.MEDIUM
    assert "planted contact parts slide along the surface under them" in f.message and "4 cm" in f.message
    assert "child" not in f.message and "Hold each of mira's planted" in f.fix


def _flags_with(m, mode, names, kind=None):
    intents = cc.parse_intents({mode: names}, "w")
    flags, notes, _f = cc.evaluate_flags(m, intents, ctx())
    return [f for f in flags if f.check == "feet" and (kind is None or f.id.split(":")[2] == kind)], notes


@pytest.mark.parametrize("names", [["mira"], ["mira_foot_*"], ["MIRA_FOOT_L"]])
def test_feet_a_declared_glide_silences_the_slide_flag_and_says_so(names):
    m = feet_measure([_on(0.0, x=0.02 * i) for i in range(10)])
    flags, notes = _flags_with(m, "glide", names)
    assert flags == []
    assert notes == ["feet: mira's slide (foot_L) not judged, declared in clay_checks (glide)"]


def test_feet_a_glide_of_another_character_leaves_the_slide_flag_and_notes_the_unmatched_name():
    m = feet_measure([_on(0.0, x=0.02 * i) for i in range(10)])
    flags, notes = _flags_with(m, "glide", ["chaser"])
    assert [f.id for f in flags] == ["S04:feet:skate:mira"]
    assert any("glide 'chaser' matches no contact part" in n for n in notes)


def test_feet_a_glide_judges_the_declared_part_for_entry_lift_and_sink():
    entry = feet_measure([HIDDEN] * 4 + [0.06] + PLANTED)
    assert [f.id for f in _flags_with(entry, "glide", ["mira"])[0]] == ["S04:feet:entry:mira"]
    sunk = feet_measure([_on(-0.03)] * 10)
    assert [f.id for f in _flags_with(sunk, "glide", ["mira"])[0]] == ["S04:feet:sink:mira"]


def test_feet_a_float_turns_off_slide_sink_and_entry_lift_for_the_declared_character():
    for m in (feet_measure([_on(0.0, x=0.02 * i) for i in range(10)]), feet_measure([_on(-0.03)] * 10),
              feet_measure([HIDDEN] * 4 + [(0.06, 1.0, 50, 0.0)] + [_on(0.0)] * 10)):
        assert feet_flags(m)[0] != []
        assert _flags_with(m, "float", ["mira"])[0] == []


def test_feet_a_float_notes_each_check_it_turned_off_that_would_have_flagged():
    entry = feet_measure([HIDDEN] * 4 + [(0.12, 1.0, 50, 0.0)] + [_on(0.0)] * 10)  # a whole foot 12 cm up: must-fix
    flags, notes = _flags_with(entry, "float", ["mira"])
    assert flags == [] and notes == ["feet: mira's entry lift (must-fix) not judged, declared in clay_checks (float)"]
    flags, notes = _flags_with(feet_measure([_on(-0.03)] * 10), "float", ["mira"])
    assert flags == [] and notes == ["feet: mira's sink not judged, declared in clay_checks (float)"]
    both = feet_measure([_on(-0.03, x=0.02 * i) for i in range(10)])
    notes = _flags_with(both, "float", ["mira"])[1]
    assert notes == ["feet: mira's slide (foot_L) and sink not judged, declared in clay_checks (float)"]
    assert _flags_with(feet_measure([_on(0.0)] * 10), "float", ["mira"])[1] == []  # nothing to silence, no note


def test_every_switchable_feet_check_has_a_flag_row_for_its_note():
    assert tuple(cc.FEET_FLAGS) == cc.FEET_CHECKS


def test_feet_a_glide_keeps_the_character_in_the_size_check():
    rows = [{"mira": char(0.3), "chaser": char(0.31)}] * 10
    m = measure(rows)
    plain = cc.evaluate_flags(m, sizes(1.3), ctx())[0]
    glide = cc.evaluate_flags(m, {**sizes(1.3), "glide": ["mira", "chaser"], "float": ["mira"]}, ctx())[0]
    assert [f.id for f in glide] == [f.id for f in plain] and plain


def test_feet_a_planted_part_that_holds_still_or_shifts_a_little_is_clean():
    assert feet_flags(feet_measure([_on(0.0)] * 12), "skate") == ([], [])
    assert feet_flags(feet_measure([_on(0.0, x=0.01 * (i % 3)) for i in range(12)]), "skate") == ([], [])


def test_feet_stance_then_stride_is_a_walk_not_skating():
    walk = ([_on(0.0, x=0.0)] * 4 + [_on(0.05, x=0.1), _on(0.05, x=0.2)] + [_on(0.0, x=0.3)] * 4
            + [_on(0.05, x=0.4), _on(0.05, x=0.5)])
    assert feet_flags(feet_measure(walk), "skate") == ([], [])


def test_feet_a_slide_over_two_drawings_is_a_step_not_a_stance():
    short = [_on(0.0, x=0.0), _on(0.0, x=0.3), _on(0.05, x=0.3)] * 3
    assert feet_flags(feet_measure(short), "skate") == ([], [])


def test_feet_without_a_place_or_a_support_are_not_judged_for_skating():
    old = [(0.0, 1.0, 50, 0.0)] * 10  # an older file: no place
    assert feet_flags(feet_measure(old), "skate") == ([], [])
    nothing = [(0.0, 1.0, 50, None, None)] * 10
    assert feet_flags(feet_measure(nothing), "skate") == ([], [])


def _sole(heel, toe, support=0.0):
    """A row with a sole of two ends (x, y each) on the surface; its place is their centre."""
    return (0.0, 1.0, 50, support, [(heel[0] + toe[0]) / 2, (heel[1] + toe[1]) / 2], [list(heel), list(toe)])


def _turned(angle_deg, about=(0.0, 0.0), length=0.2, drift=(0.0, 0.0)):
    """A sole `length` long, centred on (0, 0) at first, turned `angle_deg` about `about`, then moved by `drift`."""
    a = math.radians(angle_deg)
    out = []
    for px in (-length / 2, length / 2):
        dx, dy = px - about[0], 0.0 - about[1]
        out.append([about[0] + dx * math.cos(a) - dy * math.sin(a) + drift[0],
                    about[1] + dx * math.sin(a) + dy * math.cos(a) + drift[1]])
    return _sole(*out)


def _skates(series):
    return bool(feet_flags(feet_measure(series), "skate")[0])


def test_least_move_of_a_sole_is_zero_about_a_point_inside_it_and_clamps_at_a_point_sole():
    assert cc._least_move((-0.1, 0), (0.1, 0), (0.0, -0.1), (0.0, 0.1)) < 1e-9  # a quarter turn about the centre
    assert cc._least_move((0, 0), (0.1, 0), (0.05, 0), (0.15, 0)) == 0.05  # a pure translation
    assert cc._least_move((0, 0), (0, 0), (0.03, 0.04), (0.03, 0.04)) == 0.05  # no length: b is 0, the point's move
    assert abs(cc._least_move((0, 0), (0.1, 0), (0.0, 0.0), (0.2, 0.0)) - 0.0) < 1e-9  # a toe that slides: the heel is still


def test_feet_a_sole_that_travels_is_skating_and_one_that_turns_on_the_spot_is_not():
    assert _skates([_turned(0, drift=(0.005 * i, 0)) for i in range(10)])  # 4.5 cm by the whole sole
    assert not _skates([_turned(4 * i) for i in range(10)])  # 36 degrees about its centre
    assert not _skates([_turned(4 * i, about=(-0.1, 0.0)) for i in range(10)])  # about the heel
    assert not _skates([_turned(4 * i, about=(0.1, 0.0)) for i in range(10)])  # about the toe
    # the centre of a sole that turns about its heel moves further than 4 cm, which the old single point called a slide
    assert math.hypot(*[a - b for a, b in zip(_turned(90, about=(-0.1, 0.0))[4], _turned(0)[4])]) > cc.SKATE_M


def test_feet_a_turn_about_a_point_outside_the_sole_that_also_drifts_is_skating():
    assert _skates([_turned(2 * i, about=(0.11, 0.0), drift=(0.006 * i, 0)) for i in range(10)])


def test_feet_a_sole_on_a_turning_support_holds_its_ends_still():
    # the ends are recorded in the support's own space, so a spinning platform leaves them where they were
    assert not _skates([_turned(0)] * 10)


def test_feet_a_row_without_ends_is_judged_on_its_place_as_before():
    assert _skates([_on(0.0, x=0.02 * i) for i in range(10)])
    assert not _skates([_on(0.0, x=0.01 * (i % 3)) for i in range(10)])
    mixed = [_on(0.0, x=0.02 * i) for i in range(5)] + [_turned(0)] * 5
    assert isinstance(_skates(mixed), bool)  # a row missing ends on either side falls back without a crash


def test_feet_a_part_sunk_into_its_support_is_flagged():
    (f,), _ = feet_flags(feet_measure([_on(-0.03)] * 10), "sink")
    assert f.id == "S04:feet:sink:mira" and f.severity == cc.MEDIUM
    assert "sink into the surface under them" in f.message and "1.5 cm" in f.message
    assert feet_flags(feet_measure([_on(-0.01)] * 10), "sink") == ([], [])
    assert feet_flags(feet_measure([_on(-0.05)] * 10), "sink")[0][0].id == "S04:feet:sink:mira"  # a deep sink, found from the part's top
    assert feet_flags(feet_measure([_on(0.10, support=0.13)] * 10), "sink")[0][0].id.endswith(":sink:mira")


def test_feet_a_sink_needs_a_measured_support_and_a_stay():
    assert feet_flags(feet_measure([(-0.1, 1.0, 50, None, None)] * 10), "sink") == ([], [])  # the fallback floor is not a surface
    assert feet_flags(feet_measure([_on(0.0)] * 4 + [_on(-0.03)] + [_on(0.0)] * 5), "sink") == ([], [])  # one drawing
