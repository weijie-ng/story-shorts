"""clay_check: intents, severity, the size check, the report, state and gate, check-clay (pure, no Blender)."""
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
])
def test_parse_intents_rejects_malformed(raw):
    with pytest.raises(ProjectError, match="S04.*clay_checks"):
        cc.parse_intents(raw, "S04")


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
    return {"role": role, "grey": grey, "kind": kind, "moved_m": 0.0, **extra}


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
LEAF_BOX = [0.3, 0.3, 0.5, 0.9]  # overlaps the plank
FAR_BOX = [0.0, 0.0, 0.1, 0.1]   # does not


def share(s):
    """A visible area of `s` of the frame, in pixels at 640 x 360."""
    return round(s * AREA)


def reveal_measure(vis, cam=None, movers=None, step=2, corners=0.0, **meta_extra):
    """One mass `plank` with `vis` pixels per drawing (None: no row), the camera's matrix `cam` per drawing (the
    first of its 16 numbers; default still), and `movers` (a {name: box} for every drawing, default one leaf that
    overlaps the plank)."""
    movers = {"door_leaf": LEAF_BOX} if movers is None else movers
    m = measure([{} for _ in vis], step=step)
    for i, (d, v) in enumerate(zip(m["drawings"], vis)):
        d["cam_pv"] = [(cam[i] if cam else 0.0)] + [0.5] * 15
        d["movers"] = dict(movers)
        if v is not None:
            d["set"] = {"plank": {"box": PLANK_BOX, "seen": 1.0, "depth_range": [5.0, 6.0], "behind": False,
                                  "vis_px": v}}
    m["set_objects"] = {"plank": meta(corners_moved_m=corners, **meta_extra)}
    for name in movers:
        m["set_objects"][name] = meta(kind="moving", moved_m=2.0, corners_moved_m=2.0)
    m["vis_size"] = [640, 360]
    return m


def reveal(m, intents=None):
    flags, notes, facts = cc.evaluate_flags(m, intents or cc.parse_intents(None, "w"), ctx())
    return [f for f in flags if f.check == "reveal"], [n for n in notes if n.startswith("reveal")]


def test_reveal_flags_a_still_mass_whose_visible_area_more_than_doubles_and_names_the_mover():
    m = reveal_measure([share(0.02)] * 4 + [share(0.045)] * 6)
    (f,), _notes = reveal(m)
    assert f.id == "S04:reveal:plank" and f.check == "reveal" and f.severity == cc.MEDIUM
    assert "from 2.0% of the frame at 0.0 s to 4.5% at 0.3 s (125% more)" in f.message
    assert "uncovered by something that moves (door_leaf)" in f.message and "plank stands still" in f.message
    assert "door_leaf" in f.fix and "plank" in f.fix and '"measure": false' in f.fix
    assert f.worst["i"] == 4 and f.worst["from_px"] == share(0.02) and f.worst["to_px"] == share(0.045)
    assert f.ranges_s == [[pytest.approx(4 / 12), pytest.approx(10 / 12)]]


def test_reveal_shrinking_says_covered_less_and_flags_too():
    (f,), _ = reveal(reveal_measure([share(0.045)] * 4 + [share(0.02)] * 6))
    assert "covered by something that moves (door_leaf)" in f.message and "(56% less)" in f.message


@pytest.mark.parametrize("v,flagged", [(10000 / 0.81, False), (10000 / 0.79, True)])
def test_reveal_change_boundary_20_percent(v, flagged):
    flags, _ = reveal(reveal_measure([10000] * 4 + [round(v)] * 6))  # relative to the larger area: 19% and 21%
    assert bool(flags) is flagged


def test_reveal_is_silent_when_the_camera_moves():
    vis = [share(0.02)] * 4 + [share(0.045)] * 6
    cam = [0.01 * i for i in range(10)]  # a pan: every drawing is a new span
    assert reveal(reveal_measure(vis, cam=cam)) == ([], [])


def test_reveal_judges_only_the_still_part_of_a_shot():
    cam = [0.0, 0.01, 0.02, 0.03] + [0.03] * 8  # moves for 3 drawings, still after
    during = [share(0.02), share(0.03), share(0.04)] + [share(0.045)] * 9  # changes while it moves, steady after
    assert reveal(reveal_measure(during, cam=cam)) == ([], [])
    after = [share(0.02)] * 4 + [share(0.02)] * 4 + [share(0.045)] * 4
    (f,), _ = reveal(reveal_measure(after, cam=cam))
    assert "at 0.2 s to" in f.message and f.worst["i"] == 8  # the span began on drawing 3, where the camera settled


def test_reveal_a_slow_camera_drift_ends_the_still_span():
    vis = [share(0.02)] * 6 + [share(0.045)] * 6
    cam = [0.9e-3 * i for i in range(12)]  # each step is under CAM_STILL_EPS; two steps are not
    assert reveal(reveal_measure(vis, cam=cam)) == ([], [])
    assert reveal(reveal_measure(vis, cam=[0.0] * 12))[0]  # the same shot with a still camera flags


def test_reveal_is_silent_for_an_object_that_moves_itself():
    vis = [share(0.02)] * 4 + [share(0.045)] * 6
    assert reveal(reveal_measure(vis, corners=0.05)) == ([], [])
    assert reveal(reveal_measure(vis, corners=0.02))[0]  # exactly OBJ_STATIC_M: still steady
    assert reveal(reveal_measure(vis, corners=None)) == ([], [])  # an old report has no record: not judged


def test_reveal_is_silent_without_a_moving_set_object():
    assert reveal(reveal_measure([share(0.02)] * 4 + [share(0.045)] * 6, movers={})) == ([], [])


def test_reveal_is_silent_when_the_mover_never_overlaps_the_changing_object():
    vis = [share(0.02)] * 4 + [share(0.045)] * 6
    assert reveal(reveal_measure(vis, movers={"door_leaf": FAR_BOX})) == ([], [])


def test_reveal_names_only_the_overlapping_mover():
    vis = [share(0.02)] * 4 + [share(0.045)] * 6
    (f,), _ = reveal(reveal_measure(vis, movers={"door_leaf": LEAF_BOX, "cart": FAR_BOX}))
    assert "(door_leaf)" in f.message and "cart" not in f.message and "cart" not in f.fix


def test_reveal_ignores_a_tiny_object():
    assert reveal(reveal_measure([share(0.0009)] * 4 + [share(0.0019)] * 6)) == ([], [])
    assert reveal(reveal_measure([share(0.0009)] * 4 + [share(0.0021)] * 6))[0]


def test_reveal_needs_three_drawings_in_a_span():
    assert reveal(reveal_measure([share(0.02), share(0.045)])) == ([], [])
    assert reveal(reveal_measure([share(0.02)] + [share(0.045)] * 3))[0]


def test_reveal_is_never_must_fix_and_a_short_run_gives_no_flag():
    (f,), _ = reveal(reveal_measure([share(0.02)] * 4 + [share(0.045)] * 36))  # a 3 s run
    assert f.severity == cc.MEDIUM
    assert reveal(reveal_measure([share(0.02)] * 10 + [share(0.045)] * 2)) == ([], [])  # 0.17 s


def test_reveal_ones_and_twos_give_the_same_verdict():
    twos = reveal(reveal_measure([share(0.02)] * 4 + [share(0.045)] * 6, step=2))[0][0]
    ones = reveal(reveal_measure([share(0.02)] * 8 + [share(0.045)] * 12, step=1))[0][0]
    assert (ones.severity, ones.message) == (twos.severity, twos.message)
    assert ones.ranges_s[0] == pytest.approx(twos.ranges_s[0]) and ones.worst["t"] == pytest.approx(twos.worst["t"])


def test_reveal_old_report_without_vis_data_is_silent_and_a_vis_error_is_one_note():
    m = reveal_measure([share(0.02)] * 4 + [share(0.045)] * 6)
    del m["vis_size"]
    assert reveal(m) == ([], [])
    m["vis_error"] = "RuntimeError: boom"
    assert reveal(m) == ([], ["reveal: not checked; the visible-area pass failed (RuntimeError: boom)"])


@pytest.mark.parametrize("extra", [{"kind": "ground"}, {"kind": "backdrop"}, {"kind": "excluded"},
                                   {"sampled": False}, {"kind": "moving"}])
def test_reveal_skips_an_excluded_or_unsampled_object(extra):
    assert reveal(reveal_measure([share(0.02)] * 4 + [share(0.045)] * 6, **extra)) == ([], [])


def test_reveal_skips_drawings_with_no_row_behind_or_no_count():
    vis = [share(0.02)] * 4 + [None] * 3 + [share(0.045)] * 3
    m = reveal_measure(vis)
    (f,), _ = reveal(m)
    assert f.worst["i"] == 7
    for d in m["drawings"][7:]:
        d["set"]["plank"]["vis_px"] = None  # the pass did not count it
    assert reveal(m) == ([], [])


def test_build_report_keeps_vis_size_and_vis_error(tmp_path):
    m = reveal_measure([share(0.02)] * 4 + [share(0.045)] * 6)
    r = cc.build_report("S04", m, clay_sha256="a" * 64)
    assert r["vis_size"] == [640, 360] and "vis_error" not in r
    flags, _n, _f = cc.evaluate_flags(r, cc.parse_intents(None, "w"), ctx())  # the check runs on the built report
    assert [f.id for f in flags if f.check == "reveal"] == ["S04:reveal:plank"]
    del m["vis_size"]
    m["vis_error"] = "RuntimeError: boom"
    r = cc.build_report("S04", m, clay_sha256="a" * 64)
    assert r["vis_error"] == "RuntimeError: boom" and "vis_size" not in r


def test_build_report_keeps_cam_pv_and_movers():
    m = reveal_measure([share(0.02)] * 4)
    m["drawings"][0]["cam_pv"][0] = 0.123456789
    r = cc.build_report("S04", m, clay_sha256="a" * 64)
    assert r["drawings"][0]["cam_pv"][0] == 0.1235 and len(r["drawings"][0]["cam_pv"]) == 16
    assert r["drawings"][0]["movers"] == {"door_leaf": LEAF_BOX}


# ---------------------------------------------------------------- the feet check (#42)

def feet_measure(feet, step=2, cameras=None):
    """One character `mira`. `feet` is {part: one entry per drawing}; an entry is a sole height in metres (a foot in
    frame, 50 px visible), a (sole, seen, vis_px) tuple, or None (the part is not on this drawing)."""
    feet = feet if isinstance(feet, dict) else {"mira_foot_L": feet}
    rows = []
    for i in range(max(len(v) for v in feet.values())):
        c = char(0.3)
        c["feet"] = {part: ([e, 1.0, 50] if isinstance(e, (int, float)) else list(e))
                     for part, series in feet.items() for e in [series[i]] if e is not None}
        rows.append({"mira": c})
    return measure(rows, step=step, names=("mira",), cameras=cameras)


def feet_flags(m, kind=None):
    flags, notes, _facts = cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx())
    return [f for f in flags if f.check == "feet" and (kind is None or f.id.split(":")[2] == kind)], notes


HIDDEN = (0.0, 0.0, 0)  # a foot behind a door leaf: no pixels
PLANTED = [0.0] * 10


def test_feet_first_seen_in_the_air_flags_with_the_lift_and_time():
    (f,), _ = feet_flags(feet_measure([HIDDEN] * 4 + [0.06] + PLANTED))
    assert f.id == "S04:feet:entry:mira" and f.check == "feet" and f.severity == cc.MEDIUM  # 6 cm: under the 8 cm that is must-fix
    assert "mira's foot_L first shows 6 cm above the floor at 0.3 s, as it comes into the frame." in f.message
    assert "reads as a jump or a drop" in f.message and "entries in all" not in f.message
    assert "standing on the floor, or sliding in" in f.fix and "2 cm" in f.fix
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


def test_feet_hidden_behind_a_leaf_then_uncovered_in_the_air_is_flagged():
    sole = [0.0] * 6 + [0.05] * 3 + [0.0] * 4
    vis = [0] * 6 + [40] * 7  # hidden until drawing 6; lifted the whole time
    (f,), _ = feet_flags(feet_measure([(z, 1.0, v) for z, v in zip(sole, vis)]))
    assert f.worst["i"] == 6 and f.worst["lift_cm"] == 5.0


def test_feet_hidden_then_uncovered_standing_is_clean():
    assert feet_flags(feet_measure([(0.0, 1.0, 0)] * 6 + [(0.0, 1.0, 40)] * 6)) == ([], [])


def test_feet_without_vis_px_fall_back_to_seen():
    m = feet_measure([(0.0, 0.0, None)] * 4 + [(0.06, 0.5, None)] + [(0.0, 1.0, None)] * 8)
    (f,), _ = feet_flags(m)
    assert f.worst["i"] == 4  # seen above 0 counts as in frame when there are no pixel counts
    assert feet_flags(feet_measure([(0.0, 0.0, None)] * 6 + [(0.0, 1.0, None)] * 6)) == ([], [])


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


def test_feet_in_frame_at_the_first_drawing_is_judged_there_too():
    (f,), _ = feet_flags(feet_measure([0.05] + PLANTED))
    assert f.worst["i"] == 0


def test_feet_a_foot_leaving_and_reentering_is_judged_again():
    series = PLANTED + [HIDDEN] * 3 + [0.06] + PLANTED
    (f,), _ = feet_flags(feet_measure(series))
    assert f.worst["i"] == 13 and "2 entries in all." in f.message and f.share == 0.5


def test_feet_a_camera_cut_makes_a_new_first_sight():
    m = feet_measure(PLANTED + [0.06] + PLANTED[:4], cameras={i: "Cam2" for i in range(10, 15)})
    (f,), _ = feet_flags(m)  # visible on drawing 9 and 10 alike; the cut makes drawing 10 a first sight
    assert f.worst["i"] == 10 and "2 entries in all." in f.message


def test_feet_step_rate_five_landings_in_one_second_flags_and_four_do_not():
    cycle = [0.015, 0.0]  # a landing every second drawing: every 1/6 s
    five = feet_measure([0.0] * 3 + cycle * 5 + [0.0] * 4)
    (f,), _ = feet_flags(five, "rate")
    assert f.id == "S04:feet:rate:mira" and f.worst["steps"] == 5
    assert "land 5 times in one second" in f.message and "more than 4 reads as a scurry" in f.message
    assert "3 a second or fewer" in f.fix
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
    assert [n for n, _fn in cc.CHECKS] == ["size", "facing", "same_grey", "travel", "reveal", "feet"]
    m = feet_measure([HIDDEN] * 2 + [0.05] + PLANTED)
    flags, _n, _f = cc.evaluate_flags(m, cc.parse_intents(None, "w"), ctx())
    assert [f.id for f in flags] == ["S04:feet:entry:mira"]


def test_feet_step_rate_a_four_legged_walk_is_not_a_scurry():
    paws = {f"mira_paw_{k}": [[0, 0, 0, 0, 0, 0.02, 0.02, 0][(i + o) % 8] for i in range(36)]
            for k, o in zip(["FL", "FR", "BL", "BR"], [0, 4, 2, 6])}
    assert feet_flags(feet_measure(paws), "rate") == ([], [])


def test_feet_step_rate_a_four_legged_scurry_flags_without_the_child_wording():
    paws = {f"mira_paw_{k}": [[0, 0, 0.02, 0][(i + o) % 4] for i in range(36)]
            for k, o in zip(["FL", "FR", "BL", "BR"], [0, 2, 1, 3])}
    (f,), _ = feet_flags(feet_measure(paws), "rate")
    assert f.severity == cc.HIGH and f.worst["steps"] > 8
    assert "a child" not in f.message and "4 feet" in f.message and "for each foot" in f.fix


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


def test_reveal_from_a_fully_hidden_start_gives_no_percentage():
    (f,), _ = reveal(reveal_measure([0] * 4 + [share(0.02)] * 6))
    assert "from 0.0% of the frame at 0.0 s to 2.0% at 0.3 s; it is uncovered by" in f.message
    assert "100%" not in f.message and f.worst["from_px"] == 0
