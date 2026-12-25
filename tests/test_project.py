import pytest

from story_shorts.project import ProjectError, find_root, load_config, load_key


def test_find_root_walks_up(project):
    (project / "01_story").mkdir()
    assert find_root(project / "01_story") == project.resolve()


def test_find_root_outside_project(tmp_path):
    with pytest.raises(ProjectError, match=r"no story-shorts.toml found .*story-shorts init"):
        find_root(tmp_path)


def test_default_image_price_is_the_2k_price():
    from story_shorts.project import DEFAULT_PRICES

    assert DEFAULT_PRICES["image"] == 0.07


def test_config_defaults(project):
    c = load_config(project)
    assert (c.title, c.slug, c.aspect, c.backend) == ("Test Film", "test-film", "9:16", "api")
    assert c.models == {"image": "gemini-nano-banana-3", "video": "gemini-omni-1.2-flash", "review": "gemini-4-hydrogen",
                        "tts": "gemini-3.8-flash-tts",
                        "driver": "alibaba/happywan", "music": "lyria-4"}
    assert c.prices["video_720p_per_s"] == 0.07 and c.image_size == "2K"
    assert c.gflow == {"output_dir": "", "gap_s": 90}


def test_config_overrides_prices(project):
    (project / "story-shorts.toml").write_text('title = "T"\n[prices]\nvideo_360p_per_s = 0.05\n', encoding="utf-8")
    assert load_config(project).prices["video_360p_per_s"] == 0.05


def test_config_image_size_from_models(project):
    (project / "story-shorts.toml").write_text('title = "T"\n[models]\nimage_size = "1K"\n', encoding="utf-8")
    c = load_config(project)
    assert c.image_size == "1K" and "image_size" not in c.models


def test_load_key_from_env_file(project, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert load_key(project) == "test-key"


def test_load_key_missing(project, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False); (project / ".env").unlink()
    with pytest.raises(ProjectError, match="GEMINI_API_KEY not found in the environment or in") as e:
        load_key(project)
    assert str(project / ".env") in str(e.value)  # the exact file it looked for


def test_load_key_never_reads_a_parent_folders_env(project, monkeypatch):
    """A key found in another project's folder would spend that project's money."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (project / ".env").unlink()
    (project.parent / ".env").write_text("GEMINI_API_KEY=parent-key\n", encoding="utf-8")
    with pytest.raises(ProjectError, match="not found"):
        load_key(project)


def test_slug_falls_back_to_untitled(project):
    (project / "story-shorts.toml").write_text('title = "ショート"\n', encoding="utf-8")
    assert load_config(project).slug == "untitled"


def test_load_key_handles_bom(project, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (project / ".env").write_bytes(b"\xef\xbb\xbfGEMINI_API_KEY=bom-key\n")
    assert load_key(project) == "bom-key"


def test_bad_backend(project):
    (project / "story-shorts.toml").write_text('title = "T"\nbackend = "cloud"\n', encoding="utf-8")
    with pytest.raises(ProjectError, match=r"'cloud'.*\"api\".*\"gflow\""):
        load_config(project)


def test_non_table_section(project):
    (project / "story-shorts.toml").write_text('title = "T"\nmodels = "x"\n', encoding="utf-8")
    with pytest.raises(ProjectError, match=r"story-shorts.toml: \[models\] must be a table"):
        load_config(project)


def _write(project, text):
    (project / "story-shorts.toml").write_text(text, encoding="utf-8")


def test_shape_defaults(project):
    c = load_config(project)
    assert c.letterbox is None and c.blender == {"path": "", "standin_iou": 0.85}


def test_wide_film_with_letterbox(project):
    _write(project, 'title = "T"\naspect = "16:9"\nletterbox = "2.39"\n[blender]\npath = "x"\n')
    c = load_config(project)
    assert (c.aspect, c.letterbox) == ("16:9", "2.39")
    assert c.blender == {"path": "x", "standin_iou": 0.85}


def test_bad_aspect_rejected(project):
    _write(project, 'title = "T"\naspect = "4:3"\n')
    with pytest.raises(ProjectError, match="aspect"):
        load_config(project)


def test_letterbox_needs_16_9(project):
    _write(project, 'title = "T"\nletterbox = "2.39"\n')
    with pytest.raises(ProjectError, match="letterbox"):
        load_config(project)
    _write(project, 'title = "T"\naspect = "16:9"\nletterbox = "1.85"\n')
    with pytest.raises(ProjectError, match="letterbox"):
        load_config(project)


def test_budget_default_is_no_cap(project):
    assert load_config(project).cap_usd is None


def test_budget_cap_parsed(project):
    _write(project, 'title = "T"\n[budget]\ncap_usd = 25\n')
    assert load_config(project).cap_usd == 25.0


@pytest.mark.parametrize("value", ["0", "-3", '"ten"', "true"])
def test_budget_cap_validated(project, value):
    _write(project, f'title = "T"\n[budget]\ncap_usd = {value}\n')
    with pytest.raises(ProjectError, match=r"\[budget\] cap_usd"):
        load_config(project)


def test_budget_must_be_a_table(project):
    _write(project, 'title = "T"\nbudget = 5\n')
    with pytest.raises(ProjectError, match=r"\[budget\] must be a table"):
        load_config(project)


def test_checks_default_and_override(project):
    assert load_config(project).checks == {"light_step_medium": 4, "light_step_high": 8, "lens_deg": 35,
                                           "prop_size_pct": 10}
    _write(project, 'title = "T"\n[checks]\nlens_deg = 20.5\n[models]\ndriver = "gemini-omni-1.2-flash"\n')
    c = load_config(project)
    assert c.checks["lens_deg"] == 20.5 and c.checks["light_step_high"] == 8
    assert c.models["driver"] == "gemini-omni-1.2-flash"


@pytest.mark.parametrize("text, message", [
    ("[checks]\nlens = 3\n", r"\[checks\] has unknown key\(s\) 'lens'; the known keys are light_step_medium"),
    ('[checks]\nlens_deg = "35"\n', r"\[checks\] lens_deg = '35' is not valid"),
    ("[checks]\nprop_size_pct = 0\n", "prop_size_pct = 0 is not valid"),
    ("checks = 1\n", r"\[checks\] must be a table"),
])
def test_bad_checks_are_refused_by_name(project, text, message):
    _write(project, 'title = "T"\n' + text)
    with pytest.raises(ProjectError, match=message):
        load_config(project)
