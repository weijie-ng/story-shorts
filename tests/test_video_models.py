import dataclasses

import pytest

from story_shorts import model_table, video_models as vm
from story_shorts.project import DEFAULT_MODELS, ProjectError, load_config


def _cfg(film, video=None, backend=None):
    cfg = load_config(film)
    if video:
        cfg = dataclasses.replace(cfg, models={**cfg.models, "video": video})
    if backend:
        cfg = dataclasses.replace(cfg, backend=backend)
    return cfg


def test_omni_record_keeps_todays_numbers():
    m = vm.OMNI
    assert (m.min_s, m.max_s, m.max_two_frames_s, m.max_images) == (3, 15, 10, 6)
    assert m.resolutions == ("360p", "720p")
    assert (m.test_res, m.keeper_res) == ("360p", "720p")
    assert m.frames_with_refs is True and m.set_ref_refusal and not m.long_wait
    assert m.price_slug == ""


def test_happywan_record():
    m = vm.HAPPYWAN
    assert (m.min_s, m.max_s, m.max_two_frames_s, m.max_images) == (2, 45, 45, 50)
    assert m.resolutions == ("480p", "720p")
    assert (m.test_res, m.keeper_res) == ("480p", "720p")
    assert m.frames_with_refs is False and m.set_ref_refusal and m.long_wait
    assert m.max_prompt_chars == 25000


def test_the_backend_comes_from_the_record_not_the_name():
    assert vm.video_model("alibaba/happywan").backend == "openrouter-video"
    assert vm.video_model("gemini-omni-1.2-flash").backend == "gemini-omni"
    assert vm.video_model("gemini-omni-9").backend == "gemini-omni"  # no record: read as Omni


def test_roles_say_which_model_restyles():
    assert vm.restyles("gemini-omni-1.2-flash") and vm.restyles("gemini-omni-9")
    assert not vm.restyles("alibaba/happywan")


def test_video_model_by_name():
    assert vm.video_model("gemini-omni-1.2-flash") is vm.OMNI
    assert vm.video_model("alibaba/happywan").price_slug == "happywan_"
    assert vm.video_model("alibaba/happywan-prime").price_slug == "happywan_prime_"
    assert vm.video_model("alibaba/happywan").family == "HappyWan"
    with pytest.raises(ProjectError, match="use one of 'gemini-omni-1.2-flash', 'alibaba/happywan'"):
        vm.video_model("alibaba/other")


def test_blender_route_is_omni_on_a_happywan_film(film):
    cfg = _cfg(film, "alibaba/happywan")
    assert vm.video_model_for(cfg, "blender") is vm.OMNI
    assert vm.video_model_for(cfg, "frames").family == "HappyWan"
    assert vm.video_model_for(_cfg(film), "frames") is vm.OMNI


def test_gflow_with_happywan_raises(film):
    cfg = _cfg(film, "alibaba/happywan", backend="gflow")
    with pytest.raises(ProjectError, match='backend = "gflow" runs Omni only'):
        vm.video_model_for(cfg, "frames")
    assert vm.video_model_for(cfg, "blender") is vm.OMNI


def _second_restyler(monkeypatch):
    """A test-only record with the restyle role and its own limits, prices and backend id; returns its name."""
    rec = dataclasses.replace(model_table.OMNI, family="Zed", min_s=5, max_s=8, max_images=2, resolutions=("540p", "1080p"),
                              test_res="540p", keeper_res="1080p", price_slug="zed_", label="Zed",
                              prices={"540p": 0.5, "1080p": 1.0}, edit_prices={"540p": 0.7, "1080p": 1.4})
    monkeypatch.setitem(model_table.VIDEO_MODELS, "acme/zed", rec)
    return "acme/zed"


def test_restyle_model_falls_back_to_the_first_record_with_the_role(film):
    assert vm.restyle_model(_cfg(film)) == DEFAULT_MODELS["video"]
    assert vm.restyle_model(_cfg(film, "gemini-omni-9")) == "gemini-omni-9"
    assert vm.restyle_model(_cfg(film, "alibaba/happywan")) == DEFAULT_MODELS["video"]
    assert vm.restyle_record(_cfg(film, "alibaba/happywan")) is vm.OMNI


def test_a_film_on_a_second_restyle_model_restyles_on_it(film, monkeypatch):
    name = _second_restyler(monkeypatch)
    cfg = _cfg(film, name)
    assert vm.restyle_model(cfg) == name and vm.restyle_cfg(cfg) is cfg
    assert vm.restyle_record(cfg).family == "Zed"
    assert vm.video_model_for(cfg, "blender") is model_table.VIDEO_MODELS[name]


def test_restyle_cfg_is_the_same_object_on_a_film_whose_model_restyles(film):
    cfg = _cfg(film)
    assert vm.restyle_cfg(cfg) is cfg
    hw = _cfg(film, "alibaba/happywan")
    assert vm.restyle_cfg(hw).models["video"] == DEFAULT_MODELS["video"]
    assert hw.models["video"] == "alibaba/happywan"


def test_every_record_declares_a_role_and_every_route_has_a_model_that_serves_it():
    for name, rec in model_table.VIDEO_MODELS.items():
        assert rec.roles and set(rec.roles) <= set(vm.ROLES), name
    from story_shorts import prompts

    assert set(vm.ROUTE_ROLE) == set(prompts.ROUTES)
    for route, role in vm.ROUTE_ROLE.items():
        assert any(role in rec.roles for rec in model_table.VIDEO_MODELS.values()), route


def test_a_record_that_edits_prices_every_resolution_it_lists():
    for name, rec in model_table.VIDEO_MODELS.items():
        if rec.roles & {"restyle", "driver"}:
            assert set(rec.edit_prices) == set(rec.resolutions), name
        else:
            assert not rec.edit_prices, name


def test_unknown_openrouter_model_error_lists_the_known_ones():
    with pytest.raises(ProjectError) as e:
        vm.video_model("acme/other")
    assert all(repr(name) in str(e.value) for name in model_table.VIDEO_MODELS)


def test_every_openrouter_model_has_a_price_key_in_the_defaults():
    from story_shorts.project import DEFAULT_PRICES
    for record in model_table.VIDEO_MODELS.values():
        for res in record.resolutions:
            assert f"video_{record.price_slug}{res}_per_s" in DEFAULT_PRICES


def test_probe_size_follows_the_resolution():
    from story_shorts.doctor import _probe_size
    assert _probe_size("9:16", "480p") == (480, 854)
    assert _probe_size("16:9", "720p") == (1280, 720)


def test_happywan_record_can_cut_omni_cannot():
    assert vm.HAPPYWAN.cuts_in_take is True and vm.OMNI.cuts_in_take is False
    assert (vm.HAPPYWAN.group_max_shots, vm.HAPPYWAN.group_min_shot_s) == (vm.PROVISIONAL_GROUP_SHOTS, vm.PROVISIONAL_GROUP_MIN_SHOT_S)
    assert vm.OMNI.group_max_shots == 0
    assert (vm.HAPPYWAN.cut_tol_s, vm.HAPPYWAN.cut_search_s) == (0.5, 1.0)


def test_new_fields_have_safe_defaults():
    m = vm.VideoModel("X", 1, 2, 2, 3, ("a",), "a", "a", True, "", False, None, "", "")
    assert m.cuts_in_take is False and m.group_max_shots == 0 and m.group_max_s == 0


def test_prime_inherits_group_fields():
    prime = model_table.VIDEO_MODELS["alibaba/happywan-prime"]
    assert prime.cuts_in_take and prime.group_max_shots == vm.PROVISIONAL_GROUP_SHOTS
    assert prime.price_slug == "happywan_prime_"


def test_every_video_model_declares_whether_the_request_sets_sound():
    assert vm.HAPPYWAN.sets_audio is True and vm.OMNI.sets_audio is False
    assert all(isinstance(m.sets_audio, bool) for m in model_table.VIDEO_MODELS.values())
    assert all(m.sets_audio for m in model_table.VIDEO_MODELS.values() if m.backend == "openrouter-video")  # generate_audio is sent for every OpenRouter model
