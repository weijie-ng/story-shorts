"""What a film keeps out of git: the template, `doctor`, `migrate` and `init .` work from one list."""
import shutil
import subprocess

import pytest

from story_shorts import gitignore, migrate
from story_shorts.cli import main
from story_shorts.doctor import run_checks
from story_shorts.init import init_project

# what a film with a real person holds that must stay out, and what must still go in
KEPT_OUT = (".env", ".story-shorts/claims/a.json", ".story-shorts/faces/cache.json",
            "02_references/characters/sam/source/front.jpg", "02_references/characters/sam/source/IMG 1.HEIC",
            "02_references/characters/sam/source/old/side.png", "qc/faces/shot.json", "qc/clips/S01_T01.md",
            "qc/clips/crops/S01_T01_1.00s.png", "qc/groups/G01_R01.json", "qc/frames/fix/S01_s1.png",
            "qc/standins/sam_front.png", "qc/cuts/rough/person_sam.png", "qc/references/sam_compare.png",
            "qc/patch/S01_T01.png")
TAKEN = (".env.example", "02_references/characters/sam/character.md", "02_references/characters/sam/portrait.png",
         "02_references/approved.json", ".story-shorts/spend.jsonl", "qc/clay/S01.json", "qc/motion/S01.json",
         "qc/flaws.json", "qc/props/sheet.png",
         ".story-shorts/pictures.json")

needs_git = pytest.mark.skipif(not shutil.which("git"), reason="needs git")


@pytest.fixture(autouse=True)
def _own_git_config(tmp_path, monkeypatch):
    """This machine's global ignores must not answer for the film's."""
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))


def _git(where, *args):
    return subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          check=True, capture_output=True, text=True).stdout


def _put(root, *names):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("x", encoding="utf-8")


def _marks(root):
    return [c for c in run_checks(root) if c.warn and (".gitignore" in c.name or "git already" in c.name)]


def test_the_template_holds_exactly_the_one_list(tmp_path):
    init_project(tmp_path / "film", title="Blank")
    lines = (tmp_path / "film" / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert [l for l in lines if l and not l.startswith("#")] == list(gitignore.LINES)


@needs_git
def test_git_keeps_photos_and_likeness_checks_out_of_a_new_film(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    _git(root, "init", "-q")
    _put(root, *KEPT_OUT, *TAKEN)
    listed = set(_git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0"))
    assert not listed & set(KEPT_OUT)
    assert set(TAKEN) <= listed
    assert gitignore.missing(root) == [] and not _marks(root)


@pytest.mark.parametrize("git", ["no repository", "no git"])
def test_without_git_the_films_own_file_is_read(tmp_path, monkeypatch, git):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    if git == "no git":
        monkeypatch.setattr(gitignore, "_git", lambda *a, **k: None)
    assert gitignore.missing(root) == [] and gitignore.tracked(root) == []
    (root / ".gitignore").write_text("/.env\n.story-shorts/\n**/source/\nqc/*\n!qc/clay/\n", encoding="utf-8")
    assert gitignore.missing(root) == []
    (root / ".gitignore").write_text("# .env\nnode_modules/\nfaces\n", encoding="utf-8")
    assert gitignore.missing(root) == [l for l in gitignore.LINES if l not in (".story-shorts/faces/", "qc/faces/")]


def test_doctor_prints_the_lines_an_older_film_lacks(tmp_path, monkeypatch, capsys):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    (root / ".gitignore").write_text(".env\n.story-shorts/spend.lock\n", encoding="utf-8")
    monkeypatch.chdir(root)
    main(["doctor"])
    out = capsys.readouterr().out
    assert f".gitignore lacks {len(gitignore.LINES) - 2} line(s)" in out
    assert "\n    02_references/characters/*/source/\n" in out and "\n    .env\n" not in out
    (mark,) = _marks(root)
    assert mark.ok  # a mark, never a failure


@needs_git
def test_a_parents_gitignore_covers_a_film_in_a_subfolder(tmp_path):
    root = tmp_path / "repo" / "films" / "film"
    init_project(root, title="Blank")
    (root / ".gitignore").unlink()
    _git(tmp_path / "repo", "init", "-q")
    (tmp_path / "repo" / ".gitignore").write_text(".env\n.story-shorts/\nsource/\n", encoding="utf-8")
    assert gitignore.missing(root) == [l for l in gitignore.LIKENESS if l.startswith("qc/")]


@needs_git
def test_tracked_photos_are_named_with_the_command_that_untracks_them(tmp_path):
    root = tmp_path / "repo" / "my film"
    init_project(root, title="Blank")
    _git(tmp_path / "repo", "init", "-q")
    _put(root, "02_references/characters/sam/source/front.jpg", "qc/clips/S01_T01.md", ".env", "qc/clay/S01.json")
    _git(root, "add", "-f", ".")
    _git(root, "commit", "-qm", "all")
    assert gitignore.tracked(root) == [".env", "02_references/characters/sam/source", "qc/clips"]
    (mark,) = _marks(root)
    command = next(l.strip() for l in mark.name.splitlines() if l.strip().startswith("git rm"))
    assert command == 'git rm -r --cached -- ".env" "02_references/characters/sam/source" "qc/clips"'
    assert "Commits already made still hold them" in mark.name and "pushed" in mark.name
    _git(root, "rm", "-r", "-q", "--cached", "--", *gitignore.tracked(root))
    assert gitignore.tracked(root) == [] and (root / ".env").is_file()


@needs_git
def test_a_line_turned_round_on_purpose_is_left_alone(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    path = root / ".gitignore"
    path.write_text(path.read_text(encoding="utf-8").replace("\n02_references/characters/*/source/",
                                                            "\n!02_references/characters/*/source/"), encoding="utf-8")
    _git(root, "init", "-q")
    _put(root, "02_references/characters/sam/source/front.jpg")
    _git(root, "add", ".")
    assert gitignore.missing(root) == [] and gitignore.tracked(root) == []
    path.write_text(path.read_text(encoding="utf-8").replace("\n.env\n", "\n!.env\n"), encoding="utf-8")
    assert gitignore.missing(root) == [".env"]  # the key is never a choice


@pytest.mark.parametrize("before, newline", [
    (b"\xef\xbb\xbf.env\r\nmine \xc3\xa9\r\n", b"\r\n"), (b".env\ncaf\xe9", b"\n"), (b"", b"\n")])
def test_migrate_appends_the_lines_and_keeps_what_is_there(tmp_path, before, newline):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    path = root / ".gitignore"
    path.write_bytes(before)
    said = []
    migrate.run_migrate(root, dry_run=True, out=said.append)
    assert path.read_bytes() == before
    assert "  02_references/characters/*/source/" in said and said[-1].startswith("Nothing was changed")
    migrate.run_migrate(root, out=said.append)
    after = path.read_bytes()
    assert after.startswith(before) and after.endswith(b"qc/patch/" + newline)
    assert after[len(before):].count(b"\n") == after[len(before):].count(newline)
    assert gitignore.missing(root) == []
    migrate.run_migrate(root, out=said.append)
    assert path.read_bytes() == after


def test_on_the_current_folder_names_migrate_changes_only_the_gitignore(tmp_path):
    """`init .` among the user's own files: their paths that look like old folder names are theirs."""
    root = tmp_path / "work"
    _put(root, "tools.py", "notes.md")
    (root / "tools.py").write_text('open("settings/dev.json")\n', encoding="utf-8")
    (root / "notes.md").write_text("our 07_exports and 03_frames\n", encoding="utf-8")
    (root / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    init_project(root, title="Blank", adopt=True)
    files = lambda: {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    before, said = files(), []
    migrate.run_migrate(root, dry_run=True, out=said.append)
    assert files() == before
    migrate.run_migrate(root, out=said.append)
    after = files()
    assert set(after) == set(before) and [n for n in after if after[n] != before[n]] == [".gitignore"]
    assert any(line.startswith("Left as they are") and "tools.py" in line for line in said)


def test_migrate_makes_a_gitignore_where_there_is_none(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    (root / ".gitignore").unlink()
    migrate.run_migrate(root, out=lambda line: None)
    assert gitignore.missing(root) == []


def test_a_utf16_gitignore_is_said_and_not_added_to(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    before = ".env\r\n".encode("utf-16")
    (root / ".gitignore").write_bytes(before)
    said = []
    migrate.run_migrate(root, out=said.append)
    assert (root / ".gitignore").read_bytes() == before
    assert any("UTF-16" in line for line in said) and "UTF-16" in _marks(root)[0].name
