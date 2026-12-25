"""check-frame: shape, grid, box maths, line-up comparison, safe zones, report files and frame lookup."""
import json

import pytest
from PIL import Image

from story_shorts import check_frame as cf
from story_shorts.cli import main
from story_shorts.project import ProjectError

LINEUP = {"jobs": [{"id": "scale_lineup", "out": "02_references/scale-lineup.png", "lineup": {"items": [
    {"image": "02_references/props/trunk/hero.png", "height_cm": 50},
    {"image": "02_references/characters/mira/fullbody.png", "height_cm": 150},
    {"image": "02_references/props/compass/hero.png", "width_cm": 7.5}]}}]}


def _frame(root, size=(1080, 1920), job="S01_start"):
    out = root / "04_frames" / f"{job}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (120, 120, 120)).save(out)
    (root / "04_frames" / "frames.json").write_text(
        json.dumps({"jobs": [{"id": job, "out": f"04_frames/{job}.png", "prompt": "x"}]}), encoding="utf-8")
    return out


def _report(root, name):
    return json.loads((root / "qc" / "frames" / f"{name}.json").read_text(encoding="utf-8"))


def _set_film(root, aspect, letterbox=None):
    text = (root / "story-shorts.toml").read_text(encoding="utf-8")
    text = text.replace('aspect = "9:16"', f'aspect = "{aspect}"')
    if letterbox:
        text = text.replace('# letterbox = "2.39"', 'letterbox = "2.39"')
    (root / "story-shorts.toml").write_text(text, encoding="utf-8")


def test_shape_is_checked_for_both_film_shapes(film):
    _frame(film, (1080, 1920))
    cf.check_frame(film, "S01_start")
    assert _report(film, "S01_start")["shape_ok"] is True
    _frame(film, (1920, 1080))
    cf.check_frame(film, "S01_start")
    data = _report(film, "S01_start")
    assert data["shape_ok"] is False and [f["category"] for f in data["flags"]] == ["shape"]
    _set_film(film, "16:9")
    cf.check_frame(film, "S01_start")
    assert _report(film, "S01_start")["shape_ok"] is True


def test_letterbox_band_is_reported(film):
    _set_film(film, "16:9", letterbox=True)
    _frame(film, (1920, 1080))
    cf.check_frame(film, "S01_start")
    top, bottom = _report(film, "S01_start")["letterbox_band"]
    assert top == pytest.approx(12.8, abs=0.1) and bottom == pytest.approx(87.2, abs=0.1)


def test_grid_image_has_the_films_size(film):
    _frame(film, (540, 960))
    md = cf.check_frame(film, "S01_start", grid=True)
    grid = film / "qc" / "frames" / "S01_start_grid.png"
    assert grid.is_file()
    with Image.open(grid) as im:
        assert im.size == (540, 960)
        assert im.getpixel((54, 500)) == (0, 220, 255)  # the 10 % line, over a plain grey frame
    assert "S01_start_grid.png" in md.read_text(encoding="utf-8")
    assert _report(film, "S01_start")["grid"] == "qc/frames/S01_start_grid.png"


def test_box_maths(film):
    _frame(film, (1000, 2000))
    cf.check_frame(film, "S01_start", boxes=["hero=20,10,60,70"])
    (box,) = _report(film, "S01_start")["boxes"]
    assert box["height"] == pytest.approx(0.6) and box["width"] == pytest.approx(0.4)
    assert box["height_px"] == 1200 and box["width_px"] == 400
    assert box["edges"] == {"left": 20, "top": 10, "right": 40, "bottom": 30}


@pytest.mark.parametrize("bad", ["hero", "hero=1,2,3", "hero=a,b,c,d", "hero=-1,0,50,50", "hero=0,0,101,50",
                                 "hero=50,0,40,50", "hero=0,50,50,50", "=0,0,50,50", "he ro=0,0,50,50"])
def test_a_bad_box_is_refused_with_the_expected_form(film, bad):
    _frame(film)
    with pytest.raises(ProjectError, match="NAME=LEFT,TOP,RIGHT,BOTTOM"):
        cf.check_frame(film, "S01_start", boxes=[bad])


def test_duplicate_box_names_are_refused(film):
    _frame(film)
    with pytest.raises(ProjectError, match="same name"):
        cf.check_frame(film, "S01_start", boxes=["a=0,0,10,10", "A=20,20,30,30"])


def _lineup(root):
    (root / "02_references" / "refs.json").write_text(json.dumps(LINEUP), encoding="utf-8")


def test_lineup_comparison_passes_at_the_right_ratio(film):
    _lineup(film)
    _frame(film)
    cf.check_frame(film, "S01_start", boxes=["mira=30,20,60,80", "trunk=10,50,30,70"])  # 0.2 / 0.6 = 1/3
    data = _report(film, "S01_start")
    (pair,) = data["scale"]
    assert pair["pair"] == "trunk to mira"
    assert pair["measured"] == pytest.approx(0.333, abs=0.001) and pair["expected"] == pytest.approx(0.333, abs=0.001)
    assert pair["difference_pct"] == pytest.approx(0, abs=0.5) and not pair["flag"]
    assert not [f for f in data["flags"] if f["category"] == "scale"]


def test_lineup_comparison_flags_a_wrong_ratio(film):
    _lineup(film)
    _frame(film)
    cf.check_frame(film, "S01_start", boxes=["mira=30,20,60,80", "trunk=10,40,30,80"])  # 0.4 / 0.6 = 2/3, twice too big
    data = _report(film, "S01_start")
    assert data["scale"][0]["difference_pct"] == pytest.approx(100, abs=1) and data["scale"][0]["flag"]
    assert [f["category"] for f in data["flags"] if f["category"] == "scale"] == ["scale"]
    md = (film / "qc" / "frames" / "S01_start.md").read_text(encoding="utf-8")
    assert "same distance from the camera" in md


def test_bad_lineup_heights_are_skipped_not_divided_by(film):
    bad = {"jobs": [{"id": "l", "out": "x.png", "lineup": {"items": [
        {"image": "a/zero.png", "name": "zero", "height_cm": 0},
        {"image": "a/flag.png", "name": "flag", "height_cm": True},
        {"image": "a/ok.png", "name": "ok", "height_cm": 10}]}}]}
    (film / "02_references" / "refs.json").write_text(json.dumps(bad), encoding="utf-8")
    assert set(cf.lineup_heights(film)) == {"ok", "a"}


def test_a_stem_shared_by_two_items_is_not_a_key(film):
    _lineup(film)
    heights = cf.lineup_heights(film)
    assert "hero" not in heights and heights["trunk"] == 50 and heights["fullbody"] == 150


def test_boxes_not_in_the_lineup_are_not_compared(film):
    _lineup(film)
    _frame(film)
    cf.check_frame(film, "S01_start", boxes=["mira=30,20,60,80", "ghost=10,40,30,80"])
    assert _report(film, "S01_start")["scale"] == []


def test_zone_overlap_inside_touching_and_clear(film):
    _frame(film)
    cf.check_frame(film, "S01_start",
                   boxes=["clear=20,20,60,60", "touch=20,50,60,85", "inside=30,85,70,98", "edge=20,20,60,81.77"])
    data = _report(film, "S01_start")
    zones = data["zones"]
    assert zones["clear"] == {"top": 0, "bottom": 0, "right": 0}
    assert 0 < zones["touch"]["bottom"] < 0.5
    assert zones["inside"]["bottom"] == 1.0
    sev = {(f["text"].split(":")[0]): f["severity"] for f in data["flags"] if f["category"] == "safe-zone"}
    assert sev == {"touch": "low", "inside": "medium"}  # "edge" ends on the zone's edge: touching is not inside
    assert all(f["severity"] != "high" for f in data["flags"])


def test_right_and_top_zones(film):
    _frame(film)
    cf.check_frame(film, "S01_start", boxes=["side=50,30,100,60", "head=40,0,60,4"])
    zones = _report(film, "S01_start")["zones"]
    assert zones["side"]["right"] == pytest.approx(0.2963, abs=0.001)
    assert zones["head"]["top"] == 1.0


def test_no_zones_on_a_16_9_film(film):
    _set_film(film, "16:9")
    _frame(film, (1920, 1080))
    cf.check_frame(film, "S01_start", boxes=["a=95,90,100,100"])
    data = _report(film, "S01_start")
    assert data["zones"] == {} and not data["flags"]
    assert "zone" not in (film / "qc" / "frames" / "S01_start.md").read_text(encoding="utf-8").lower()


def test_report_files_hold_the_numbers(film):
    _lineup(film)
    _frame(film)
    md = cf.check_frame(film, "S01_start", boxes=["mira=30,20,60,80", "trunk=10,50,30,70"])
    text = md.read_text(encoding="utf-8")
    assert md.name == "S01_start.md" and md.with_suffix(".json").is_file()
    assert "| mira | 0.600 (1152 px)" in text and "| trunk to mira | 0.333 | 0.333 |" in text
    assert "In bottom zone" in text
    assert _report(film, "S01_start")["item"] == "S01_start"


def test_a_job_id_resolves_through_frames_json_and_an_unknown_id_lists_the_known(film):
    _frame(film)
    assert cf.resolve_frame(film, "S01_start")[1] == film / "04_frames" / "S01_start.png"
    with pytest.raises(ProjectError, match="known frame ids: S01_start"):
        cf.check_frame(film, "S09_end")


def test_an_image_path_inside_the_film_works_and_one_outside_is_refused(film, tmp_path):
    _frame(film)
    cf.check_frame(film, str(film / "04_frames" / "S01_start.png"))
    assert (film / "qc" / "frames" / "S01_start.json").is_file()
    outside = tmp_path / "elsewhere.png"
    Image.new("RGB", (10, 10)).save(outside)
    with pytest.raises(ProjectError, match="outside the film"):
        cf.check_frame(film, str(outside))


@pytest.mark.parametrize("size,ok", [((572, 1024), True), ((768, 1376), True), ((1024, 1024), False),
                                     ((1024, 572), False)])
def test_native_image_model_sizes_have_the_shape_within_a_tolerance(film, size, ok):
    _frame(film, size)
    cf.check_frame(film, "S01_start")
    data = _report(film, "S01_start")
    assert data["shape_ok"] is ok and bool([f for f in data["flags"] if f["category"] == "shape"]) is (not ok)


def test_sheet_reports_by_path_do_not_overwrite_each_other(film):
    for who in ("mira", "pip"):
        folder = film / "02_references" / "characters" / who
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1080, 1920)).save(folder / "pose-sheet.png")
        cf.check_frame(film, str(folder / "pose-sheet.png"), boxes=[f"{who}=10,10,50,90"])
    names = sorted(p.name for p in (film / "qc" / "frames").glob("*.json"))
    assert len(names) == 2 and all("pose-sheet" in n for n in names)
    assert {json.loads((film / "qc" / "frames" / n).read_text(encoding="utf-8"))["boxes"][0]["name"]
            for n in names} == {"mira", "pip"}


def test_a_width_cm_item_is_compared_by_its_width(film):
    _lineup(film)
    _frame(film)  # the compass is 7.5 cm wide and mira 150 cm tall: 1/20
    cf.check_frame(film, "S01_start", boxes=["mira=30,20,60,80", "compass=10,50,12,52"])
    (pair,) = _report(film, "S01_start")["scale"]
    assert pair["pair"] == "compass to mira"
    # the compass box is 2% of 1080 = 21.6 px wide, mira 60% of 1920 = 1152 px tall: 0.01875 against 0.05
    assert pair["measured"] == pytest.approx(0.019, abs=0.001) and pair["flag"]


def test_cli_prints_and_returns_zero(film, monkeypatch, capsys):
    _frame(film)
    monkeypatch.chdir(film)
    code = main(["check-frame", "S01_start", "--grid", "--box", "a=10,10,30,30", "--box", "b=40,40,45,95"])
    out = capsys.readouterr().out
    assert code == 0 and "has the film's shape" in out and "a: height 0.200" in out
    assert "[safe-zone]" in out and "Report: qc/frames/S01_start.md" in out
    assert main(["check-frame", "nope"]) == 2


def test_grid_has_short_ticks_every_2_percent_between_the_10_percent_lines(film):
    _frame(film, (540, 960))
    cf.check_frame(film, "S01_start", grid=True)
    with Image.open(film / "qc" / "frames" / "S01_start_grid.png") as im:
        yellow = (255, 255, 0)
        for pct in (2, 4, 6, 8, 12):  # none is a 10% line
            x = round(540 * pct / 100)
            assert im.getpixel((x, 1)) == yellow and im.getpixel((x, 958)) == yellow, pct  # top and bottom edge
            y = round(960 * pct / 100)
            assert im.getpixel((1, y)) == yellow and im.getpixel((538, y)) == yellow, pct  # left and right edge
        assert im.getpixel((x + 3, 1)) != yellow  # between two ticks
        assert im.getpixel((x, 40)) != yellow  # a tick is short: well inside the frame it is gone


def test_the_grid_note_and_help_mention_the_ticks(film, capsys):
    _frame(film, (540, 960))
    md = cf.check_frame(film, "S01_start", grid=True)
    assert "every 2%" in md.read_text(encoding="utf-8")
    try:
        main(["check-frame", "--help"])
    except SystemExit:
        pass
    out = " ".join(capsys.readouterr().out.split())
    assert "every 2%" in out and "width_cm" in out


# ---------------------------------------------------------------- --over

def _render(root, size=(720, 1280), grey=200, mode="RGBA", name="S01_last"):
    out = root / "03_blender" / "shots" / "S01" / "stills" / f"{name}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, (grey,) * len(mode)).save(out)
    return out


def test_over_writes_three_panels(film):
    _frame(film, (1080, 1920))
    render = _render(film)
    cf.check_frame(film, "S01_start", over=str(render))
    over = film / "qc" / "frames" / "S01_start_over.png"
    with Image.open(over) as im:
        assert im.size == (3 * 450, 800 + 16)
        px = im.convert("RGB").getpixel
        assert abs(px((100, 316))[0] - 120) <= 2  # frame
        assert abs(px((450 + 100, 316))[0] - 200) <= 2  # render
        assert abs(px((900 + 100, 316))[0] - 160) <= 2  # blend
        assert px((900 + 45, 316)) == (0, 220, 255)  # the 10 % line, right panel only
        assert px((45, 316)) != (0, 220, 255) and px((450 + 45, 316)) != (0, 220, 255)
        yellow = (255, 255, 0)  # a 2 % tick on the blend's top edge, none on the others
        assert px((900 + 9, 16 + 1)) == yellow and px((9, 16 + 1)) != yellow and px((450 + 9, 16 + 1)) != yellow
    data = _report(film, "S01_start")
    assert data["overlay"] == "qc/frames/S01_start_over.png"
    assert any("50/50 blend" in n for n in data["notes"])
    assert not any("differ in shape" in n for n in data["notes"])


def test_no_overlay_key_without_over(film):
    _frame(film)
    cf.check_frame(film, "S01_start")
    assert "overlay" not in _report(film, "S01_start")
    assert not (film / "qc" / "frames" / "S01_start_over.png").exists()


def test_over_accepts_a_job_id_or_an_in_film_path_and_refuses_outside(film, tmp_path):
    _frame(film, job="S01_start")
    _frame_two = film / "04_frames" / "S01_end.png"
    Image.new("RGB", (1080, 1920), (50, 50, 50)).save(_frame_two)
    data = json.loads((film / "04_frames" / "frames.json").read_text(encoding="utf-8"))
    data["jobs"].append({"id": "S01_end", "out": "04_frames/S01_end.png", "prompt": "x"})
    (film / "04_frames" / "frames.json").write_text(json.dumps(data), encoding="utf-8")
    cf.check_frame(film, "S01_start", over="S01_end")
    assert (film / "qc" / "frames" / "S01_start_over.png").is_file()
    render = _render(film)
    cf.check_frame(film, "S01_start", over=str(render.relative_to(film)))
    outside = tmp_path / "elsewhere.png"
    Image.new("RGB", (10, 10)).save(outside)
    with pytest.raises(ProjectError, match="outside the film"):
        cf.check_frame(film, "S01_start", over=str(outside))
    with pytest.raises(ProjectError, match="neither a job id"):
        cf.check_frame(film, "S01_start", over="nope")


def test_over_notes_a_shape_mismatch(film):
    _frame(film, (1080, 1920))
    render = _render(film, (1280, 720))
    cf.check_frame(film, "S01_start", over=str(render))
    notes = _report(film, "S01_start")["notes"]
    assert any("the two images differ in shape: the overlay fits the second inside the frame" in n for n in notes)
    with Image.open(film / "qc" / "frames" / "S01_start_over.png") as im:
        px = im.convert("RGB").getpixel  # panels are 450 x 800; the 16:9 render fits as 450 x 253, centred
        assert px((450 + 225, 16 + 400))[0] > 150 and px((450 + 225, 16 + 20)) == (0, 0, 0)


def test_cli_over_prints_the_overlay_path(film, monkeypatch, capsys):
    _frame(film)
    render = _render(film)
    monkeypatch.chdir(film)
    assert main(["check-frame", "S01_start", "--over", str(render)]) == 0
    assert "Overlay: qc/frames/S01_start_over.png" in capsys.readouterr().out
    try:
        main(["check-frame", "--help"])
    except SystemExit:
        pass
    assert "--over" in capsys.readouterr().out


# ---------------------------------------------------------------- the render a frame is checked against

def _shots(root, shots, defaults=None):
    folder = root / "05_prompts"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "shots.json").write_text(json.dumps({"defaults": defaults or {"route": "frames"}, "shots": shots}),
                                       encoding="utf-8")


def _stills(root, sid, *, record=True, last=True):
    from story_shorts import clay
    s = clay.stills_paths(root, sid)
    s.dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (540, 960), (60, 90, 60)).save(s.first)
    if last:
        Image.new("RGB", (540, 960), (90, 60, 60)).save(s.last)
    if record:
        s.json.write_text("{}", encoding="utf-8")
    return s


def test_render_for_follows_the_shots_frames_list_not_the_name(film):
    _shots(film, [{"id": "S05", "frames": ["opening", "closing"]}, {"id": "S06", "frames": ["lone"]}])
    s5, s6 = _stills(film, "S05"), _stills(film, "S06")
    assert cf.render_for(film, "opening") == s5.first
    assert cf.render_for(film, "closing") == s5.last
    assert cf.render_for(film, "lone") == s6.first  # a shot with one frame has a first still only
    assert cf.render_for(film, "in_no_shot") is None


def test_a_chained_shot_has_only_its_end_frame_as_an_input(film):
    _shots(film, [{"id": "S05", "frames": ["a", "b"]}, {"id": "S06", "chain": True, "frames": ["ignored", "tail"]}])
    s6 = _stills(film, "S06")
    assert cf.render_for(film, "tail") == s6.last
    assert cf.render_for(film, "ignored") is None


def test_render_for_is_none_without_stills_json_or_the_png_and_for_a_blender_shot(film):
    _shots(film, [{"id": "S05", "frames": ["a", "b"]}, {"id": "S07", "route": "blender"}])
    s = _stills(film, "S05", record=False)
    assert cf.render_for(film, "a") is None  # no stills.json: not a finished render
    s.json.write_text("{}", encoding="utf-8")
    s.last.unlink()
    assert cf.render_for(film, "a") == s.first and cf.render_for(film, "b") is None
    assert cf.render_for(film, "S07") is None


def test_check_frame_lays_the_frame_over_its_render_when_over_is_not_given(film):
    _frame(film, job="opening")
    _shots(film, [{"id": "S05", "frames": ["opening", "closing"]}])
    _stills(film, "S05")
    cf.check_frame(film, "opening")
    data = _report(film, "opening")
    assert data["overlay"] == "qc/frames/opening_over.png"
    assert any(n.startswith("render: 03_blender/shots/S05/stills/S05_first.png") and "shot S05" in n
               for n in data["notes"])


def test_check_frame_says_when_there_is_no_render_and_over_still_overrides(film):
    _frame(film, job="opening")
    _shots(film, [{"id": "S05", "frames": ["opening"]}])
    cf.check_frame(film, "opening")
    data = _report(film, "opening")
    assert "overlay" not in data
    assert any("no render to measure this frame against" in n and "single-camera blockout" in n for n in data["notes"])
    _stills(film, "S05")
    other = film / "other.png"
    Image.new("RGB", (540, 960), (10, 10, 10)).save(other)
    cf.check_frame(film, "opening", over="other.png")
    assert not any(n.startswith("render:") for n in _report(film, "opening")["notes"])
    assert "overlay" in _report(film, "opening")


def test_a_frame_in_no_shot_gets_no_render_note(film):
    _frame(film)
    cf.check_frame(film, "S01_start")
    assert not any("render" in n for n in _report(film, "S01_start")["notes"])


# ---------------------------------------------------------------- the shift against the render

def _pair(film, pct=0.0, job="S01_start"):
    """A frame job that is a repainted copy of a synthetic render, laid `pct` % of the width left of it, and the render."""
    from story_shorts.review import imwrite
    from test_alignment import _restyled, _set_render

    render = _set_render()
    frame = _restyled(_set_render(shift_x=-render.shape[1] * pct / 100))
    out = film / "04_frames" / f"{job}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    imwrite(out, frame)
    (film / "04_frames" / "frames.json").write_text(
        json.dumps({"jobs": [{"id": job, "out": f"04_frames/{job}.png", "prompt": "x"}]}), encoding="utf-8")
    path = film / "03_blender" / "shots" / "S01" / "stills" / "S01_first.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    imwrite(path, render)
    return path


def test_over_measures_the_shift_and_writes_it_to_the_report_and_the_overlay_keeps_its_size(film):
    render = _pair(film, 3.0)
    cf.check_frame(film, "S01_start", over=str(render))
    data = _report(film, "S01_start")
    sh = data["shift"]
    assert sh["enough"] and abs(sh["median_dx"] - 3.0) < 0.7 and sh["against"].endswith("S01_first.png")
    assert sh["flagged"] is False and sh["worst"] and all(p["used"] for p in sh["patches"])
    assert "shift" not in {f["category"] for f in data["flags"]}  # measured, not yet a flag
    assert any("measured, not yet a flag" in n for n in data["notes"])
    assert "Shift of set pieces" in (film / "qc" / "frames" / "S01_start.md").read_text(encoding="utf-8")
    with Image.open(film / "qc" / "frames" / "S01_start_over.png") as im:
        assert im.size == (3 * 450, 800 + 16)
        rgb = im.convert("RGB")  # once: converting for each pixel read made this take minutes
        arrows = sum(1 for x in range(900, 1350) for y in range(16, 816, 3) if rgb.getpixel((x, y)) in
                     ((255, 200, 0), (60, 230, 90)))
    assert arrows > 20  # the arrows are drawn on the blend


def test_the_shift_is_measured_against_the_found_render_without_over(film):
    _shots(film, [{"id": "S01", "frames": ["opening"]}])
    _stills(film, "S01")  # (flat stills, then the render the frame was made from replaces the first)
    _pair(film, 0.0, job="opening")
    cf.check_frame(film, "opening")
    assert _report(film, "opening")["shift"]["enough"]


@pytest.mark.parametrize("pct, severity", [(3.0, "medium"), (7.0, "high")])
def test_a_shift_is_a_flag_once_the_measure_is_flagged(film, monkeypatch, pct, severity):
    render = _pair(film, pct)
    cf.check_frame(film, "S01_start", over=str(render))
    assert not _report(film, "S01_start")["flags"] or all(f["category"] != "shift" for f in _report(film, "S01_start")["flags"])
    monkeypatch.setattr(cf, "SHIFT_FLAGGED", True)
    cf.check_frame(film, "S01_start", over=str(render))
    flags = [f for f in _report(film, "S01_start")["flags"] if f["category"] == "shift"]
    assert [f["severity"] for f in flags] == [severity]


def test_a_frame_in_its_place_has_no_shift_flag_even_when_flagged(film, monkeypatch):
    monkeypatch.setattr(cf, "SHIFT_FLAGGED", True)
    render = _pair(film, 0.0)
    cf.check_frame(film, "S01_start", over=str(render))
    assert not [f for f in _report(film, "S01_start")["flags"] if f["category"] == "shift"]


def test_a_picture_with_too_few_features_says_so_and_never_flags(film, monkeypatch):
    monkeypatch.setattr(cf, "SHIFT_FLAGGED", True)
    _frame(film)
    render = _render(film)
    cf.check_frame(film, "S01_start", over=str(render))
    data = _report(film, "S01_start")
    assert data["shift"]["enough"] is False and data["shift"]["median_dx"] is None
    assert any("not enough set features to measure" in n for n in data["notes"]) and not data["flags"]


def test_ignore_leaves_the_patches_inside_a_box_out_and_a_bad_box_is_refused(film):
    render = _pair(film, 3.0)
    cf.check_frame(film, "S01_start", over=str(render))
    every = _report(film, "S01_start")["shift"]["n_used"]
    cf.check_frame(film, "S01_start", over=str(render), ignore=["hero=0,0,100,50"])
    sh = _report(film, "S01_start")["shift"]
    assert sh["n_used"] < every and sh["ignored"] == ["hero"] and all(p["box"][3] > 50 for p in sh["patches"])
    with pytest.raises(ProjectError, match="not valid"):
        cf.check_frame(film, "S01_start", over=str(render), ignore=["nope"])


def test_the_cli_prints_the_shift_line_and_takes_ignore(film, monkeypatch, capsys):
    render = _pair(film, 3.0)
    monkeypatch.chdir(film)
    assert main(["check-frame", "S01_start", "--over", str(render), "--ignore", "hero=0,0,100,10"]) == 0
    out = capsys.readouterr().out
    assert "shift against 03_blender/shots/S01/stills/S01_first.png: median +3" in out and "(measured, not yet a flag)" in out


def test_an_unreadable_pair_keeps_the_error(film):
    _frame(film)
    bad = film / "bad.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(ProjectError, match="is not an image"):
        cf.check_frame(film, "S01_start", over=str(bad))


def test_the_reviewer_skill_quotes_the_shift_limits_and_says_whether_it_flags():
    from pathlib import Path
    text = " ".join((Path(cf.__file__).parents[2] / "skills" / "reviewer" / "SKILL.md").read_text(encoding="utf-8").split())
    frame_pair = text[text.index("**Frame pair"):]
    frame_pair = frame_pair[:frame_pair.index(" - **", 5)]
    for phrase, const in (("Limits: SHIFT_SHOULD_FIX_PCT {} %", cf.SHIFT_SHOULD_FIX_PCT),
                          ("and SHIFT_MUST_FIX_PCT {} %", cf.SHIFT_MUST_FIX_PCT),
                          ("at least {} patches with a trusted match", cf.SHIFT_MIN_PATCHES)):
        assert phrase.format(f"{const:g}") in frame_pair, phrase
    assert cf.SHIFT_BASIS in frame_pair
    assert ("only reports" if not cf.SHIFT_FLAGGED else "is a flag") in frame_pair


def test_check_frame_prints_the_size_advisory_only_when_the_spend_line_says_off_size(film, capsys):
    _frame(film)
    log = film / ".story-shorts" / "spend.jsonl"
    log.parent.mkdir(exist_ok=True)

    def line(off):
        return json.dumps({"command": "frames", "item": "S01_start", "usd": 0.1, "detail": "m", "task": "image",
                           "model": "m", "asked": {"aspect": "9:16", "size": "2K", "expected_px": ["1536x2752"]},
                           "got": {"size": "1080x1920"}, "off": off}) + "\n"
    log.write_text(line([]), encoding="utf-8")
    cf.check_frame(film, "S01_start")
    assert not any(n.startswith(cf.SIZE_NOTE) for n in _report(film, "S01_start")["notes"])
    log.write_text(line([]) + line(["size"]), encoding="utf-8")
    cf.check_frame(film, "S01_start")
    (note,) = [n for n in _report(film, "S01_start")["notes"] if n.startswith(cf.SIZE_NOTE)]
    assert "1536x2752" in note and "doctor --live --route image" in note
    assert _report(film, "S01_start")["flags"] == []  # advice, not a flag


def test_the_cli_prints_the_size_advisory_before_the_flags_and_the_shift_line(film, monkeypatch, capsys):
    render = _pair(film, 3.0)
    log = film / ".story-shorts" / "spend.jsonl"
    log.parent.mkdir(exist_ok=True)
    log.write_text(json.dumps({"command": "frames", "item": "S01_start", "usd": 0.1, "detail": "m", "task": "image",
                               "model": "m", "asked": {"aspect": "9:16", "size": "2K", "expected_px": ["1536x2752"]},
                               "got": {"size": "1080x1920"}, "off": ["size"]}) + "\n", encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["check-frame", "S01_start", "--over", str(render)]) == 0
    out = capsys.readouterr().out
    assert out.index(cf.SIZE_NOTE) < out.index("shift against") < out.index("Overlay:") < out.index("Report:")


def test_a_job_whose_id_differs_from_its_out_stem_finds_its_render_by_id_and_by_path(film):
    _shots(film, [{"id": "S03", "frames": ["S03_start", "S03_end"]}])
    s3 = _stills(film, "S03")
    out = film / "04_frames"
    out.mkdir(exist_ok=True)
    Image.new("RGB", (540, 960), (70, 70, 70)).save(out / "S03_end.png")
    (out / "frames.json").write_text(json.dumps({"jobs": [{"id": "frame_S03_end", "out": "04_frames/S03_end.png",
                                                            "prompt": "x"}]}), encoding="utf-8")
    assert cf.render_for(film, "frame_S03_end") == s3.last
    for ref in ("frame_S03_end", "04_frames/S03_end.png"):
        cf.check_frame(film, ref)
        data = _report(film, "frame_S03_end")
        assert data["overlay"] and "shift" in data
