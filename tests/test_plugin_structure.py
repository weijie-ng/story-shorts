"""The plugin's skills and agents: frontmatter, preloads, ownership, no personal content."""
import re
import sys
from pathlib import Path

import pytest

from conftest import PLUGIN, VENDORED_PREFIXES

SKILLS = PLUGIN / "skills"
AGENTS = PLUGIN / "agents"
CREW = ["art-designer", "camera", "layout", "editor", "reviewer"]
SKILL_DIRS = ["art-designer", "blender-animation", "blender-asset-qa", "blender-character-rigging",
              "blender-core", "blender-environment-kits", "blender-geometry-nodes", "blender-rendering",
              "blender-scene-setup", "blender-simulation", "camera", "composition", "director", "editor", "layout",
              "reviewer", "scenario-blender-animation", "scenario-blender-blockout", "scenario-blender-expert",
              "scenario-blender-lighting-rendering", "scenario-blender-previs-storyboard", "scenario-blender-rigging",
              "storycraft", "transitions"]
# Generic signs of one person's machine. Personal words (names, details of your own films) go one per line in
# tests/personal-words.txt, which git ignores, so the list itself never reaches the repository.
FORBIDDEN = ["c:/users", "c:" + chr(92) + "users", "downloads/gflow-cli"]
GENERIC = list(FORBIDDEN)
PERSONAL_WORDS = Path(__file__).with_name("personal-words.txt")
if PERSONAL_WORDS.is_file():
    FORBIDDEN += [w.strip().lower() for w in PERSONAL_WORDS.read_text(encoding="utf-8").splitlines()
                  if w.strip() and not w.strip().startswith("#")]
# (path relative to the plugin, word): vendored third-party files where a generic word is harmless
ALLOWED = {("skills/blender-core/scripts/run_in_blender.py", "c:/users")}
# vendored folders where a word from the personal list is harmless (a generic word never is)
VENDORED_PERSONAL_OK = ("skills/scenario-blender-rigging/", "skills/blender-character-rigging/")


def _hits(rel: str, text: str) -> list[tuple[str, str]]:
    """(rel, word) for each forbidden word in `text` (already lowercased) of the plugin file `rel` (posix)."""
    return [(rel, w) for w in FORBIDDEN
            if w in text and (rel, w) not in ALLOWED
            and not (w not in GENERIC and rel.startswith(VENDORED_PERSONAL_OK))]


def split(path):
    """(frontmatter dict, body) of a Markdown file with a --- block."""
    lines = path.read_text(encoding="utf-8").split("\n")
    assert lines[0] == "---", f"{path} must start with a --- frontmatter block"
    end = lines.index("---", 1)
    meta = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        assert sep, f"bad frontmatter line {line!r} in {path}"
        meta[key.strip()] = value.strip()
    return meta, "\n".join(lines[end + 1:])


def agent(name):
    return split(AGENTS / f"{name}.md")


def test_skill_frontmatter():
    paths = sorted(SKILLS.glob("*/SKILL.md"))
    assert [p.parent.name for p in paths] == SKILL_DIRS
    assert sorted(p.name for p in SKILLS.iterdir() if p.is_dir()) == SKILL_DIRS
    for path in paths:
        meta, body = split(path)
        assert meta["name"] == path.parent.name, path
        assert re.fullmatch(r"[a-z0-9-]{1,64}", meta["name"]), path
        assert 1 <= len(meta["description"]) <= 1024, path
        assert len(body.splitlines()) < 500, path


def _eol_problems(listing: str) -> list[str]:
    """One line per file in `git ls-files --eol -z` output that is not LF in the index (a file with no line end at
    all is fine) or lacks the `text eol=lf` attribute. The working-tree column is not read."""
    problems = []
    for entry in filter(None, listing.split("\0")):
        info, _, path = entry.partition("\t")
        index, attr = info.split()[0], info.partition("attr/")[2].strip()
        if index not in ("i/lf", "i/none") or attr != "text eol=lf":
            problems.append(f"{path}: {index}, attr/{attr}; expected i/lf and attr/text eol=lf")
    return problems


def test_eol_problems_reads_the_index_and_the_attribute_only():
    assert _eol_problems("i/lf    w/crlf  attr/text eol=lf      \tskills/a.md\0"
                         "i/none  w/none  attr/text eol=lf      \tskills/__init__.py\0") == []
    for info in ("i/crlf  w/crlf  attr/text eol=lf      ", "i/mixed w/mixed attr/text eol=lf      ",
                 "i/lf    w/lf    attr/                 ", "i/-text w/-text attr/text eol=lf      "):
        assert _eol_problems(f"{info}\tskills/b.md\0") == [f"skills/b.md: {info.split()[0]}, "
                                                             f"attr/{info.partition('attr/')[2].strip()}; "
                                                             "expected i/lf and attr/text eol=lf"]


def test_vendored_skills_are_lf():
    """What the repository enforces, not this checkout's bytes: every vendored file is LF in the index and has the
    `text eol=lf` attribute, so a fresh checkout writes LF everywhere. A clone made before the attribute existed
    keeps the CRLF its working tree already had (a merge does not rewrite unchanged blobs); that is harmless and
    not tested here."""
    import subprocess

    repo = PLUGIN.parents[1]
    if not (repo / ".git").exists():
        pytest.skip("not a git checkout")
    for folder in sorted(p for p in SKILLS.iterdir() if p.is_dir() and p.name.startswith(VENDORED_PREFIXES)):
        try:
            r = subprocess.run(["git", "ls-files", "--eol", "-z", "--", folder.relative_to(repo).as_posix()],
                               cwd=repo, capture_output=True, check=True, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.CalledProcessError):
            pytest.skip("git cannot be run here")
        listing = r.stdout.decode("utf-8")
        assert listing, f"{folder.name} has no file in the index"
        assert _eol_problems(listing) == [], folder.name


def test_vendored_personal_exemption_is_for_personal_words_only(monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "FORBIDDEN", GENERIC + ["zzword"])
    assert _hits("skills/scenario-blender-rigging/SKILL.md", "a zzword here") == []
    assert _hits("skills/camera/SKILL.md", "a zzword here") == [("skills/camera/SKILL.md", "zzword")]
    assert _hits("skills/scenario-blender-rigging/SKILL.md", "downloads/gflow-cli")
    assert _hits("skills/scenario-blender-rigging/SKILL.md", "c:/users")


def test_vendored_exemptions_are_narrow():
    assert ALLOWED == {("skills/blender-core/scripts/run_in_blender.py", "c:/users")}
    assert _hits("skills/camera/SKILL.md", "c:/users")
    assert _hits("skills/blender-core/scripts/other.py", "c:/users")
    assert _hits("skills/blender-core/SKILL.md", "downloads/gflow-cli")


def test_the_nine_bpyx_copies_are_identical():
    copies = sorted(SKILLS.glob("blender-*/scripts/_bpyx.py"))
    assert len(copies) == 9
    assert len({c.read_bytes() for c in copies}) == 1


def test_agents_preload_existing_skills():
    for name in CREW:
        meta, _ = agent(name)
        assert meta["name"] == name
        entries = [e.strip() for e in meta["skills"].strip("[]").split(",")]
        assert entries
        for entry in entries:
            skill = entry.removeprefix("story-shorts:")
            assert (SKILLS / skill / "SKILL.md").is_file(), f"{name} preloads missing skill {entry}"


def tools_of(name):
    return [t.strip() for t in agent(name)[0]["tools"].split(",")]


def test_reviewer_writes_its_reports_but_cannot_edit():
    """Write, so its qc/ reports never go through a shell heredoc; no Edit, so it cannot change other files."""
    assert "Write" in tools_of("reviewer") and "Edit" not in tools_of("reviewer")
    _, body = agent("reviewer")
    assert "no Edit or Write" not in body and "`qc/**`" in body


def test_every_crew_agent_has_monitor():
    """A long command is waited on with Monitor: sleep is blocked and nohup files are a workaround."""
    for name in CREW:
        assert "Monitor" in tools_of(name), name


def test_layout_names_its_handoff_file():
    layout = (SKILLS / "layout" / "SKILL.md").read_text(encoding="utf-8")
    assert "03_blender/shots/<shot>/handoff.md" in layout and "report.md" in layout
    assert "handoff.md" in agent("layout")[1]
    assert "handoff.md" in (SKILLS / "director" / "SKILL.md").read_text(encoding="utf-8")
    assert "handoff.md" in (SKILLS / "camera" / "SKILL.md").read_text(encoding="utf-8")


def test_crew_skills_tell_agents_how_to_wait_and_which_python():
    for name in CREW:
        text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
        assert "Monitor" in text and "nohup" in text, name
    for name in ("layout", "reviewer", "art-designer"):
        assert "story-shorts-python" in (SKILLS / name / "SKILL.md").read_text(encoding="utf-8"), name
    assert "story-shorts-python" in (SKILLS / "layout" / "references" / "scripts.md").read_text(encoding="utf-8")


def crew_table():
    """agent name -> set of paths, from the director's crew table."""
    rows = {}
    for line in (SKILLS / "director" / "SKILL.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"\| `story-shorts:([\w-]+)` \| ([^|]+)\|", line)
        if m:
            rows[m.group(1)] = set(re.findall(r"`([^`]*/[^`]*)`", m.group(2)))
    return rows


def test_crew_table_matches_agents():
    table = crew_table()
    assert sorted(table) == sorted(CREW)
    for name in CREW:
        _, body = agent(name)
        bullets = set(re.findall(r"^- `([^`]+)`$", body, re.M))
        assert bullets == table[name], name


def test_no_personal_content_in_plugin():
    """Every text file, whatever its extension (or none: bin/story-shorts, hooks/session-start); a file with a
    NUL byte in its first 8 KB is binary and skipped."""
    hits, scanned = [], set()
    for path in PLUGIN.rglob("*"):
        rel = path.relative_to(PLUGIN)
        if not path.is_file() or {"__pycache__", ".venv"} & set(rel.parts):
            continue
        if rel.parts[:2] == ("evals", "results"):  # git-ignored local run output
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        scanned.add(rel.as_posix())
        text = data.decode("utf-8", errors="replace").lower()
        hits += _hits(rel.as_posix(), text)
    assert {"bin/story-shorts", "bin/story-shorts-python", "hooks/session-start", "uv.lock"} <= scanned
    assert hits == []


def test_long_references_have_contents():
    for path in sorted(SKILLS.glob("*/references/*.md")):
        if path.parent.parent.name.startswith(VENDORED_PREFIXES):
            continue  # vendored unchanged from upstream (MIT)
        text = path.read_text(encoding="utf-8")
        if len(text.splitlines()) > 100:
            assert re.search(r"^#{2,3} Contents\s*$", text, re.M), f"{path.name} needs a contents section"


def test_no_personal_content_in_root_readme():
    readme = PLUGIN.parent.parent / "README.md"
    assert readme.is_file() and readme.stat().st_size > 0
    text = readme.read_text(encoding="utf-8").lower()
    assert [w for w in FORBIDDEN if w in text] == []


SKIP_SUFFIXES = {".png", ".jpg", ".mp4", ".wav", ".blend", ".pyc", ".ttf", ".otf", ".woff2"}


def _git_files(base, repo):
    """The files under `base` that git knows (tracked) or would take (not ignored), or None when git cannot be run
    in `repo`. Git-ignored local output (evals/, tests/skill-evals/) is not in it; a tracked hidden file is."""
    import subprocess

    try:
        r = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", str(base)],
                           cwd=repo, capture_output=True, check=True, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        return None
    return sorted({Path(repo) / name for name in r.stdout.decode("utf-8").split("\0") if name})


def _text_files(base, repo=None):
    """The text files under `base` that the repository holds: what git knows and would take, run from the
    repository root. When git cannot be run, the files on disk, except the dot folders and __pycache__."""
    found = _git_files(base, repo or PLUGIN.parents[1])
    if found is not None:
        yield from (p for p in found if p.is_file() and p.suffix not in SKIP_SUFFIXES and "__pycache__" not in p.parts)
        return
    for path in sorted(base.rglob("*")):
        if (path.is_file() and path.suffix not in SKIP_SUFFIXES
                and not any(part.startswith(".") or part == "__pycache__" for part in path.relative_to(base).parts)):
            yield path


def test_the_file_walk_reads_what_git_knows_and_not_what_it_ignores(tmp_path):
    import subprocess

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / ".gitignore").write_text("evals/\n", encoding="utf-8")
    for name in ("plugin/.claude-plugin/plugin.json", "plugin/evals/run.log", "plugin/a.md", "plugin/pic.png"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x")
    git("add", ".gitignore", "plugin/.claude-plugin/plugin.json")  # tracked; a.md is not added but not ignored either
    seen = {p.relative_to(tmp_path).as_posix() for p in _text_files(tmp_path / "plugin", repo=tmp_path)}
    assert seen == {"plugin/.claude-plugin/plugin.json", "plugin/a.md"}
    (tmp_path / "plugin" / "evals" / "run.log").unlink()
    assert _git_files(tmp_path / "plugin", tmp_path / "nowhere") is None  # git cannot run there: the disk is walked


def test_no_text_file_holds_a_control_byte():
    """A backspace where a regex's word boundary was meant made a ban match nothing: only tab, LF and CR are allowed."""
    bad = []
    for base in (PLUGIN, Path(__file__).parent, PLUGIN.parents[1] / "README.md"):
        for path in ([base] if base.is_file() else _text_files(base)):
            data = path.read_bytes()
            if b"\0" in data[:8192]:
                continue  # a binary file
            if any(b < 32 and b not in (9, 10, 13) for b in data):
                bad.append(path.name)
    assert bad == []


def test_no_personal_words_in_the_tests():
    """The tests are published too. The machine-path strings are skipped on purpose: this file holds them."""
    words = []
    if PERSONAL_WORDS.is_file():
        words = [w.strip().lower() for w in PERSONAL_WORDS.read_text(encoding="utf-8").splitlines()
                 if w.strip() and not w.strip().startswith("#")]
    hits = []
    for path in _text_files(Path(__file__).parent):
        if path == PERSONAL_WORDS:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        hits += [(path.name, i) for i, w in enumerate(words) if w in text]  # the index, never the word
    assert hits == []


def test_text_files_are_stored_with_lf():
    """A checkout with autocrlf once wrote a source file with CRLF and stray CRs, which made git treat it as binary:
    .gitattributes keeps every text file LF (but for the lines after the first, as for .cmd), no file in the index may
    hold a CRLF, and no .py file may look binary."""
    import subprocess

    root = PLUGIN.parents[1]
    lines = (root / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "* text=auto eol=lf" and "*.py text eol=lf" in lines
    got = subprocess.run(["git", "ls-files", "--eol"], cwd=root, capture_output=True, text=True, encoding="utf-8")
    if got.returncode == 0 and got.stdout:  # skipped outside a git checkout
        assert [ln for ln in got.stdout.splitlines()
                if ln.split()[0] in ("i/crlf", "i/mixed")
                or (ln.endswith(".py") and ln.split()[0] == "i/-text")] == []
