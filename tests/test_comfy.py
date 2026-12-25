import shutil
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from fakes_comfy import FILM, QWEN, FakeComfy, use
from story_shorts import comfy, doctor
from story_shorts.cli import main
from story_shorts.project import ProjectError


def test_a_film_without_the_key_asks_the_default_address(film, monkeypatch):
    monkeypatch.setattr(comfy, "DEFAULT_URL", "http://127.0.0.1:8188")
    assert comfy.url_for(film) == "http://127.0.0.1:8188"
    assert comfy.url_for(None) == "http://127.0.0.1:8188"


def test_the_film_names_its_comfyui_or_turns_it_off(film):
    use(film, "http://127.0.0.1:9999/")
    assert comfy.url_for(film) == "http://127.0.0.1:9999"
    toml = film / "story-shorts.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("http://127.0.0.1:9999/", "off"), encoding="utf-8")
    assert comfy.url_for(film) is None


@pytest.mark.parametrize("line, message", [('comfy_url = "127.0.0.1:8188"', "is not valid"),
                                           ('comfy_path = "x"', "unknown key")])
def test_a_bad_local_setting_is_named(project, line, message):
    (project / "story-shorts.toml").write_text(f'title = "T"\n[local]\n{line}\n', encoding="utf-8")
    with pytest.raises(ProjectError, match=message):
        comfy.url_for(project)


def test_a_model_kept_in_a_subfolder_is_found_and_named_as_the_server_names_it():
    for combo_form in (False, True):
        with FakeComfy(subfolder="edit\\", combo_form=combo_form) as fake:
            graph = comfy.graph("qwen_edit")
            assert comfy.Comfy(fake.url).missing(graph) == []
            assert graph["1"]["inputs"]["unet_name"] == "edit\\" + QWEN


def test_every_node_of_a_graph_has_a_title():
    for name in comfy.FEATURES:
        assert all(node["_meta"]["title"] for node in comfy.graph(name).values())


def _lines(film):
    return [c for c in doctor.run_checks(film) if c.name.startswith(("local fixes", "  "))]


def test_doctor_without_comfyui_says_the_local_fixes_are_unavailable_and_passes_as_before(film):
    lines = _lines(film)
    assert [c.ok for c in lines] == [True]
    assert "local fixes (optional): unavailable" in lines[0].name and "every other command work" in lines[0].name
    use(film, "http://127.0.0.1:1")  # nothing listens there
    lines = _lines(film)
    assert lines[0].ok and "no ComfyUI answers at http://127.0.0.1:1" in lines[0].name


def test_doctor_names_the_gpu_and_what_each_feature_lacks(film):
    with FakeComfy(lacks={FILM, "QwenImage21Cache"}) as fake:
        use(film, fake.url)
        names = [c.name for c in _lines(film)]
    assert "Test GPU, 16.0 GB VRAM" in names[0]
    assert "masked frame edit (fix-frame): unavailable, ComfyUI lacks node QwenImage21Cache" in names[1]
    slow = "slow motion (an edit's speed below 1): unavailable, ComfyUI lacks model frame_interpolation/"
    assert slow + FILM in names[2]
    with FakeComfy() as fake:
        toml = film / "story-shorts.toml"
        toml.write_text('title = "T"\n[local]\ncomfy_url = "%s"\n' % fake.url, encoding="utf-8")
        names = [c.name for c in _lines(film)]
    assert [n.rsplit(": ", 1)[1] for n in names[1:]] == ["ready"] * 3 and "sound effects (sfx)" in names[3]


def test_doctor_does_not_wait_long_for_a_comfyui_that_stalls_after_its_first_answer(film, monkeypatch):
    monkeypatch.setattr(comfy, "PROBE_S", 0.5)
    with FakeComfy(stall=3) as fake:
        use(film, fake.url)
        lines = _lines(film)
    assert [c.ok for c in lines] == [True] and "did not answer /object_info/" in lines[0].name


def test_an_open_port_that_is_not_comfyui_is_not_one(film):
    with FakeComfy() as fake:
        use(film, fake.url + "/other")  # answers 404
        assert "no ComfyUI answers" in _lines(film)[0].name


def test_doctors_exit_code_does_not_depend_on_comfyui(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    monkeypatch.setattr(shutil, "which", lambda n: "/x/" + n)
    without = main(["doctor"])
    with FakeComfy(lacks={FILM}) as fake:
        use(film, fake.url)
        assert main(["doctor"]) == without
    assert "local fixes (optional)" in capsys.readouterr().out


def test_other_commands_never_ask_comfyui(film, monkeypatch):
    monkeypatch.chdir(film)
    with FakeComfy() as fake:
        use(film, fake.url)
        main(["status"])
        assert fake.requests == []


class _Server6(ThreadingHTTPServer):
    address_family = socket.AF_INET6


def _serve(cls, host, port, seen):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append((host, self.headers["Host"]))
            body = b'{"devices": []}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = cls((host, port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_localhost_is_asked_at_127_0_0_1():
    seen = []
    server = _serve(ThreadingHTTPServer, "127.0.0.1", 0, seen)
    try:
        port = server.server_address[1]
        client = comfy.Comfy(f"http://localhost:{port}")
        client.stats(), client.stats()
        assert seen == [("127.0.0.1", f"127.0.0.1:{port}")] * 2 and client.url == f"http://localhost:{port}"
    finally:
        server.shutdown(), server.server_close()


@pytest.mark.skipif(not socket.has_ipv6, reason="no IPv6")
def test_localhost_falls_back_when_only_ipv6_answers():
    seen = []
    try:
        server = _serve(_Server6, "::1", 0, seen)
    except OSError:
        pytest.skip("no IPv6 loopback")
    try:
        comfy.Comfy(f"http://localhost:{server.server_address[1]}").stats()
        assert seen == [("::1", f"[::1]:{server.server_address[1]}")]
    finally:
        server.shutdown(), server.server_close()
