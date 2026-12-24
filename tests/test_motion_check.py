"""motion_check and off_lens: the judging in plain Python on made-up facts, then a real driver and clay in Blender."""
import copy
import hashlib
import json

import pytest

from helpers import _clay_shot, _shots
from helpers_driver import COMMON, MEANT, make_film, run_in_blender
from story_shorts import clay, clay_check as cc, clip_review, driver, driver_files, motion_check as mc
from story_shorts.approvals import approve
from story_shorts.cli import main
from story_shorts.project import ProjectError
from story_shorts.prompts import build_prompts

LIMITS = {**mc.LIMITS, "lens_deg": 35}


# ---------------------------------------------------------------- made-up facts

def prop(z=0.0, gap=None, x=0.0, tilt=0.0, held_by=None, y=0.0):
    return {"com": [x, y, z + 0.1], "low_z": z, "gap": z if gap is None else gap, "loc": [x, y, z],
            "rot": [1, 0, 0, 0], "tilt_deg": tilt, "parent": held_by, "held_by": held_by}


def head(deg=90.0, x=0.0, on_screen=True, hidden_by=None):
    return {"centre": [x, 0.0, 1.0], "lens_deg": deg, "yaw_deg": deg, "source": "eyes", "on_screen": on_screen,
            "hidden_by": hidden_by}


def person(x=0.0, z=0.0, foot_gap=0.0, foot_x=None, carrier="set_floor", com_x=None, body_gap=0.5, deg=90.0,
           hull=True):
    fx = x if foot_x is None else foot_x
    return {"com": [x if com_x is None else com_x, 0.0, z + 0.5], "low_z": z, "gap": z + foot_gap,
            "body_gap": body_gap,
            "parts": {"ana_foot_L": {"sole_z": z, "gap": z + foot_gap, "carrier": carrier, "place": [fx, 0.0]}},
            "hull": [[fx - 0.1, -0.1], [fx + 0.1, -0.1], [fx + 0.1, 0.1], [fx - 0.1, 0.1]] if hull else [],
            "head": head(deg, x)}


def mover(angle=0.0, clearance=None, screen=None):
    return {"loc": [0, 0, 0], "rot": [1, 0, 0, 0], "angle_deg": angle, "shift_m": 0.0,
            "clearance": clearance or {}, "screen_gap": screen or {}}


def facts(n, chars=None, props=None, movers=None, pairs=None, statics=("set_floor",)):
    """A measure.json: each of `chars`, `props` and `movers` is {name: fn(frame) -> row or None}; `pairs` is
    fn(frame) -> [[a, b, d]]."""
    def rows(group, f):
        return {name: row for name, fn in (group or {}).items() if (row := fn(f)) is not None}

    entities = {s: {"kind": "static", "ground": "floor" in s} for s in statics}
    for kind, group in (("character", chars), ("prop", props), ("mover", movers)):
        entities |= {name: {"kind": kind, "contact_parts": [f"{name}_foot_L"]} for name in group or {}}
    return {"schema": 1, "entities": entities, "scene_fingerprint": "abc",
            "frames": [{"f": f, "chars": rows(chars, f), "props": rows(props, f), "movers": rows(movers, f),
                        "pairs": pairs(f) if pairs else []} for f in range(1, n + 1)]}


def judged(measure, **limits):
    out = mc.evaluate(measure, "S01", {**LIMITS, **limits})
    return {(f["check"], f["id"].split(":", 2)[2]): f for f in out["flags"]}, out


def only(measure, **limits):
    flags, _out = judged(measure, **limits)
    assert len(flags) == 1, list(flags)
    return next(iter(flags.values()))


# ---------------------------------------------------------------- hover and gravity

def arc(g, v=2.0, frames=range(5, 14), x_bend=0.0):
    def row(f):
        if f not in frames:
            return prop()
        t = (f - frames[0] + 1) / 24
        z = max(v * t - g / 2 * t * t, 0.02)
        return prop(z=z, x=t + (x_bend if f > frames[len(frames) // 2] else 0.0))
    return row


def test_a_free_flight_at_earth_gravity_passes():
    assert judged(facts(24, props={"ball": arc(9.81)}))[0] == {}


@pytest.mark.parametrize("row, words", [(arc(4.0, v=1.0), "falls at 4.0 m/s2"), (arc(9.81, x_bend=0.4), "bends")])
def test_a_wrong_flight_is_named_with_its_frames(row, words):
    flag = only(facts(24, props={"ball": row}))
    assert flag["check"] == "gravity" and words in flag["message"] and "(frames 5-13)" in flag["message"]


def test_the_gravity_tolerance_is_the_shots():
    assert only(facts(24, props={"ball": arc(9.3)}))["check"] == "gravity"
    assert judged(facts(24, props={"ball": arc(9.3)}), gravity_tol=1.0)[0] == {}


def test_a_prop_that_floats_for_part_of_the_shot_fails_with_its_frames_and_its_min_and_max():
    """A prop off the floor for part of the shot and on it for the rest: its lowest over all frames is 0."""
    measure = facts(48, props={"cup": lambda f: prop() if f <= 12 else prop(z=0.031 + 0.001 * (f % 25))})
    flags = judged(measure)[0]
    assert set(flags) == {("hover", "cup"), ("rest", "cup")}  # it also rose with nothing touching it
    flag = flags[("hover", "cup")]
    assert flag["severity"] == "high"
    assert "31 to 55 mm" in flag["message"] and "(frames 13-48)" in flag["message"]
    assert "cup: +0 to +55 mm over what is under it" in judged(measure)[1]["facts"]


def test_what_holds_a_thing_up_stops_the_hover():
    on_a_box = facts(12, props={"box": lambda f: prop(), "cup": lambda f: prop(z=0.2, gap=0.2)},
                     pairs=lambda f: [["box", "cup", 0.0]])
    in_a_hand = facts(12, chars={"ana": lambda f: person()}, props={"cup": lambda f: prop(z=0.8, held_by="ana")})
    assert judged(on_a_box)[0] == {} and judged(in_a_hand)[0] == {}


def test_two_floating_things_do_not_hold_each_other_up():
    measure = facts(24, props={"a": lambda f: prop(z=0.3), "b": lambda f: prop(z=0.4, x=0.1)},
                    pairs=lambda f: [["a", "b", 0.0]])
    assert set(judged(measure)[0]) == {("hover", "a"), ("hover", "b")}


def test_a_hovering_character_fails_too():
    assert only(facts(24, chars={"ana": lambda f: person(z=0.06, hull=False)}))["check"] == "hover"


# ---------------------------------------------------------------- feet, balance, overlap

def test_a_planted_foot_that_slides_is_flagged_above_the_limit():
    def walk(step):
        return facts(24, chars={"ana": lambda f: person(x=step * f, com_x=step * f, hull=False)})

    flag = only(walk(0.005))
    assert flag["check"] == "slide" and "(frames 1-24)" in flag["message"] and flag["severity"] == "high"
    assert judged(walk(0.001))[0] == {}
    assert ("slide", "ana") in judged(walk(0.001), slide_mm=10)[0]


@pytest.mark.parametrize("step, frames", [
    (lambda f: 0.012 * min(max(f - 10, 0), 5), "(frames 10-15)"),  # a skid of five frames in a long stance
    (lambda f: 0.0015 * max(f - 40, 0) + (0.03 if f > 4 else 0.0), "(frames 4-5, 40-48)")],
    ids=["one skid", "two spells"])
def test_a_slide_gives_the_frames_in_which_the_foot_moves(step, frames):
    flag = only(facts(48, chars={"ana": lambda f: person(x=step(f), hull=False)}))
    assert flag["check"] == "slide" and frames in flag["message"] and flag["severity"] == "high"  # the whole stance's


def test_a_creep_with_no_frame_that_stands_out_gives_its_stretch():
    flag = only(facts(120, chars={"ana": lambda f: person(x=0.0004 * f, hull=False)}))
    assert flag["check"] == "slide" and "(frames 1-120)" in flag["message"]


def test_a_sunk_contact_part_is_flagged_and_a_rug_is_allowed_more():
    def sunk(carrier):
        return facts(24, chars={"ana": lambda f: person(foot_gap=-0.012, carrier=carrier, hull=False)})

    assert only(sunk("set_floor"))["check"] == "contact"
    assert judged(sunk("set_room_rug"))[0] == {}


def test_weight_outside_the_soles_in_a_hold_is_a_should_fix_unless_the_body_leans():
    def stands(**kw):
        return facts(24, chars={"ana": lambda f: person(com_x=0.3, **kw)})

    flag = only(stands())
    assert flag["check"] == "balance" and flag["severity"] == "medium" and "20 cm outside" in flag["message"]
    assert judged(stands(body_gap=0.0))[0] == {}  # lying on the floor
    leaning = stands()
    for row in leaning["frames"]:
        row["pairs"] = [["ana", "set_wall", 0.0]]
    leaning["entities"]["set_wall"] = {"kind": "static", "ground": False}
    assert judged(leaning)[0] == {}


def test_deep_overlap_is_flagged_but_not_with_whoever_holds_the_prop():
    def pair(depth, held_by=None):
        return facts(24, chars={"ana": lambda f: person()},
                     props={"cup": lambda f: prop(held_by=held_by)}, pairs=lambda f: [["ana", "cup", -depth]])

    flag = only(pair(0.04))
    assert flag["check"] == "overlap" and "40 mm" in flag["message"] and "(frames 1-24)" in flag["message"]
    assert judged(pair(0.02))[0] == {} and judged(pair(0.04, held_by="ana"))[0] == {}
    furniture = facts(24, props={"cup": lambda f: prop()}, statics=("set_floor", "set_table"),
                      pairs=lambda f: [["set_table", "cup", -0.05]])
    assert set(judged(furniture)[0]) == {("overlap", "cup+set_table")}


def test_a_thing_held_between_two_hands_neither_floats_nor_moves_by_itself():
    def cup(holder):
        return lambda f: {**prop(z=0.5 if f < 20 else 0.5 + 0.01 * (f - 19)), "in_hands": holder}

    assert judged(facts(48, chars={"ana": lambda f: person()}, props={"cup": cup("ana")}))[0] == {}
    assert ("hover", "cup") in judged(facts(48, chars={"ana": lambda f: person()}, props={"cup": cup(None)}))[0]


def test_what_a_character_carries_is_held_up_by_it():
    def child(**held):
        return lambda f: {**person(z=0.6, hull=False), "parts": {}, **held}

    for held in ({"held_by": "ana"}, {"in_hands": "ana"}):
        assert judged(facts(24, chars={"ana": lambda f: person(), "ben": child(**held)}))[0] == {}
    assert ("hover", "ben") in judged(facts(24, chars={"ana": lambda f: person(), "ben": child()}))[0]


def test_an_overlap_names_the_declaration_that_passes_it_and_only_between_the_two():
    measure = facts(24, chars={"ana": lambda f: person(), "ben": lambda f: person(x=0.1)},
                    statics=("set_floor", "set_wall"),
                    pairs=lambda f: [["ana", "ben", -0.08], ["set_wall", "ben", -0.08]])
    flags = judged(measure)[0]
    assert set(flags) == {("overlap", "ana+ben"), ("overlap", "ben+set_wall")}
    assert "motion_checks" not in flags[("overlap", "ben+set_wall")]["fix"]  # through a wall: move it
    fix = flags[("overlap", "ana+ben")]["fix"]
    assert flags[("overlap", "ana+ben")]["severity"] == "high"
    typed = json.loads("{" + fix[fix.index('"motion_checks"'):] + "}")["motion_checks"]  # exactly as it says
    for name in ("ana+ben", "ben+ana"):
        typed["skip"][0]["name"] = name
        limits, skips = mc.parse_limits(typed, "S01")
        left = mc.evaluate(measure, "S01", {**limits, "lens_deg": 35}, skips)["flags"]
        assert [f["id"] for f in left] == ["S01:overlap:ben+set_wall"]


def test_a_carried_character_may_overlap_its_carrier():
    measure = facts(24, chars={"ana": lambda f: person(), "ben": lambda f: {**person(x=0.1), "held_by": "ana"}},
                    pairs=lambda f: [["ana", "ben", -0.08]])
    assert judged(measure)[0] == {}


# ---------------------------------------------------------------- a resting prop

def test_a_resting_prop_that_moves_with_nothing_near_is_must_fix():
    measure = facts(24, props={"cup": lambda f: prop(x=0.02 * max(f - 10, 0))})
    flag = only(measure)
    assert flag["check"] == "rest" and flag["severity"] == "high"
    assert "moves" in flag["message"] and "(frames 11-24)" in flag["message"]


def test_a_resting_prop_that_rises_is_named_so():
    flags = judged(facts(24, props={"cup": lambda f: prop(z=0.02 * max(f - 10, 0))}))[0]
    assert "rises" in flags[("rest", "cup")]["message"]


def test_a_resting_prop_that_something_touches_may_move():
    measure = facts(24, chars={"ana": lambda f: person()},
                    props={"cup": lambda f: prop(x=0.02 * max(f - 10, 0))},
                    pairs=lambda f: [["ana", "cup", 0.01]] if f >= 10 else [])
    assert judged(measure)[0] == {}


def test_a_prop_that_lay_still_and_stands_itself_up_is_must_fix():
    tilts = [0, 40, 70, 90, 90, 90, 90, 90, 90, 90, 90, 60, 30, 0, 0, 0]
    flag = only(facts(len(tilts), props={"cup": lambda f: prop(tilt=tilts[f - 1])}))
    assert flag["check"] == "rest" and flag["severity"] == "high"
    assert "stands itself up" in flag["message"] and "(frames 12-14)" in flag["message"]


def test_a_prop_that_rolls_or_flies_may_turn():
    rolling = facts(24, props={"ball": lambda f: prop(x=0.03 * f, tilt=abs(180 - (30 * f) % 360))})

    def flip(f):
        t = f / 24
        return prop(z=2.0 * t - 4.905 * t * t, tilt=(180 * f / 4) if f <= 4 else max(180 - 180 * (f - 4) / 4, 0))

    assert judged(rolling)[0] == {} and judged(facts(8, props={"cup": flip}))[0] == {}


def test_a_prop_on_a_slowly_carried_one_is_not_moving_by_itself():
    carried = facts(40, chars={"ana": lambda f: person()},
                    props={"tray": lambda f: prop(x=0.002 * max(f - 10, 0), held_by="ana"),
                           "cup": lambda f: prop(z=0.02, gap=0.02, x=0.002 * max(f - 10, 0))},
                    pairs=lambda f: [["tray", "cup", 0.0]])
    assert judged(carried)[0] == {}


# ---------------------------------------------------------------- swinging set pieces

def door(clearance, screen=None, others=("set_cabinet",)):
    """A door that swings from frame 5; `clearance` and `screen` are fn(frame) for the first of `others`."""
    def row(f):
        return mover(angle=max(f - 4, 0) * 4,
                     clearance={**{o: 0.0 for o in others[1:]}, others[0]: clearance(f)},
                     screen={others[0]: screen(f)} if screen else {})

    return facts(24, movers={"door": row}, statics=("set_floor", *others))


def test_a_door_that_goes_through_furniture_is_must_fix_even_at_the_end_of_its_swing():
    flag = only(door(lambda f: -0.02 if f >= 23 else 0.3))
    assert flag["check"] == "sweep" and flag["severity"] == "high" and "(frames 23-24)" in flag["message"]
    near = only(door(lambda f: 0.01 if f >= 20 else 0.3))
    assert near["severity"] == "medium" and "passes 10 mm from" in near["message"]


def test_a_door_is_not_judged_against_its_wall_or_what_it_touches_at_the_start():
    flags, out = judged(door(lambda f: 0.0, others=("set_hinge_side",)))  # touched on the first frame
    assert flags == {} and "set_hinge_side" in out["notes"][0]
    flags, out = judged(door(lambda f: 0.5, others=("set_cabinet", "set_room_wall_left")))
    assert flags == {} and "set_room_wall_left" in out["notes"][0]


def test_a_swing_that_closes_the_gap_on_screen_is_a_should_fix_whatever_the_depth():
    closing = door(lambda f: 0.6, screen=lambda f: max(0.2 - 0.01 * f, 0.005))
    flag = only(closing)
    assert flag["check"] == "screen_gap" and flag["severity"] == "medium" and "0.5%" in flag["message"]
    facts_line = judged(closing)[1]["facts"][0]
    assert "60 cm" in facts_line and "0.5% of the width" in facts_line
    assert judged(door(lambda f: 0.6, screen=lambda f: 0.0))[0] == {}  # over it from the start: not the swing's doing


# ---------------------------------------------------------------- the lens

def looking(frames, n=72, **kw):
    """A walking character whose head is on the lens (10 deg) on `frames`, else in profile."""
    return facts(n, chars={"ana": lambda f: person(x=0.01 * f, deg=10 if f in frames else 90, hull=False, **kw)})


def test_a_head_on_the_lens_for_a_second_fails_wherever_it_is():
    flags = judged(looking(range(11, 35)), slide_mm=10000)[0]
    flag = flags[("off_lens", "ana")]
    assert flag["severity"] == "high" and "ana faces the lens on frames 11-34" in flag["message"]


def test_a_glance_counts_in_the_last_seconds_and_in_a_hold_only():
    assert judged(looking(range(5, 17)), slide_mm=10000)[0] == {}  # walking, early, half a second
    assert judged(looking(range(55, 68)), slide_mm=10000)[0][("off_lens", "ana")]["severity"] == "medium"
    held = facts(72, chars={"ana": lambda f: person(deg=10 if f in range(5, 19) else 90)})
    assert only(held)["check"] == "off_lens" and only(held)["severity"] == "medium"  # under a second: it warns only


def test_to_camera_a_hidden_head_and_the_shots_limit():
    measure = looking(range(1, 73))
    assert mc.evaluate(measure, "S01", {**LIMITS, "slide_mm": 10000}, to_camera={"Ana"})["flags"] == []
    assert mc.evaluate(measure, "S01", {**LIMITS, "slide_mm": 10000}, to_camera=True)["flags"] == []
    assert judged(looking(range(1, 73)), slide_mm=10000, lens_deg=5)[0] == {}
    hidden = facts(48, chars={"ana": lambda f: {**person(), "head": head(10, hidden_by="set_wall")}})
    assert judged(hidden)[0] == {}


def clay_report(degrees, *, heads=True, moving=False):
    """A clay report of one character, one drawing per entry of `degrees`, on twos."""
    drawings = []
    for i, deg in enumerate(degrees):
        sample = {"visible": True, "box": None}
        if heads:
            sample["head"] = head(deg, x=0.05 * i if moving else 0.0)
        drawings.append({"i": i, "frame": 1 + 2 * i, "chars": {"ana": sample}, "set": {}})
    info = {"unmeasured": False, **({"head": "ana_head"} if heads else {})}
    return {"version": 1, "measured": True, "frame_start": 1, "step": 2, "drawings": drawings,
            "characters": {"ana": info}, "set_objects": {}, "clay_sha256": ""}


def clay_flags(report, **ctx):
    return cc.evaluate_flags(report, cc.parse_intents(None, "w"), {"sid": "S01", **ctx})


def test_the_clay_fails_a_head_on_the_lens_for_a_second_with_character_and_frames():
    flags, _n, _f = clay_flags(clay_report([10] * 12 + [90] * 36, moving=True))
    assert [f.id for f in flags] == ["S01:off_lens:ana"] and flags[0].must_fix
    assert "ana faces the lens on frames 1-24" in flags[0].message
    assert clay_flags(clay_report([90] * 48))[0] == []
    assert clay_flags(clay_report([10] * 48), to_camera={"ana"})[0] == []


def test_an_old_clay_says_the_heads_were_not_measured_and_never_blocks():
    flags, notes, _f = clay_flags(clay_report([10] * 48, heads=False))
    assert flags == [] and notes == ["off_lens: not measured; this clay was measured before head directions were "
                                     "recorded (render it again with story-shorts clay S01)"]


def test_a_character_with_no_head_object_is_named():
    report = clay_report([90] * 4)
    report["characters"]["ana"]["head"] = None
    for d in report["drawings"]:
        d["chars"]["ana"]["head"] = None
    assert clay_flags(report)[1] == ["off_lens: ana not measured; it has no `ana_head` object"]


def test_without_clay_checks_the_clay_fails_check_clay_but_not_its_approval(film, monkeypatch, capsys):
    p = clay.clay_paths(film, "S01")
    p.dir.mkdir(parents=True, exist_ok=True)
    p.mp4.write_bytes(b"clay")
    cc.write_report(film, "S01", {**clay_report([10] * 48), "clay_sha256": hashlib.sha256(b"clay").hexdigest()})
    monkeypatch.chdir(film)
    assert main(["check-clay", "S01"]) == 1
    assert "MUST-FIX: S01: ana faces the lens on frames 1-96" in capsys.readouterr().out
    result = cc.gate(film, "S01")
    assert not result.refuse and "ana faces the lens" in result.warnings[0]
    shots = {"shots": [{"id": "S01", "clay_checks": {}}]}
    (film / "05_prompts" / "shots.json").write_text(json.dumps(shots), encoding="utf-8")
    assert cc.gate(film, "S01").refuse  # with clay_checks a must-fix flag blocks, as every check's does
    shots["shots"][0]["to_camera"] = ["ana"]
    (film / "05_prompts" / "shots.json").write_text(json.dumps(shots), encoding="utf-8")
    assert main(["check-clay", "S01"]) == 0


# ---------------------------------------------------------------- the shot's motion_checks

@pytest.mark.parametrize("raw, message", [
    ({"slide": 1}, "unknown key"), ({"slide_mm": -1}, "0 or more"), ({"skip": {}}, "must be a list"),
    ({"skip": [{"check": "hovering", "reason": "x"}]}, "the checks are"),
    ({"skip": [{"check": "hover"}]}, '"reason"'), ({"skip": [{"check": "hover", "reason": "x", "of": 1}]}, "object"),
])
def test_motion_checks_are_checked(raw, message):
    with pytest.raises(ProjectError, match=message):
        mc.parse_limits(raw, "shots.json: S01")


def test_a_skip_with_a_reason_leaves_the_flag_out_and_says_so():
    measure = facts(24, props={"balloon": lambda f: prop(z=0.5), "cup": lambda f: prop(z=0.3, x=1.0)})
    _limits, skips = mc.parse_limits({"skip": [{"check": "hover", "name": "ball*", "reason": "on a string"}]}, "w")
    out = mc.evaluate(measure, "S01", LIMITS, skips)
    assert [f["id"] for f in out["flags"]] == ["S01:hover:cup"]
    assert "hover: balloon left out by motion_checks (on a string)" in out["notes"]


def test_prompts_refuses_a_bad_motion_checks_and_names_the_shot(film):
    shot = _clay_shot("S02", motion_checks={"slide": 1})
    _shots(film, [_clay_shot("S01", motion_checks={"slide_mm": 60}), shot], variables={"PLACE": "glade"})
    with pytest.raises(ProjectError, match='S02: motion_checks has an unknown key "slide"'):
        build_prompts(film)
    assert not (film / "05_prompts" / "S01.md").exists()


@pytest.mark.parametrize("meant", ["old_man", "Old Man", "old-man"])
def test_to_camera_is_read_the_same_way_by_off_lens_and_the_take_review(meant):
    measure = facts(72, chars={"old_man": lambda f: person(x=0.01 * f, deg=10, hull=False)})
    lens = {**LIMITS, "slide_mm": 10000}
    assert mc.evaluate(measure, "S01", lens, to_camera={meant})["flags"] == []
    report = clay_report([10] * 48)
    for d in report["drawings"]:
        d["chars"] = {"old_man": d["chars"]["ana"]}
    report["characters"] = {"old_man": report["characters"]["ana"]}
    assert clay_flags(report, to_camera={meant})[0] == []
    look = {"category": "lens_look", "severity": "high", "who": "old_man", "t": 0.0, "what": "x"}
    assert clip_review.drop_wanted_looks({"shots": [{"id": "S01", "to_camera": [meant]}]}, "S01", [look], []) == []


# ---------------------------------------------------------------- the approval, the paid take and the command

def rendered(film, measure, fingerprint="abc"):
    """A driver render on disk, with its motion facts."""
    p = driver_files.driver_paths(film, "S01")
    p.dir.mkdir(parents=True, exist_ok=True)
    p.mp4.write_bytes(b"video")
    driver_files.record_render(film, "S01", {"duration_s": 1.0, "scene_fingerprint": fingerprint})
    p.measure.write_text(json.dumps(measure), encoding="utf-8")
    return p


BAD = facts(24, props={"cup": lambda f: prop(z=0.3)})


def test_a_must_fix_flag_refuses_the_approval_and_the_paid_take_until_accepted(film):
    rendered(film, BAD)
    with pytest.raises(ProjectError, match=r"1 must-fix motion flag:\n  S01: cup floats"):
        approve(film, "S01:driver")
    assert "1 must-fix motion flag is open" in mc.refusal(film, "S01")
    approve(film, "S01:driver", "the user wants it floating")
    record = driver_files.load(film, "S01")["check_override"]
    assert record == {"reason": "the user wants it floating", "flags": ["S01:hover:cup"]}
    assert mc.refusal(film, "S01") is None
    worse = copy.deepcopy(BAD)  # a new flag is not covered by the old override
    for row in worse["frames"]:
        row["props"]["plate"] = prop(z=0.4, x=1.0)
    driver_files.driver_paths(film, "S01").measure.write_text(json.dumps(worse), encoding="utf-8")
    assert "plate floats" in mc.refusal(film, "S01") and "cup floats" not in mc.refusal(film, "S01")


def test_facts_of_other_blocking_than_the_video_refuse(film):
    rendered(film, facts(24), fingerprint="newer")
    with pytest.raises(ProjectError, match="other blocking than the driver video"):
        approve(film, "S01:driver")


def test_a_driver_without_facts_is_approved_with_a_warning(film, capsys):
    rendered(film, BAD).measure.unlink()
    approve(film, "S01:driver")
    assert "the motion checks did not run" in capsys.readouterr().out
    assert mc.refusal(film, "S01") is None


def test_a_listed_character_that_was_not_measured_is_said_at_every_step(film, monkeypatch, capsys):
    measure = facts(24, chars={"ana": lambda f: person(hull=False)})
    rendered(film, {**measure, "cast": {"ana": "person", "zed": "animal"}})
    said = "zed: not found in the .blend, so it has no motion checks"
    assert mc.report(film, "S01")["notes"][0] == said
    monkeypatch.chdir(film)
    monkeypatch.setattr(driver, "measure_is_current", lambda *a: True)
    capsys.readouterr()
    assert main(["check-motion", "S01"]) == 0
    assert f"note: {said}" in capsys.readouterr().out
    assert mc.gate(film, "S01").warnings == [f"S01: {said}"]
    assert main(["approve", "S01:driver"]) == 0
    assert said in capsys.readouterr().out


def test_check_motion_reports_and_exits_one(film, monkeypatch, capsys):
    rendered(film, BAD)
    monkeypatch.chdir(film)
    monkeypatch.setattr(driver, "measure_is_current", lambda root, sid: True)
    assert main(["check-motion", "S01"]) == 1
    out = capsys.readouterr().out
    assert "1 must-fix" in out and "cup floats" in out and "(frames 1-24)" in out and "qc/motion/S01.json" in out
    assert "(frames 1-24)" in (film / "qc" / "motion" / "S01.md").read_text(encoding="utf-8")
    saved = json.loads(mc.qc_path(film, "S01").read_text(encoding="utf-8"))
    assert saved["checks"]["flags"][0]["id"] == "S01:hover:cup"


# ---------------------------------------------------------------- with Blender

# What must pass: a plate on the table, and a picture flush on a wall, whose vertices land a hair inside its face.
FINE = """
box("plate", 0.2, 0.2, 0.03, x=1.0, y=1.0, z=0.5)
box("picture", 0.3, 0.02, 0.3, x=-0.5, y=1.94, z=1.2)
"""


@pytest.mark.blender
def test_what_rests_on_furniture_or_hangs_flush_on_a_wall_is_held_up(tmp_path):
    root = make_film(tmp_path, FINE, **MEANT)
    driver.init_library(root)
    driver.run_measure(root, "S01")
    checks = mc.report(root, "S01")
    assert checks["flags"] == []
    pairs = mc.load_measure(root, "S01")["frames"][0]["pairs"]
    assert ["set_room_wall_far", "picture", 0.0] in pairs and ["set_room_table", "plate", 0.0] in pairs

# The eyes where they were, their origins at the character's feet, as parts separated from one model have them.
EYES_WITH_THE_MODELS_ORIGIN = """
bpy.context.view_layer.update()
for o in bpy.data.objects:
    if "_eye_" in o.name:
        for v in o.data.vertices:
            v.co += o.location
        o.location = (0.0, 0.0, 0.0)
"""


@pytest.mark.blender
def test_the_eyes_are_where_they_are_drawn_not_where_their_origins_are(tmp_path):
    root = make_film(tmp_path, EYES_WITH_THE_MODELS_ORIGIN, motion_checks=MEANT["motion_checks"])
    driver.init_library(root)
    driver.run_measure(root, "S01")
    assert [f["id"] for f in mc.report(root, "S01")["flags"]] == ["S01:off_lens:mira"]
    assert mc.load_measure(root, "S01")["frames"][0]["chars"]["mira"]["head"]["lens_deg"] < 35


# A ball with its origin at its middle, resting on the floor, put away by a scale of nothing on frames 1-3.
NOT_THERE_YET = """
ball = box("ball", 0.2, 0.2, 0.2, x=0.3, y=-0.5, z=0.1)
for v in ball.data.vertices:
    v.co.z -= 0.1
for frame, size in ((1, 0.0), (4, 1.0)):
    ball.scale = (size, size, size)
    ball.keyframe_insert("scale", frame=frame)
for layer in ball.animation_data.action.layers:
    for strip in layer.strips:
        for bag in strip.channelbags:
            for fc in bag.fcurves:
                for kp in fc.keyframe_points:
                    kp.interpolation = "CONSTANT"
"""


@pytest.mark.blender
def test_a_prop_scaled_to_nothing_is_not_measured_as_hovering(tmp_path):
    root = make_film(tmp_path, NOT_THERE_YET, **MEANT)
    driver.init_library(root)
    driver.run_measure(root, "S01")
    assert mc.report(root, "S01")["flags"] == []
    rows = mc.load_measure(root, "S01")["frames"]
    assert ["ball" in row["props"] for row in rows] == [False] * 3 + [True] * 3


# One-surface meshes: a room shell open to the camera and a bowl with a thing in it. And a closed block whose faces do
# not share their vertices, as an imported mesh's do not at its seams, sunk 50 mm into the table.
ONE_SURFACE = """
def hollow(name, x0, x1, y0, y1, z0, z1, missing=None, split=False, coll=None):
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    sides = {"bottom": (0, 3, 2, 1), "top": (4, 5, 6, 7), "front": (0, 1, 5, 4), "right": (1, 2, 6, 5),
             "back": (2, 3, 7, 6), "left": (3, 0, 4, 7)}
    faces = [f for side, f in sides.items() if side != missing]
    if split:
        v, faces = [v[i] for f in faces for i in f], [tuple(range(4 * n, 4 * n + 4)) for n in range(len(faces))]
    me = bpy.data.meshes.new(name)
    me.from_pydata(v, [], faces)
    o = bpy.data.objects.new(name, me)
    (coll or bpy.context.scene.collection).objects.link(o)
hollow("set_hall_shell", -2.5, 2.5, -3.0, 2.5, -0.2, 3.0, missing="front", coll=room)
hollow("bowl", 0.1, 0.4, -0.7, -0.4, 0.0, 0.1, missing="top")
box("apple", 0.08, 0.08, 0.08, x=0.25, y=-0.55)
hollow("block", 0.9, 1.1, 0.9, 1.1, 0.45, 0.75, split=True)
"""


@pytest.mark.blender
def test_only_a_closed_mesh_has_an_inside(tmp_path):
    root = make_film(tmp_path, ONE_SURFACE, **MEANT)
    driver.init_library(root)
    driver.run_measure(root, "S01")
    checks = mc.report(root, "S01")
    assert [f["id"] for f in checks["flags"] if f["check"] == "overlap"] == ["S01:overlap:block+set_room_table"]
    pairs = mc.load_measure(root, "S01")["frames"][0]["pairs"]
    assert next(d for a, b, d in pairs if {a, b} == {"block", "set_room_table"}) == pytest.approx(-0.05, abs=0.01)


# 30 frames. A block sunk into the table, one that floats, one that lies down and stands itself up again, and a gate
# that swings into a cabinet in front of the camera.
FAULTS = """
sc.frame_end = 30
for name, x, y, z in (("sunk", 1.0, 1.0, 0.45), ("floating", -1.0, -0.4, 0.3), ("topple", -0.2, -0.7, 0.0)):
    box(name, 0.2, 0.2, 0.3, x=x, y=y, z=z)
box("set_cabinet", 0.2, 0.2, 0.5, x=0.5, y=0.3)
gate = box("set_gate", 0.02, 0.5, 0.6, x=0.2, y=0.3)
for frame, turn in ((1, 0.0), (24, 90.0)):
    gate.rotation_euler.z = math.radians(turn)
    gate.keyframe_insert("rotation_euler", frame=frame)
t = bpy.data.objects["topple"]
for frame, turn, z in ((1, 0.0, 0.0), (5, 90.0, 0.1), (19, 90.0, 0.1), (23, 0.0, 0.0)):
    t.rotation_euler.x = math.radians(turn)
    t.location.z = z
    t.keyframe_insert("rotation_euler", frame=frame)
    t.keyframe_insert("location", frame=frame)
"""


@pytest.fixture(scope="module")
def faulty(tmp_path_factory):
    root = make_film(tmp_path_factory.mktemp("faults"), FAULTS)
    driver.init_library(root)
    return root


@pytest.mark.blender
def test_check_motion_fails_penetrating_hovering_and_self_righting_things(faulty, monkeypatch, capsys):
    monkeypatch.chdir(faulty)
    assert main(["check-motion", "S01"]) == 1
    out = capsys.readouterr().out
    assert "Measuring" in out
    report = json.loads(mc.qc_path(faulty, "S01").read_text(encoding="utf-8"))
    must = {f["id"]: f for f in report["checks"]["flags"] if f["severity"] == "high"}
    assert "(frames 1-30)" in must["S01:overlap:sunk+set_room_table"]["message"]
    assert "(frames 1-30)" in must["S01:hover:floating"]["message"]
    assert "stands itself up" in must["S01:rest:topple"]["message"]
    assert "(frames 2" in must["S01:rest:topple"]["message"]  # it rises from frame 20 on
    assert "faces the lens on frames 1-30" in must["S01:off_lens:mira"]["message"]
    assert "goes through set_cabinet" in must["S01:sweep:set_gate+set_cabinet"]["message"]
    screen = next(f for f in report["checks"]["flags"] if f["id"] == "S01:screen_gap:set_gate+set_cabinet")
    assert screen["severity"] == "medium" and "of the frame width" in screen["message"]

    assert main(["check-motion", "S01"]) == 1  # nothing changed: no second run of Blender
    assert "Measuring" not in capsys.readouterr().out
    driver.overrides_path(faulty, "S01").write_text('{"samples": 1}', encoding="utf-8")
    assert not driver.measure_is_current(faulty, "S01")


@pytest.mark.blender
@pytest.mark.ffmpeg
def test_a_clay_with_a_head_on_the_lens_fails_check_clay(faulty, monkeypatch, capsys):
    values = faulty / "03_blender" / "clay-values.json"  # the helper's greys are too close for a clay
    values.write_text(json.dumps({"background": 0.85, "rules": [{"match": "mira*", "role": "hero", "grey": 0.3},
                                                                {"match": "set_*", "role": "set", "grey": 0.6},
                                                                {"match": "*", "role": "prop", "grey": 0.45}]}),
                      encoding="utf-8")
    clay.run_clay(faulty, "S01")
    monkeypatch.chdir(faulty)
    assert main(["check-clay", "S01"]) == 1
    assert "mira faces the lens on frames 1-30" in capsys.readouterr().out
    heads = [d["chars"]["mira"]["head"] for d in cc.load_report(faulty, "S01")["drawings"]]
    assert all(h["source"] == "eyes" and h["on_screen"] and h["hidden_by"] is None for h in heads)
    assert max(h["lens_deg"] for h in heads) < 35


# a block put away by a scale of nothing, as a mouth that is not speaking is
PUT_AWAY = """
box("away", 0.2, 0.2, 0.2, x=0.6, y=-0.3).scale = (0.0, 0.0, 0.0)
"""


@pytest.mark.blender
@pytest.mark.ffmpeg
def test_a_thing_scaled_to_nothing_stops_no_clay_measurement(tmp_path):
    root = make_film(tmp_path, PUT_AWAY)
    (root / "03_blender" / "clay-values.json").write_text(json.dumps(
        {"background": 0.85, "rules": [{"match": "mira*", "role": "hero", "grey": 0.3},
                                       {"match": "set_*", "role": "set", "grey": 0.6},
                                       {"match": "*", "role": "prop", "grey": 0.45}]}), encoding="utf-8")
    clay.run_clay(root, "S01")
    drawing = cc.load_report(root, "S01")["drawings"][0]
    assert drawing["chars"]["mira"]["head"]["hidden_by"] is None and drawing["chars"]["mira"]["feet"]


@pytest.mark.blender
def test_what_has_not_changed_is_built_once_and_a_shape_that_changes_is_seen(tmp_path):
    """A shape key moves no matrix, so the place alone does not say that a thing is as it was."""
    out = tmp_path / "built.json"
    script = COMMON + """
from story_shorts.blender_lib import motion_facts as mf
clear()
sc = bpy.context.scene
rests, grows, walks = box("rests", 1, 1, 1), box("grows", 1, 1, 1, x=3), box("walks", 1, 1, 1, x=-3)
grows.shape_key_add(name="Basis")
tall = grows.shape_key_add(name="tall")
for v in tall.data[4:]:
    v.co.z += 1.0
for frame, value, x in ((1, 0.0, -3), (3, 1.0, -4)):
    tall.value, walks.location.x = value, x
    tall.keyframe_insert("value", frame=frame)
    walks.keyframe_insert("location", frame=frame)
built, frames = {}, []
for frame in (1, 2, 3):
    sc.frame_set(frame)
    frames.append(mf.bodies([rests, grows, walks], bpy.context.evaluated_depsgraph_get(), 1.0, built))
names = ("rests", "grows", "walks")
got = {name: [len({id(bodies[i]) for bodies in frames}), float(frames[-1][i].hi[2]), float(frames[-1][i].lo[0])]
       for i, name in enumerate(names)}
open(OUT, "w").write(json.dumps(got))
"""
    run_in_blender(tmp_path, script, out)
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got == {"rests": [1, 1.0, -0.5], "grows": [3, 2.0, 2.5], "walks": [3, 1.0, -4.5]}


@pytest.mark.blender
def test_the_facts_say_who_carries_a_character_and_whose_two_hands_hold_a_thing(tmp_path):
    out = tmp_path / "held.json"
    script = COMMON + '''
from story_shorts.blender_lib import motion_facts as mf
clear()
sc = bpy.context.scene
def empty(name, parent=None):
    o = bpy.data.objects.new(name, None)
    sc.collection.objects.link(o)
    o.parent = parent
    return o
floor = box("set_floor", 4.0, 4.0, 0.1, z=-0.1)
ana_root = empty("ana_root")
ana = [ana_root, box("ana_body", 0.3, 0.2, 0.9, y=0.4, parent=ana_root)]
ana += [box(f"ana_hand_{side}", 0.06, 0.06, 0.06, x=x, z=0.8, parent=ana_root) for side, x in (("L", 0.16), ("R", -0.16))]
ben_root = empty("ben_root", parent=ana[1])
ben = [ben_root, box("ben_body", 0.2, 0.2, 0.3, y=1.0, z=0.5, parent=ben_root)]
cup = box("cup", 0.22, 0.06, 0.06, z=0.8)  # 2 cm from each hand
ball = box("ball", 0.06, 0.06, 0.06, x=0.24, z=0.8)  # 2 cm from one hand only
sc.camera = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
sc.collection.objects.link(sc.camera)
bpy.context.view_layer.update()
facts = mf.Facts(sc, {"ana": ana, "ben": ben}, {"cup": [cup], "ball": [ball]}, {}, [floor], ground=["set_floor"])
facts.sample(1)
row = facts.finish()["frames"][0]
open(OUT, "w").write(json.dumps({"carried": {n: c["held_by"] for n, c in row["chars"].items()},
                                 "in_hands": {n: p["in_hands"] for n, p in row["props"].items()}}))
'''
    run_in_blender(tmp_path, script, out)
    assert json.loads(out.read_text(encoding="utf-8")) == {"carried": {"ana": None, "ben": "ana"},
                                                           "in_hands": {"cup": "ana", "ball": None}}
