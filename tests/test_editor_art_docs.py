"""Facts of the editor and art skills that would do harm if they went missing."""
from conftest import PLUGIN
from story_shorts import edit_ops


def _flat(rel: str) -> str:
    return " ".join((PLUGIN / "skills" / rel).read_text(encoding="utf-8").split())


def test_the_editor_skill_names_every_edit_key():
    editor = _flat("editor/SKILL.md")
    assert [k for k in edit_ops.EDIT_KEYS if f'"{k}":' not in editor] == []


def test_local_fixes_say_what_they_need_and_a_real_person_gets_no_generated_portrait():
    editor = _flat("editor/SKILL.md")
    assert "needs the optional local ComfyUI" in editor  # or an agent plans a slow-down it cannot run
    assert "Portrait and three-quarter view are crops, never generated" in _flat("art-designer/SKILL.md")
