"""The source never reads or writes text with the system's own encoding: on Windows that is often a code page, so
a film's file reads wrongly, or fails, on one machine and not on another. Found by reading the source with ast."""
import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "plugins" / "story-shorts" / "src"
RUNNERS = {"run", "Popen", "check_output", "check_call"}


def _set(node) -> bool:
    """Whether an argument is given and may be true: missing, None and False are not."""
    return node is not None and not (isinstance(node, ast.Constant) and not node.value)


def _lacks_encoding(call: ast.Call) -> bool:
    """Whether `call` reads or writes text and names no encoding."""
    kw = {k.arg: k.value for k in call.keywords}

    def arg(name, at):
        return kw.get(name, call.args[at] if len(call.args) > at else None)

    f = call.func
    name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
    owner = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None
    if isinstance(f, ast.Attribute) and name in ("read_text", "write_text"):
        return not _set(arg("encoding", 0 if name == "read_text" else 1))
    if name == "open" and (isinstance(f, ast.Name) or owner == "io"):
        mode = arg("mode", 1)
        binary = isinstance(mode, ast.Constant) and "b" in str(mode.value)
        return not binary and not _set(arg("encoding", 3))
    if name in RUNNERS and (owner == "subprocess" or isinstance(f, ast.Name)):
        text = any(_set(kw.get(k)) for k in ("text", "universal_newlines", "errors"))
        return text and not _set(kw.get("encoding"))
    return False


def _bad_lines(source: str) -> list[int]:
    return sorted(n.lineno for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call) and _lacks_encoding(n))


@pytest.mark.parametrize("source", [
    "p.read_text()", "p.read_text(errors='replace')", "p.read_text(encoding=None)", "p.write_text(s)",
    "Path('a').write_text(s, errors='strict')", "open(p)", "open(p, 'w')", "open(p, mode='a')", "io.open(p, 'r')",
    "open(p, mode)", "subprocess.run(c, text=True)", "subprocess.Popen(c, universal_newlines=True)",
    "subprocess.check_output(c, errors='replace')", "subprocess.check_call(c, text=flag)",
    "from subprocess import run\nrun(c, text=True)",
])
def test_the_scan_finds_text_with_no_encoding(source):
    assert _bad_lines(source) == [source.count("\n") + 1]


@pytest.mark.parametrize("source", [
    "p.read_text(encoding='utf-8')", "p.read_text('utf-8')", "p.write_text(s, encoding='utf-8')",
    "p.write_text(s, 'utf-8')", "open(p, encoding='utf-8')", "open(p, 'w', -1, 'utf-8')", "open(p, 'rb')",
    "io.open(p, mode='wb')", "os.open(p, os.O_RDONLY)", "Image.open(p)", "subprocess.run(c)",
    "subprocess.run(c, text=False)", "subprocess.run(c, text=True, encoding='utf-8')",
    "subprocess.run(c, errors='replace', encoding='utf-8')",
])
def test_the_scan_passes_binary_and_named_encodings(source):
    assert _bad_lines(source) == []


def test_the_source_names_the_encoding_of_all_text():
    files = sorted(SRC.rglob("*.py"))
    assert files
    bad = [f"{f.relative_to(SRC).as_posix()}:{n}" for f in files for n in _bad_lines(f.read_text(encoding="utf-8"))]
    assert bad == [], "name the encoding (encoding=\"utf-8\")"
