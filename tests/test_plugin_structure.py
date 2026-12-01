"""The plugin's skills and agents: frontmatter, preloads, ownership, no personal content."""
import re
from pathlib import Path

from conftest import PLUGIN

SKILLS = PLUGIN / "skills"
AGENTS = PLUGIN / "agents"
CREW = ["art-designer", "camera", "layout", "editor", "reviewer"]
SKILL_DIRS = ["art-designer", "camera", "composition", "director", "editor", "layout", "reviewer",
              "scenario-blender-animation", "scenario-blender-expert", "scenario-blender-lighting-rendering",
              "storycraft", "transitions"]
# Generic signs of one person's machine. Personal words (names, details of your own films) go one per line in
# tests/personal-words.txt, which git ignores, so the list itself never reaches the repository.
FORBIDDEN = ["c:/users", "c:" + chr(92) + "users", "downloads/gflow-cli"]
PERSONAL_WORDS = Path(__file__).with_name("personal-words.txt")
if PERSONAL_WORDS.is_file():
    FORBIDDEN += [w.strip().lower() for w in PERSONAL_WORDS.read_text(encoding="utf-8").splitlines()
                  if w.strip() and not w.strip().startswith("#")]
# (path relative to the plugin, word): vendored third-party files where a generic word is harmless
ALLOWED = set()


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
        hits += [(rel.as_posix(), w) for w in FORBIDDEN if w in text and (rel.as_posix(), w) not in ALLOWED]
    assert {"bin/story-shorts", "bin/story-shorts-python", "hooks/session-start", "uv.lock"} <= scanned
    assert hits == []


def test_long_references_have_contents():
    for path in sorted(SKILLS.glob("*/references/*.md")):
        if path.parent.parent.name.startswith("scenario-blender-"):
            continue  # vendored unchanged from scenario-labs/skills (MIT)
        text = path.read_text(encoding="utf-8")
        if len(text.splitlines()) > 100:
            assert re.search(r"^#{2,3} Contents\s*$", text, re.M), f"{path.name} needs a contents section"


def test_no_personal_content_in_root_readme():
    readme = PLUGIN.parent.parent / "README.md"
    assert readme.is_file() and readme.stat().st_size > 0
    text = readme.read_text(encoding="utf-8").lower()
    assert [w for w in FORBIDDEN if w in text] == []


SKIP_SUFFIXES = {".png", ".jpg", ".mp4", ".wav", ".blend", ".pyc", ".ttf", ".otf", ".woff2"}


def _text_files(base):
    for path in sorted(base.rglob("*")):
        if (path.is_file() and path.suffix not in SKIP_SUFFIXES
                and not any(part.startswith(".") or part == "__pycache__" for part in path.relative_to(base).parts)):
            yield path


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
