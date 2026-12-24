import json
import pytest

from story_shorts.cli import main
from story_shorts.init import init_project
from story_shorts.project import ProjectError, find_root, load_config


def test_init_writes_project_only(tmp_path):
    init_project(tmp_path / "film", title="The Lantern")
    f = tmp_path / "film"
    for p in ["story-shorts.toml", "production.md", "CLAUDE.md", ".env.example", ".gitignore",
              "03_blender/standins", "03_blender/locations", "03_blender/shots", "02_references/locations", "06_generations",
              "qc/standins", "qc/clips", "qc/groups", "qc/cuts"]:
        assert (f / p).exists(), p
    for p in [".claude", ".agents", ".opencode", ".codex", "AGENTS.md", ".story-shorts/manifest.json"]:
        assert not (f / p).exists(), p
    assert "@AGENTS.md" not in (f / "CLAUDE.md").read_text(encoding="utf-8")
    assert not list(f.rglob(".gitkeep"))
    assert not list(f.rglob("dot.*"))


def test_shots_template_has_groups_and_the_folder_map_names_them(tmp_path):
    init_project(tmp_path / "film", title="The Lantern")
    f = tmp_path / "film"
    spec = json.loads((f / "05_prompts/shots.json").read_text(encoding="utf-8"))
    assert spec["groups"] == {} and spec["shots"] == []
    claude = (f / "CLAUDE.md").read_text(encoding="utf-8")
    for need in ("G01.md", "_groups/", "groups/"):
        assert need in claude, need
    assert "G01.md" in (f / "05_prompts/prompt-template.md").read_text(encoding="utf-8")


def test_title_substituted(tmp_path):
    init_project(tmp_path / "film", title="The Lantern")
    cfg = load_config(tmp_path / "film")
    assert cfg.title == "The Lantern" and cfg.slug == "the-lantern"
    assert "The Lantern" in (tmp_path / "film/production.md").read_text(encoding="utf-8")
    assert "{{" not in (tmp_path / "film/story-shorts.toml").read_text(encoding="utf-8")


def test_title_defaults_to_folder_name(tmp_path):
    init_project(tmp_path / "Night Owl")
    assert load_config(tmp_path / "Night Owl").title == "Night Owl"


def test_refuses_existing_project(tmp_path):
    init_project(tmp_path / "film")
    with pytest.raises(ProjectError, match="already a story-shorts project"):
        init_project(tmp_path / "film")


def test_refuses_non_empty_dir(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "stray.txt").write_text("hi")
    with pytest.raises(ProjectError, match="not empty"):
        init_project(tmp_path / "x")


def test_init_path_with_space_and_unicode(tmp_path):
    target = tmp_path / "My Films" / "ショート"
    init_project(target)
    assert find_root(target / "qc" / "clips") == target.resolve()


def test_cli_init(tmp_path, capsys):
    target = tmp_path / "cli film"
    assert main(["init", str(target), "--title", "CLI"]) == 0
    assert (target / "story-shorts.toml").exists()
    assert not (target / ".claude").exists()
    assert main(["init", str(target)]) == 2
    assert "already a story-shorts project" in capsys.readouterr().err
    with pytest.raises(SystemExit):  # --harness is gone
        main(["init", str(tmp_path / "z"), "--harness", "claude"])


def test_film_fixture(film):
    assert (film / ".env").exists() and load_config(film).title == "Test Film"


def test_title_with_quote_and_backslash_round_trips(tmp_path):
    title = 'My "Film" \\ Two'
    init_project(tmp_path / "film", title=title)
    assert load_config(tmp_path / "film").title == title
    assert title in (tmp_path / "film/production.md").read_text(encoding="utf-8")


def test_title_newline_becomes_space(tmp_path):
    init_project(tmp_path / "film", title='Line "one"\nline two')
    assert load_config(tmp_path / "film").title == 'Line "one" line two'
    assert "\nline two" not in (tmp_path / "film/production.md").read_text(encoding="utf-8")


# --- `init .` sets up a folder that already holds files (#4) ---

def _used_folder(tmp_path, monkeypatch):
    f = tmp_path / "work"
    (f / "raw").mkdir(parents=True)
    (f / "raw" / "art.png").write_bytes(b"\x89PNG\x00\xff")
    (f / ".env").write_bytes(b"GEMINI_API_KEY=abc\r\n")
    (f / "notes.txt").write_text("mine", encoding="utf-8")
    monkeypatch.chdir(f)
    return f


def test_init_dot_adds_the_template_and_keeps_every_file(tmp_path, monkeypatch, capsys):
    f = _used_folder(tmp_path, monkeypatch)
    (f / "CLAUDE.md").write_text("my own notes\n", encoding="utf-8")
    assert main(["init", ".", "--title", "Mine"]) == 0
    out = capsys.readouterr().out
    assert (f / "story-shorts.toml").exists() and (f / "05_prompts/shots.json").exists()
    assert (f / "raw" / "art.png").read_bytes() == b"\x89PNG\x00\xff"
    assert (f / ".env").read_bytes() == b"GEMINI_API_KEY=abc\r\n"
    assert (f / "notes.txt").read_text(encoding="utf-8") == "mine"
    assert (f / "CLAUDE.md").read_text(encoding="utf-8") == "my own notes\n"
    assert "skip  CLAUDE.md" in out and "skip  notes.txt" not in out
    assert load_config(f).title == "Mine"


def test_init_dot_title_defaults_to_the_folder_name(tmp_path, monkeypatch):
    f = _used_folder(tmp_path, monkeypatch)
    assert main(["init", "."]) == 0
    assert load_config(f).title == "work"


def test_init_dot_refuses_a_folder_that_is_already_a_project(tmp_path, monkeypatch, capsys):
    f = _used_folder(tmp_path, monkeypatch)
    (f / "story-shorts.toml").write_text('title = "Old"\n', encoding="utf-8")
    assert main(["init", "."]) == 2
    assert "already a story-shorts project" in capsys.readouterr().err
    assert (f / "story-shorts.toml").read_text(encoding="utf-8") == 'title = "Old"\n'
    assert not (f / "05_prompts").exists()


def test_init_dot_on_an_empty_folder_works_like_init(tmp_path, monkeypatch, capsys):
    f = tmp_path / "empty"
    f.mkdir()
    monkeypatch.chdir(f)
    assert main(["init", "."]) == 0
    assert "left 0" in capsys.readouterr().out and (f / "story-shorts.toml").exists()


def test_another_non_empty_target_is_still_refused_with_a_hint(tmp_path, monkeypatch, capsys):
    _used_folder(tmp_path, monkeypatch)
    monkeypatch.chdir(tmp_path)
    assert main(["init", "work"]) == 2
    err = capsys.readouterr().err
    assert "not empty" in err and "cd into it and run `story-shorts init .`" in err
    assert not (tmp_path / "work" / "story-shorts.toml").exists()
    with pytest.raises(ProjectError, match="not empty"):  # also through the function, as before
        init_project(tmp_path / "work")


def test_init_dot_says_when_gitignore_leaves_env_unignored(tmp_path, monkeypatch, capsys):
    f = _used_folder(tmp_path, monkeypatch)
    (f / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    assert main(["init", "."]) == 0
    assert "does not ignore .env" in capsys.readouterr().out
    assert (f / ".gitignore").read_text(encoding="utf-8") == "node_modules/\n"


@pytest.mark.parametrize("rules", [".env\n", "/.env\n", ".env*\n", "# keys\n*.env\n"])
def test_init_dot_is_quiet_when_gitignore_already_ignores_env(tmp_path, monkeypatch, capsys, rules):
    f = _used_folder(tmp_path, monkeypatch)
    (f / ".gitignore").write_text(rules, encoding="utf-8")
    assert main(["init", "."]) == 0
    assert "does not ignore" not in capsys.readouterr().out


def test_init_dot_writes_its_own_gitignore_when_there_is_none(tmp_path, monkeypatch, capsys):
    f = _used_folder(tmp_path, monkeypatch)
    assert main(["init", "."]) == 0
    assert ".env" in (f / ".gitignore").read_text(encoding="utf-8")
    assert "does not ignore" not in capsys.readouterr().out


def test_init_dot_says_when_claude_md_was_kept_and_so_the_folder_map_is_missing(tmp_path, monkeypatch, capsys):
    f = _used_folder(tmp_path, monkeypatch)
    (f / "CLAUDE.md").write_text("my own notes\n", encoding="utf-8")
    assert main(["init", "."]) == 0
    out = capsys.readouterr().out
    assert "folder map was not written" in out and "templates/project/CLAUDE.md" in out
    assert (f / "CLAUDE.md").read_text(encoding="utf-8") == "my own notes\n"


def test_init_dot_does_not_mention_the_folder_map_when_it_wrote_claude_md(tmp_path, monkeypatch, capsys):
    _used_folder(tmp_path, monkeypatch)
    assert main(["init", "."]) == 0
    assert "folder map was not written" not in capsys.readouterr().out


def test_init_dot_names_a_file_that_clashes_with_a_template_folder(tmp_path, monkeypatch, capsys):
    f = _used_folder(tmp_path, monkeypatch)
    (f / "qc").write_text("a file, not a folder", encoding="utf-8")
    assert main(["init", "."]) == 2
    assert "qc" in capsys.readouterr().err
    assert (f / "qc").read_text(encoding="utf-8") == "a file, not a folder"


def test_init_copies_the_colour_script_template(tmp_path):
    init_project(tmp_path / "film")
    text = (tmp_path / "film/02_references/style/_template/colour-script.md").read_text(encoding="utf-8")
    assert "## Plan" in text and "## Keys" in text and "| From | Key | Move | Reason |" in text


def test_the_films_gitignore_keeps_this_machines_job_and_lock_files_out(tmp_path):
    init_project(tmp_path / "film", title="The Lantern")
    ignored = (tmp_path / "film" / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert {".story-shorts/claims/", ".story-shorts/locks/"} <= set(ignored)
