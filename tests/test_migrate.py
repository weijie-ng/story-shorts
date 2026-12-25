"""`story-shorts migrate`, the refusal of a film on the 0.2 folder names, and the folder constants (#4).

A 0.2 film is made here the way a user would have it: a fresh film, approved, then its folders renamed back and its
files' paths changed back. This file and the migration module are the only places that name the old folders."""
import hashlib
import json
import os
import re
import shutil
import stat
from pathlib import Path

import pytest
from PIL import Image

from cast import write_cast
from story_shorts import approvals, clay, folders, migrate
from story_shorts.approvals import FRAMES, approve, frame_review, frame_states
from story_shorts.cli import main
from story_shorts.init import init_project
from story_shorts.project import ProjectError, find_root

OLD = {"04_frames": "03_frames", "05_prompts": "04_prompts", "06_generations": "05_generations",
       "07_edit": "06_edit", "08_exports": "07_exports", "02_references/locations": "02_references/settings",
       "03_blender/locations": "03_blender/sets"}
MIRA_MD = "02_references/characters/mira/character.md"


def _age_text(text: str) -> str:
    """A 0.3 file as 0.2 wrote it."""
    for new, old in OLD.items():
        text = text.replace(new, old)
        text = text.replace(new.replace("/", "\\\\"), old.replace("/", "\\\\"))
    return text.replace('"locations/', '"settings/')


def _age(film: Path) -> None:
    """Rename the folders back to the 0.2 names and write the old names into every text file."""
    for new, old in OLD.items():
        (film / new).rename(film / old)
    for p in film.rglob("*"):
        if p.is_file() and p.suffix in (".json", ".md", ".txt", ".py") and ".story-shorts" not in p.parts:
            p.write_bytes(_age_text(p.read_bytes().decode("utf-8")).encode("utf-8"))


def _snapshot(root: Path) -> dict:
    """{relative path: sha256} of every file and the folders (as None), to see that nothing changed."""
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
            for p in sorted(root.rglob("*"))}


@pytest.fixture
def old_film(film):
    """A film with approved frames and approved clay, a location image, scripts and notes, on the 0.2 names."""
    write_cast(film, {"S04": ["mira"]})
    loc = film / "02_references" / "locations" / "glade"
    loc.mkdir(parents=True)
    Image.new("RGB", (30, 30), (3, 3, 3)).save(loc / "view.png")
    Image.new("RGB", (90, 160), (5, 6, 7)).save(film / "04_frames" / "S04_start.png")
    (film / FRAMES).write_text(json.dumps({"jobs": [
        {"id": "S04_start", "out": "04_frames/S04_start.png", "prompt": "mira in the glade",
         "refs": ["02_references/locations/glade/view.png"]}]}), encoding="utf-8")
    approve(film, "S04_start")
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": [
        {"id": "S04", "characters": ["mira"], "attach": ["locations/glade/view", "characters/mira/portrait"]}]}),
        encoding="utf-8")
    (film / "05_prompts" / "S04.md").write_text(
        "# S04 · 4s\n\n**Frames:** start `04_frames/S04_start.png`\n**Attach:** `02_references/locations/glade/view.png`\n",
        encoding="utf-8")
    blend = clay.clay_paths(film, "S04")
    blend.dir.mkdir(parents=True, exist_ok=True)
    blend.blend.write_bytes(b"blend S04")
    blend.mp4.write_bytes(b"clay S04")
    blend.json.write_text(json.dumps({"shot": "S04", "sha256": hashlib.sha256(b"clay S04").hexdigest()}), encoding="utf-8")
    approve(film, "S04:clay")
    # files in places the rewrite must treat with care
    (film / "tools").mkdir()
    (film / "tools" / "build.py").write_text(
        'import os\nPLAN = os.path.join(ROOT, "02_references", "locations", LOC, "floor-plan.json")\n'
        'OUT = Path(ROOT) / "03_blender" / "locations" / f"{LOC}.blend"\nVIEWS = ROOT / "04_frames"\n', encoding="utf-8")
    (film / "01_story" / "sentence.txt").write_text("The settings are warm and the sets are small.\n", encoding="utf-8")
    (film / "notes.md").write_bytes("﻿# Notes\r\nsee 04_frames/a.png and 08_exports\\x.mp4\r\nthe settings of the sets\r\n"
                                    .encode("utf-8"))
    (film / "06_generations" / "S04_T01_360p.mp4").write_bytes(b"04_frames/ in a video")
    _age(film)
    # what the rewrite must not touch is written after the ageing, with the old names in it
    (film / "latin.txt").write_bytes("caf\xe9 in 03_frames/a.png\n".encode("latin-1"))  # not UTF-8
    (film / "raw" / "notes.txt").write_text("from 03_frames/ and 02_references/settings/\n", encoding="utf-8")
    (film / ".git").mkdir()
    (film / ".git" / "note.md").write_text("03_frames/\n", encoding="utf-8")
    (film / ".story-shorts").mkdir(exist_ok=True)
    (film / ".story-shorts" / "spend.jsonl").write_text('{"out": "03_frames/S04_start.png", "usd": 0.13}\n',
                                                         encoding="utf-8")
    (film / ".env").write_text("GEMINI_API_KEY=k  # 03_frames\n", encoding="utf-8")
    return film


def _state(film):
    return {"clay": clay.clay_state(film, "S04"), "review": clay.review_clay(film) + approvals.frame_review(film),
            "frames": approvals.frame_states(film)}


# ---------------------------------------------------------------- migrate

def test_a_migrated_film_has_the_new_names_and_its_paths_rewritten(old_film, capsys):
    migrate.run_migrate(old_film)
    for new, old in OLD.items():
        assert (old_film / new).is_dir() and not (old_film / old).exists(), new
    frames = (old_film / FRAMES).read_text(encoding="utf-8")
    assert "03_frames" not in frames and "02_references/settings" not in frames
    assert json.loads((old_film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))["shots"][0]["attach"][0] \
        == "locations/glade/view"
    assert "`04_frames/S04_start.png`" in (old_film / "05_prompts" / "S04.md").read_text(encoding="utf-8")
    assert (old_film / "tools" / "build.py").read_text(encoding="utf-8") == (
        'import os\nPLAN = os.path.join(ROOT, "02_references", "locations", LOC, "floor-plan.json")\n'
        'OUT = Path(ROOT) / "03_blender" / "locations" / f"{LOC}.blend"\nVIEWS = ROOT / "04_frames"\n')
    out = capsys.readouterr().out
    assert "03_frames -> 04_frames" in out and "02_references/settings -> 02_references/locations" in out
    assert "Find Missing Files" in out and "story-shorts status" in out


def test_approvals_survive_the_migration(old_film):
    """The keys of the approval records are paths: they are rewritten with the files, so every hash still matches."""
    migrate.run_migrate(old_film)
    assert clay.clay_state(old_film, "S04") == "approved"
    assert clay.review_clay(old_film) == [] and frame_review(old_film) == []
    assert frame_states(old_film) == ([], [])
    data = json.loads((old_film / FRAMES).read_text(encoding="utf-8"))
    assert "02_references/locations/glade/view.png" in data["jobs"][0]["inputs"]
    record = json.loads(clay.clay_paths(old_film, "S04").json.read_text(encoding="utf-8"))["inputs"]
    assert "03_blender/shots/S04/S04.blend" in record and f"{MIRA_MD}#Moving" in record


def test_it_leaves_alone_what_it_must(old_film):
    notes = (old_film / "notes.md").read_bytes()
    spend = (old_film / ".story-shorts" / "spend.jsonl").read_bytes()
    env, latin = (old_film / ".env").read_bytes(), (old_film / "latin.txt").read_bytes()
    raw, git = (old_film / "raw" / "notes.txt").read_bytes(), (old_film / ".git" / "note.md").read_bytes()
    video = (old_film / "05_generations" / "S04_T01_360p.mp4").read_bytes()
    migrate.run_migrate(old_film)
    assert (old_film / ".story-shorts" / "spend.jsonl").read_bytes() == spend  # the log stays as it was written
    assert (old_film / ".env").read_bytes() == env
    assert (old_film / "latin.txt").read_bytes() == latin  # not valid UTF-8: skipped
    assert (old_film / "raw" / "notes.txt").read_bytes() == raw
    assert (old_film / ".git" / "note.md").read_bytes() == git
    assert (old_film / "06_generations" / "S04_T01_360p.mp4").read_bytes() == video  # never read, only moved
    sentence = (old_film / "01_story" / "sentence.txt").read_text(encoding="utf-8")
    assert sentence == "The settings are warm and the sets are small.\n"
    now = (old_film / "notes.md").read_bytes()  # the BOM and the CRLF line endings stay
    assert now == notes.replace(b"03_frames", b"04_frames").replace(b"06_edit", b"07_edit") \
        .replace(b"07_exports", b"08_exports")
    assert now.startswith(b"\xef\xbb\xbf") and now.count(b"\r\n") == 3
    assert b"the settings of the sets" in now  # a bare word in a sentence


def test_a_doubled_backslash_in_json_is_kept_and_the_folder_renamed():
    text = '{"a": "02_references\\\\settings\\\\x.png", "b": "07_exports\\\\y.mp4"}'
    assert migrate.rewrite_text(text, ".json") == '{"a": "02_references\\\\locations\\\\x.png", "b": "08_exports\\\\y.mp4"}'


def test_the_dry_run_lists_everything_and_changes_nothing(old_film, capsys):
    before = _snapshot(old_film)
    renamed, files = migrate.run_migrate(old_film, dry_run=True)
    assert _snapshot(old_film) == before
    out = capsys.readouterr().out
    assert len(renamed) == 7 and "Folders to rename (7):" in out
    for new, old in OLD.items():
        assert f"{old} -> {new}" in out
    assert "Nothing was changed" in out
    names = {p.relative_to(old_film).as_posix() for p in files}
    assert {"03_frames/frames.json", "04_prompts/shots.json", "04_prompts/S04.md", "tools/build.py", "notes.md"} <= names
    assert "  03_frames/frames.json" in out and "  04_prompts/S04.md" in out  # as they are called on disk now
    assert "  04_frames/frames.json" not in out and "  05_prompts/S04.md" not in out
    assert not any(n.startswith((".story-shorts", ".git", "raw/")) or n in ("latin.txt", ".env") for n in names)


def test_a_second_run_changes_nothing(old_film, capsys):
    migrate.run_migrate(old_film)
    after_first = _snapshot(old_film)
    capsys.readouterr()
    renamed, files = migrate.run_migrate(old_film)
    assert renamed == [] and files == [] and _snapshot(old_film) == after_first
    out = capsys.readouterr().out
    assert "No folder to rename." in out and "Find Missing Files" not in out


def test_both_folders_of_a_pair_stops_before_any_change(old_film):
    (old_film / "04_frames").mkdir()
    before = _snapshot(old_film)
    with pytest.raises(ProjectError, match=r"03_frames and 04_frames.*Nothing was changed"):
        migrate.run_migrate(old_film)
    assert _snapshot(old_film) == before
    with pytest.raises(ProjectError, match="03_frames and 04_frames"):
        migrate.run_migrate(old_film, dry_run=True)


def test_a_rename_that_fails_says_what_is_done_and_the_next_run_finishes(old_film, monkeypatch):
    real = Path.rename

    def locked(self, target):
        if self.name == "05_generations":
            raise PermissionError("in use by another program")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", locked)
    with pytest.raises(ProjectError) as e:
        migrate.run_migrate(old_film)
    msg = str(e.value)
    assert "could not rename 05_generations to 06_generations" in msg and "in use by another program" in msg
    assert "Renamed: 03_frames -> 04_frames, 04_prompts -> 05_prompts." in msg
    assert "Still to do: 05_generations -> 06_generations, 06_edit -> 07_edit" in msg and "run `story-shorts migrate`" in msg
    assert (old_film / "05_generations").is_dir() and (old_film / "04_frames").is_dir()
    assert "03_frames" in (old_film / "04_frames" / "frames.json").read_text(encoding="utf-8")  # no rewrite yet
    monkeypatch.setattr(Path, "rename", real)
    migrate.run_migrate(old_film)
    assert migrate.old_layout(old_film) == [] and (old_film / "06_generations").is_dir()
    assert _state(old_film)["clay"] == "approved"


def _lock_file(monkeypatch, name, times):
    """os.replace in the migration fails `times` times for the file `name`, as a locked file does on Windows."""
    real, calls = os.replace, []

    def replace(src, dst):
        if Path(dst).name == name and len(calls) < times:
            calls.append(dst)
            raise PermissionError(13, "in use by another program")
        return real(src, dst)

    monkeypatch.setattr(migrate.os, "replace", replace)
    monkeypatch.setattr(migrate.time, "sleep", lambda s: None)
    return calls


def test_a_locked_file_is_retried_and_the_migration_finishes(old_film, monkeypatch):
    calls = _lock_file(monkeypatch, "shots.json", 2)
    migrate.run_migrate(old_film)
    assert len(calls) == 2 and not migrate.unfinished(old_film) and migrate.layout_problem(old_film) == ""
    assert "04_prompts" not in (old_film / "05_prompts" / "shots.json").read_text(encoding="utf-8")


def test_a_file_that_stays_locked_stops_commands_until_migrate_has_run_again(old_film, monkeypatch, capsys):
    _lock_file(monkeypatch, "shots.json", 99)
    with pytest.raises(ProjectError) as e:
        migrate.run_migrate(old_film)
    msg = str(e.value)
    assert "could not rewrite 05_prompts/shots.json" in msg and "run `story-shorts migrate` again" in msg
    assert "Renamed: 03_frames -> 04_frames" in msg
    assert not list(old_film.rglob("*.migrate-tmp"))
    assert migrate.old_layout(old_film) == [] and migrate.unfinished(old_film)
    with pytest.raises(ProjectError, match="stopped before it had rewritten every file"):
        find_root(old_film)
    monkeypatch.chdir(old_film)
    assert main(["status"]) == 0 and "run `story-shorts migrate` again" in capsys.readouterr().out
    assert main(["doctor"]) in (0, 1) and "stopped before it had rewritten" in capsys.readouterr().out
    monkeypatch.undo()
    migrate.run_migrate(old_film)
    assert not migrate.unfinished(old_film) and find_root(old_film) == old_film.resolve()
    assert "04_prompts" not in (old_film / "05_prompts" / "shots.json").read_text(encoding="utf-8")


def test_migrate_from_inside_an_old_folder_changes_nothing_and_says_where_to_run_it(old_film, monkeypatch):
    monkeypatch.chdir(old_film / "04_prompts")
    lines = []
    with pytest.raises(ProjectError, match="from the film folder"):
        migrate.run_migrate(old_film, out=lines.append)
    assert (old_film / "03_frames").is_dir() and not migrate.unfinished(old_film)
    assert not any("Renaming" in line or "->" in line for line in lines)  # nothing is said about a rename


def test_a_json_escape_or_a_relative_path_before_an_old_name_is_rewritten():
    assert migrate.rewrite_text(r'"line one\n03_frames/x.png"', ".json") == r'"line one\n04_frames/x.png"'
    assert migrate.rewrite_text(r'"col\t02_references/settings/x.png"', ".json") == r'"col\t02_references/locations/x.png"'
    assert migrate.rewrite_text('"../settings/attic/view.png"', ".json") == '"../locations/attic/view.png"'
    assert migrate.rewrite_text('"//../../sets/attic.blend"', ".py") == '"//../../locations/attic.blend"'
    assert migrate.rewrite_text(r"see ..\sets\attic.blend", ".md") == r"see ..\locations\attic.blend"
    assert migrate.rewrite_text("Mn03_frames and 03_frames.zip", ".md") == "Mn03_frames and 04_frames.zip"


def _hand_lines(out: str) -> set[str]:
    """`file:line` of every line in the "Check by hand" section of the output (printed as the file, then its lines)."""
    found, name = set(), None
    if "Check by hand" not in out:
        return found
    for line in out[out.index("Check by hand"):].splitlines()[1:]:
        if line.startswith("    line ") and name:
            found.add(f"{name}:{line.split()[1]}")
        elif line.startswith("  ") and not line.startswith("   "):
            name = line.strip()
        else:
            break
    return found


def test_lines_the_rewrite_cannot_decide_are_listed_in_the_dry_run_and_after_the_run(old_film, capsys):
    (old_film / "tools" / "odd.py").write_text(
        'a = f"{B}/sets/attic.blend"\nb = "02_references" + "/settings/x.png"\nc = 1\n', encoding="utf-8")
    (old_film / "tools" / "run.sh").write_text("cp 05_generations/a.mp4 .\n", encoding="utf-8")
    migrate.run_migrate(old_film, dry_run=True)
    out = capsys.readouterr().out
    assert {"tools/odd.py:1", "tools/odd.py:2", "tools/run.sh:1"} <= _hand_lines(out)
    assert "tools/odd.py:3" not in _hand_lines(out)
    migrate.run_migrate(old_film)
    out = capsys.readouterr().out
    assert {"tools/odd.py:1", "tools/run.sh:1"} <= _hand_lines(out)
    assert "tools/build.py" not in out.split("Check by hand")[1]


def test_a_quoted_bare_folder_part_the_rewrite_leaves_in_a_python_file_is_listed(old_film, capsys):
    (old_film / "tools" / "parts.py").write_text(
        "a = os.path.join(ROOT, B, \"sets\", \"attic.blend\")\nb = Path(B, 'sets')\n"
        'c = os.path.join(BLENDER, sub, "settings")\nd = 1\ne = "locations"\n', encoding="utf-8")
    migrate.run_migrate(old_film, dry_run=True)
    out = capsys.readouterr().out
    assert {f"tools/parts.py:{n}" for n in (1, 2, 3)} <= _hand_lines(out)
    assert not {"tools/parts.py:4", "tools/parts.py:5"} & _hand_lines(out)
    migrate.run_migrate(old_film)
    out = capsys.readouterr().out
    assert {f"tools/parts.py:{n}" for n in (1, 2, 3)} <= _hand_lines(out)
    assert "sets" in (old_film / "tools" / "parts.py").read_text(encoding="utf-8").splitlines()[0]  # not rewritten


def test_the_dry_run_shows_each_changed_line_of_a_python_file_and_writes_nothing(old_film, capsys):
    long_tail = "x" * 300
    (old_film / "tools" / "home.py").write_text(
        'a = os.path.join(HOME, "settings")\nb = 2\nc = "03_frames.zip"\n'
        f'd = "{long_tail}" + "03_frames/y.png" + "{long_tail}"\n', encoding="utf-8")
    before = _snapshot(old_film)
    migrate.run_migrate(old_film, dry_run=True)
    assert _snapshot(old_film) == before
    out = capsys.readouterr().out
    assert "read them before" in out
    assert 'tools/home.py:1: a = os.path.join(HOME, "settings") -> a = os.path.join(HOME, "locations")' in out
    assert 'tools/home.py:3: c = "03_frames.zip" -> c = "04_frames.zip"' in out
    assert "tools/home.py:2:" not in out
    long_line = [line for line in out.splitlines() if "tools/home.py:4:" in line]
    assert len(long_line) == 1 and len(long_line[0]) < 400 and "03_frames/y.png" in long_line[0] \
        and "04_frames/y.png" in long_line[0]
    migrate.run_migrate(old_film)
    out = capsys.readouterr().out
    assert 'tools/home.py:3: c = "03_frames.zip" -> c = "04_frames.zip"' in out


def test_a_gitignore_that_names_an_old_folder_is_rewritten(old_film):
    (old_film / ".gitignore").write_text(".env\n05_generations/\n07_exports/\n", encoding="utf-8")
    migrate.run_migrate(old_film)
    assert (old_film / ".gitignore").read_text(encoding="utf-8").startswith(".env\n06_generations/\n08_exports/\n")


def _junction_film(old_film, tmp_path):
    """The old film with a junction inside it that leads to a folder outside it."""
    import subprocess

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "linked.md").write_text("see 03_frames/\n", encoding="utf-8")
    link = old_film / "02_references" / "shared"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    return outside / "linked.md"


@pytest.mark.skipif(os.name != "nt", reason="a junction is a Windows folder link")
def test_a_junction_out_of_the_film_is_not_followed_on_python_3_10(old_film, tmp_path, monkeypatch):
    """Path.is_junction only exists from Python 3.12: the check must not need it."""
    monkeypatch.delattr(Path, "is_junction", raising=False)
    linked = _junction_film(old_film, tmp_path)
    migrate.run_migrate(old_film)
    assert linked.read_text(encoding="utf-8") == "see 03_frames/\n"


@pytest.mark.skipif(os.name != "nt", reason="a junction is a Windows folder link")
def test_a_folder_whose_real_path_is_outside_the_film_is_not_followed(old_film, tmp_path, monkeypatch):
    """The second guard: even when the link is not recognised, a folder that leads out of the film is skipped."""
    monkeypatch.delattr(Path, "is_junction", raising=False)
    monkeypatch.setattr(migrate, "_is_link", lambda path: False)
    linked = _junction_film(old_film, tmp_path)
    migrate.run_migrate(old_film)
    assert linked.read_text(encoding="utf-8") == "see 03_frames/\n"


def _reparse_tag(monkeypatch, folder, tag):
    """`os.lstat` reports `folder` (and only it) as a reparse point with this tag, as Windows does for a cloud-synced
    folder (0x9000001A) or a junction."""
    real_lstat = os.lstat
    target = os.path.normcase(os.fspath(folder))

    class Reported:
        def __init__(self, result):
            self._result = result
            self.st_file_attributes = getattr(result, "st_file_attributes", 0) | stat.FILE_ATTRIBUTE_REPARSE_POINT
            self.st_reparse_tag = tag

        def __getattr__(self, name):
            return getattr(self._result, name)

    def lstat(path, *args, **kwargs):
        result = real_lstat(path, *args, **kwargs)
        if os.path.normcase(os.fspath(path)) == target:
            return Reported(result)
        return result

    monkeypatch.setattr(os, "lstat", lstat)


def _folder_with_old_path(old_film):
    folder = old_film / "02_references" / "synced"
    folder.mkdir()
    (folder / "note.md").write_text("see 03_frames/\n", encoding="utf-8")
    return folder / "note.md"


def test_a_reparse_point_that_is_not_a_link_is_walked(old_film, monkeypatch):
    """A cloud-synced folder is a reparse point with another tag: it is an ordinary folder, its files are rewritten."""
    note = _folder_with_old_path(old_film)
    _reparse_tag(monkeypatch, note.parent, 0x9000001A)
    migrate.run_migrate(old_film)
    assert note.read_text(encoding="utf-8") == "see 04_frames/\n"


@pytest.mark.parametrize("tag", [stat.IO_REPARSE_TAG_MOUNT_POINT, stat.IO_REPARSE_TAG_SYMLINK])
def test_a_reparse_point_tagged_junction_or_symlink_is_left_alone(old_film, monkeypatch, tag):
    note = _folder_with_old_path(old_film)
    _reparse_tag(monkeypatch, note.parent, tag)
    migrate.run_migrate(old_film)
    assert note.read_text(encoding="utf-8") == "see 03_frames/\n"


def test_a_reparse_point_without_a_tag_attribute_is_not_a_link(tmp_path, monkeypatch):
    """Another system or an older Python gives no `st_reparse_tag`: not a link."""
    folder = tmp_path / "f"
    folder.mkdir()
    real_lstat = os.lstat

    class NoTag:
        st_mode = stat.S_IFDIR
        st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT

    monkeypatch.setattr(os, "lstat", lambda path, *a, **k: NoTag() if Path(path) == folder else real_lstat(path, *a, **k))
    assert migrate._is_link(folder) is False


def test_status_and_doctor_report_a_pair_whose_old_and_new_folder_both_exist(film, monkeypatch, capsys):
    (film / "03_blender" / "sets").mkdir()
    monkeypatch.chdir(film)
    assert migrate.old_layout(film) == []
    assert "both the old and the new folder exist: 03_blender/sets and 03_blender/locations" in migrate.layout_report(film)
    main(["status"])
    assert "03_blender/sets and 03_blender/locations" in capsys.readouterr().out
    from story_shorts.doctor import run_checks

    (check,) = [c for c in run_checks(film) if c.name.startswith("folder names match")]
    assert not check.ok and "03_blender/sets" in check.fix and "03_blender/locations" in check.fix


def test_the_cli_runs_migrate_in_a_film_on_the_old_names(old_film, monkeypatch, capsys):
    monkeypatch.chdir(old_film)
    assert main(["migrate", "--dry-run"]) == 0
    assert (old_film / "03_frames").is_dir()
    assert main(["migrate"]) == 0
    assert (old_film / "04_frames").is_dir() and main(["status"]) == 0
    assert "uses the folder names" not in capsys.readouterr().out


def test_blender_run_still_finds_the_root_in_a_film_on_the_old_names(old_film, monkeypatch):
    from story_shorts import blender as bl
    seen = {}
    monkeypatch.setattr(bl, "run_blender", lambda root, *a, **k: seen.update(root=root) or 0)
    monkeypatch.chdir(old_film)
    assert main(["blender", "run", "s.py"]) == 0
    assert seen["root"] == old_film


def test_the_guard_catches_the_bare_old_names():
    for text in ("see `settings/attic`", "see qc/sets/", "in sets/x", "(03_frames)"):
        assert _OLD_NAMES.search(text), text
    for text in ("Face sets", "Reference sets per framing", "Narration settings", "qc/locations", "a.sets/b"):
        assert not _OLD_NAMES.search(text), text


# ---------------------------------------------------------------- a film still on the old names is told so

def test_a_normal_command_stops_in_a_film_on_the_old_names(old_film, monkeypatch, capsys):
    monkeypatch.chdir(old_film)
    for argv in (["prompts"], ["frames", "--dry-run"], ["timing"], ["approve", "S04_start"]):
        assert main(argv) == 2, argv
        err = capsys.readouterr().err
        assert err.startswith("error: this film uses the folder names of story-shorts 0.2 (") and "03_frames" in err
        assert "`story-shorts migrate --dry-run`" in err and "`story-shorts migrate`" in err
    with pytest.raises(ProjectError, match="uses the folder names of story-shorts 0.2"):
        find_root(old_film)
    assert find_root(old_film, layout=False) == old_film


def test_status_reports_the_old_names_as_a_line(old_film, monkeypatch, capsys):
    monkeypatch.chdir(old_film)
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Film: Test Film" in out
    assert out.rstrip().splitlines()[-1].startswith("this film uses the folder names of story-shorts 0.2 (03_frames")


def test_doctor_reports_the_old_names_as_a_failed_check(old_film):
    from story_shorts.doctor import run_checks

    (check,) = [c for c in run_checks(old_film) if c.name.startswith("folder names match")]
    assert not check.ok and "story-shorts migrate --dry-run" in check.fix


def test_doctor_passes_the_folder_check_on_a_new_film(film):
    from story_shorts.doctor import run_checks

    (check,) = [c for c in run_checks(film) if c.name.startswith("folder names match")]
    assert check.ok


def test_doctor_in_an_old_film_still_finds_the_film(old_film, monkeypatch, capsys):
    from story_shorts.doctor import run

    monkeypatch.chdir(old_film)

    class Args:
        live = dry_run = False

    run(Args())
    out = capsys.readouterr().out
    assert "✗ folder names match story-shorts" in out and "GEMINI_API_KEY" in out  # root was found, not None


def test_the_check_is_on_the_old_folder_without_the_new_one(film):
    assert migrate.old_layout(film) == []
    (film / "03_frames").mkdir()
    assert migrate.old_layout(film) == []  # the new folder is there too: migrate stops, a command does not
    shutil.rmtree(film / "04_frames")
    assert migrate.old_layout(film) == [("03_frames", "04_frames")]
    assert "03_frames" in migrate.old_layout_message(migrate.old_layout(film))


# ---------------------------------------------------------------- the folder constants

def test_every_folder_init_creates_is_a_constant_and_the_other_way_round(tmp_path):
    root = tmp_path / "film"
    init_project(root, with_example=True, title="T")
    made = sorted(p.name for p in root.iterdir() if p.is_dir())
    assert made == sorted(folders.TOP_LEVEL)
    for name in ("STORY", "REFERENCES", "CHARACTERS", "PROPS", "STYLE", "VOICE", "LOCATIONS", "BLENDER", "BLENDER_SHOTS",
                 "STANDINS", "BLENDER_LOCATIONS", "FRAMES", "PROMPTS", "GENERATIONS", "EDIT", "EXPORTS", "QC", "RAW"):
        assert (root / getattr(folders, name)).is_dir(), name
    assert (root / folders.LOCATIONS / "_template" / "location.md").is_file()
    assert folders.LOCATIONS_DIR == "locations" and folders.LOCATIONS == "02_references/locations"
    assert folders.BLENDER_LOCATIONS == "03_blender/locations"


def test_every_numbered_folder_has_its_own_number():
    numbered = [getattr(folders, n) for n in ("STORY", "REFERENCES", "BLENDER", "FRAMES", "PROMPTS", "GENERATIONS",
                                              "EDIT", "EXPORTS")]
    assert [n[:2] for n in numbered] == ["01", "02", "03", "04", "05", "06", "07", "08"]


def test_the_migrations_new_names_are_the_constants():
    assert dict(migrate.RENAMES) == {old: new for new, old in OLD.items()}
    assert not set(new for _, new in migrate.RENAMES) & set(old for old, _ in migrate.RENAMES)


# ---------------------------------------------------------------- nothing but the migration names the old folders

_SRC = Path(__file__).resolve().parents[1] / "plugins" / "story-shorts"
_OLD_NAMES = re.compile(r"(?<![\w-])(03_frames|04_prompts|05_generations|06_edit|07_exports)(?![\w-])"
                        r"|02_references[/\\]+settings|03_blender[/\\]+sets"
                        r"|(?<![\w.-])(settings|sets)[/\\]|qc[/\\]+sets")


def _text_files():
    paths = [_SRC.parent.parent / "README.md"]
    for base, dirs, names in os.walk(_SRC):
        dirs[:] = [d for d in dirs if d not in (".venv", "__pycache__")]
        paths += [Path(base) / n for n in names if not n.endswith((".png", ".lock", ".pyc"))]
    for p in paths:
        try:
            yield p, p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue


def _without_older_films(text: str) -> str:
    """The director's "A film started with story-shorts 0.2" subsection, which has to name the old folders, cut out."""
    return re.sub(r"^### A film started with story-shorts 0\.2\n.*?(?=^#{1,3} |\Z)", "", text, flags=re.S | re.M)


def test_no_skill_agent_template_or_source_file_names_an_old_folder():
    found = []
    for p, text in _text_files():
        if p.name == "migrate.py":
            continue
        if p.name == "SKILL.md" and p.parent.name == "director":
            text = _without_older_films(text.replace("\r\n", "\n"))
        found += [f"{p.relative_to(_SRC.parent.parent).as_posix()}: {m.group(0)}" for m in _OLD_NAMES.finditer(text)]
    assert found == []


def test_the_older_films_section_does_name_them():
    text = (_SRC / "skills" / "director" / "SKILL.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    cut = _without_older_films(text)
    assert not _OLD_NAMES.search(cut) and len(_OLD_NAMES.findall(text)) >= 7


def test_folder_names_are_string_literals_only_in_folders_py():
    """Code takes every folder name from folders.py; docstrings and comments may name them."""
    import ast

    bad = []
    pattern = re.compile(r"(?<!\w)0[1-8]_(story|references|blender|frames|prompts|generations|edit|exports)"
                         r"|(?<!\w)locations(?!\w)")
    for p in sorted((_SRC / "src" / "story_shorts").rglob("*.py")):
        if p.name in ("folders.py", "migrate.py") or {"blender_scripts", "blender_lib", "data", "templates"} & set(p.parts):
            continue  # those run inside Blender or another program, where this package is not importable
        tree = ast.parse(p.read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef,
                ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr)
                and isinstance(n.body[0].value, ast.Constant)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and pattern.search(n.value):
                bad.append(f"{p.name}:{n.lineno}: {n.value[:60]!r}")
    assert bad == []


# ---------------------------------------------------------------- a film on the old names whose production.md cannot be read

def test_status_in_a_film_on_the_old_names_gives_the_folder_message_whatever_production_md_holds(old_film, monkeypatch, capsys):
    p = old_film / "production.md"
    p.write_text(p.read_text(encoding="utf-8").replace("| 3 | Script | | todo |", "| 3 | Script | | done |"),
                 encoding="utf-8")
    monkeypatch.chdir(old_film)
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "uses the folder names of story-shorts 0.2 (03_frames" in out and "`story-shorts migrate`" in out
    assert "unknown status" not in out
    p.unlink()  # a missing file as well
    assert main(["status"]) == 0
    assert "uses the folder names of story-shorts 0.2" in capsys.readouterr().out
    migrate.run_migrate(old_film, out=lambda *_: None)  # after the migration the real error shows
    assert main(["status"]) == 2 and "production.md not found" in capsys.readouterr().err


# ---------------------------------------------------------------- round 3: messages, long lists, excerpts, paths

def _stop_bullet() -> str:
    """The director's bullet about a migrate that stopped."""
    from conftest import PLUGIN

    text = (PLUGIN / "skills" / "director" / "SKILL.md").read_text(encoding="utf-8")
    section = text[text.index("### A film started with story-shorts 0.2"):]
    start = section.index("   - It can stop in three ways")
    return section[start:section.index("\n4. Tell the user what the command printed", start)]


def _clear_readonly(root: Path) -> None:
    for p in root.rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)


@pytest.mark.skipif(os.name != "nt", reason="on Windows a read-only file cannot be replaced; elsewhere it can")
def test_a_read_only_file_stops_migrate_with_the_read_only_cure_and_the_next_run_finishes_once_it_is_cleared(old_film):
    target = old_film / "04_prompts" / "shots.json"
    os.chmod(target, stat.S_IREAD)
    try:
        with pytest.raises(ProjectError) as e:
            migrate.run_migrate(old_film, out=lambda *_: None)
        msg = str(e.value)
        assert "could not rewrite 05_prompts/shots.json" in msg
        assert "clear the file's read-only flag" in msg and "Close the programs that use the file" in msg
        assert "run `story-shorts migrate` again" in msg
        assert migrate.unfinished(old_film) and not list(old_film.rglob("*.migrate-tmp"))
        os.chmod(old_film / "05_prompts" / "shots.json", stat.S_IWRITE | stat.S_IREAD)
        migrate.run_migrate(old_film, out=lambda *_: None)
        assert not migrate.unfinished(old_film) and migrate.layout_problem(old_film) == ""
        assert "04_prompts" not in (old_film / "05_prompts" / "shots.json").read_text(encoding="utf-8")
    finally:
        _clear_readonly(old_film)


def test_the_could_not_rewrite_message_gives_both_cures(old_film, monkeypatch):
    _lock_file(monkeypatch, "shots.json", 99)
    with pytest.raises(ProjectError) as e:
        migrate.run_migrate(old_film, out=lambda *_: None)
    assert ("Close the programs that use the file (an editor, a sync client), or clear the file's read-only flag, "
            "then run `story-shorts migrate` again") in str(e.value)


def test_the_directors_stop_bullet_gives_both_cures_and_both_messages_as_the_code_prints_them(old_film):
    bullet = _stop_bullet()
    assert "read-only flag" in bullet and "close the program" in bullet.lower()
    # the 0.2 message, up to its folder list
    old_msg = migrate.old_layout_message([("03_frames", "04_frames")])
    prefix = old_msg[:old_msg.index("(")].strip()
    assert prefix == "this film uses the folder names of story-shorts 0.2" and f'"{prefix} (' in bullet
    # the pending message, whole, as layout_problem gives it
    migrate._pending_path(old_film).parent.mkdir(exist_ok=True)
    migrate._pending_path(old_film).write_text("x", encoding="utf-8")
    for old, new in migrate.RENAMES:
        if (old_film / old).is_dir():
            (old_film / old).rename(old_film / new)
    pending = migrate.layout_problem(old_film)
    assert pending.startswith("an earlier `story-shorts migrate` stopped") and f'"{pending}"' in bullet
    # which stop gives which message: the rename stop and the stop from inside a folder, then the rewrite stop
    assert bullet.index(prefix) < bullet.index(pending)
    assert bullet.index("could not rewrite") < bullet.index(pending)


def test_every_check_by_hand_line_is_printed_grouped_by_file(old_film, capsys):
    many = "".join(f'a{i} = f"{{B}}/sets/x{i}.blend"\n' for i in range(1, 36))
    (old_film / "tools" / "many.py").write_text(many, encoding="utf-8")
    (old_film / "tools" / "other.py").write_text('p = f"{B}/sets/y.blend"\n', encoding="utf-8")
    (old_film / "tools" / "run.bat").write_text("copy 05_generations\\a.mp4 .\r\n", encoding="utf-8")
    (old_film / "tools" / "run.sh").write_text("cp 05_generations/a.mp4 .\n", encoding="utf-8")
    migrate.run_migrate(old_film, dry_run=True)
    out = capsys.readouterr().out
    section = out[out.index("Check by hand"):out.index("Nothing was changed")]
    lines = section.splitlines()
    assert "more" not in section.replace("may still name", "")
    for n in range(1, 36):
        assert f"    line {n}" in lines, n
    for name in ("many.py", "other.py", "run.bat", "run.sh"):
        assert f"  tools/{name}" in lines, name
    assert section.count("tools/many.py") == 1  # the file once, its lines under it
    total = sum(1 for line in lines if line.startswith("    line "))
    assert total > 30 and f"{total} lines" in lines[0]


def test_a_line_with_two_far_apart_changes_prints_two_short_excerpts():
    old = 'X = ["03_frames/a.png", ' + '"y", ' * 300 + '"03_frames/z.png"]'
    before, after = migrate._excerpt(old, migrate.rewrite_text(old, ".py"))
    assert len(old) > 1500 and len(before) < 400 and len(after) < 400
    assert "03_frames/a.png" in before and "03_frames/z.png" in before
    assert "04_frames/a.png" in after and "04_frames/z.png" in after


def test_an_excerpt_has_an_upper_length_whatever_the_line_holds_and_counts_the_rest():
    old = " ".join(f'"03_frames/{i}.png"' for i in range(400))
    before, after = migrate._excerpt(old, migrate.rewrite_text(old, ".py"))
    assert len(before) < 800 and len(after) < 800
    assert "more" in after and "03_frames/0.png" in before and "04_frames/0.png" in after
    one = 'a = "03_frames/a.png"'
    assert migrate._excerpt(one, migrate.rewrite_text(one, ".py")) == (one, 'a = "04_frames/a.png"')
    long_one = "x" * 400 + " 03_frames/y.png " + "x" * 400
    b, a = migrate._excerpt(long_one, migrate.rewrite_text(long_one, ".py"))
    assert len(b) < 200 and "03_frames/y.png" in b and "04_frames/y.png" in a


def _excerpt_of(line: str) -> tuple[str, str]:
    return migrate._excerpt(line, migrate.rewrite_text(line, ".py"))


def test_one_rewritten_path_is_one_change_whatever_its_letters():
    """`settings` to `locations` differs in several letters; it is still one change, with no count."""
    tex = 'TEX = "02_references/settings/glade/view.png"'
    plan = 'PLAN = os.path.join(ROOT, "02_references", "settings", LOC, "floor-plan.json")'
    for line in (tex, plan):
        before, after = _excerpt_of(line)
        assert "[and" not in after and "locations" in after and "settings" in before, line
        assert len(migrate._changes(line, migrate.rewrite_text(line, ".py"))) == 1, line


def test_two_rewritten_paths_are_two_changes_both_shown_and_no_note():
    line = 'X = ["02_references/settings/a.png", "03_frames/b.png"]'
    assert len(migrate._changes(line, migrate.rewrite_text(line, ".py"))) == 2
    before, after = _excerpt_of(line)
    assert "[and" not in after
    assert "settings/a.png" in before and "03_frames/b.png" in before
    assert "locations/a.png" in after and "04_frames/b.png" in after


def test_two_far_apart_settings_paths_show_two_excerpts():
    line = 'X = ["02_references/settings/a.png", ' + '"y", ' * 300 + '"02_references/settings/z.png"]'
    before, after = _excerpt_of(line)
    assert len(line) > 1500 and len(before) < 400 and len(after) < 400 and "[and" not in after
    assert "settings/a.png" in before and "settings/z.png" in before
    assert "locations/a.png" in after and "locations/z.png" in after


def test_three_changes_show_two_and_count_the_third_rightly():
    line = 'X = ["02_references/settings/a.png", "03_frames/b.png", "05_generations/c.png"]'
    before, after = _excerpt_of(line)
    assert after.endswith("[and 1 more change in this line]")
    line = line[:-1] + ', "06_edit/d.png", "07_exports/e.png"]'
    assert _excerpt_of(line)[1].endswith("[and 3 more changes in this line]")


def test_a_line_of_200_paths_is_cut_in_under_a_second_and_400_changes_are_counted():
    import time

    line = " ".join(f'"02_references/settings/{i}.png"' for i in range(200))
    start = time.monotonic()
    before, after = _excerpt_of(line)
    assert time.monotonic() - start < 1
    assert after.endswith("[and 198 more changes in this line]") and len(before) < 800
    line = " ".join(f'"03_frames/{i}.png"' for i in range(400))
    start = time.monotonic()
    assert _excerpt_of(line)[1].endswith("[and 398 more changes in this line]")
    assert time.monotonic() - start < 1


def test_the_cli_prints_a_settings_line_without_a_false_count(old_film, capsys):
    (old_film / "tools" / "tex.py").write_text('TEX = "02_references/settings/glade/view.png"\n', encoding="utf-8")
    for dry in (True, False):
        migrate.run_migrate(old_film, dry_run=dry)
        out = capsys.readouterr().out
        line = [x for x in out.splitlines() if "tools/tex.py:1:" in x]
        assert len(line) == 1 and "locations/glade/view.png" in line[0] and "[and" not in line[0]


def test_the_two_headings_of_the_changed_python_lines(old_film, capsys):
    (old_film / "tools" / "home.py").write_text('a = os.path.join(HOME, "settings")\n', encoding="utf-8")
    migrate.run_migrate(old_film, dry_run=True)
    dry = capsys.readouterr().out
    assert "Changed lines in Python files (" in dry and "read them before running the real thing" in dry
    migrate.run_migrate(old_film)
    real = capsys.readouterr().out
    assert "Changed lines in Python files:\n" in real and "read them before" not in real


def _printed_paths(out: str) -> list[str]:
    """Every file path the Files-to-rewrite, changed-Python-lines and Check-by-hand lists print."""
    paths, section = [], None
    for line in out.splitlines():
        if line.startswith("Files to rewrite"):
            section = "files"
        elif line.startswith("Changed lines in Python files"):
            section = "py"
        elif line.startswith("Check by hand"):
            section = "hand"
        elif not line.startswith(" "):
            section = None
        elif section == "files":
            paths.append(line.strip())
        elif section == "py":
            paths.append(line.strip().split(":")[0])
        elif section == "hand" and not line.startswith("    "):
            paths.append(line.strip())
    return paths


def test_a_dry_run_names_files_by_the_path_they_have_on_disk_and_the_real_run_by_the_new_path(old_film, capsys):
    (old_film / "04_prompts" / "gen.py").write_text('IN = "03_frames/a.png"\nB = f"{ROOT}/sets/x.blend"\n',
                                                    encoding="utf-8")
    (old_film / "03_blender" / "sets" / "build.py").write_text('IN = "05_generations/a.mp4"\nC = f"{R}/settings/y"\n',
                                                              encoding="utf-8")
    (old_film / "05_generations" / "run.sh").write_text("cp 07_exports/a.mp4 .\n", encoding="utf-8")
    migrate.run_migrate(old_film, dry_run=True)
    out = capsys.readouterr().out
    assert "Files to rewrite (" in out and "Changed lines in Python files (" in out and "Check by hand:" in out
    paths = _printed_paths(out)
    # all three lists: "Files to rewrite" names the same files as the other two, by their path on disk
    assert {"04_prompts/gen.py", "03_blender/sets/build.py", "05_generations/run.sh"} <= set(paths)
    assert paths.count("04_prompts/gen.py") == 3 and paths.count("03_blender/sets/build.py") == 3, paths
    assert all((old_film / p).is_file() for p in paths), paths
    migrate.run_migrate(old_film)
    paths = _printed_paths(capsys.readouterr().out)
    assert {"05_prompts/gen.py", "03_blender/locations/build.py", "06_generations/run.sh"} <= set(paths)
    assert all((old_film / p).is_file() for p in paths), paths
