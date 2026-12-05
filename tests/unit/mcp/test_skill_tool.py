import re
from importlib import resources

import pytest

from ankify.mcp import skill_tool


def _skill_file_text(path: str) -> str:
    return (
        resources.files("ankify.resources")
        .joinpath("skills", skill_tool.SKILL_NAME, *path.split("/"))
        .read_text(encoding="utf-8")
    )


def test_reference_file_paths_are_sorted_and_cover_the_references_folder():
    paths = skill_tool.reference_file_paths()

    assert paths == sorted(paths)
    assert all(path.startswith("references/") for path in paths)
    assert "references/all-supported-languages.md" in paths
    assert "references/note-type-basic.md" in paths
    assert "references/note-type-basic-and-reversed.md" in paths
    assert "references/language-specific-instructions/German.md" in paths
    assert skill_tool.MAIN_FILE not in paths


def test_every_reference_file_named_in_the_skill_exists():
    # The model passes the paths it reads in the skill text to the tool, so each
    # path in the text must be an allowed value of the tool.
    allowed = skill_tool.reference_file_paths()

    for file in [skill_tool.MAIN_FILE, *allowed]:
        named = re.findall(r"references/[A-Za-z0-9_/-]+\.md", _skill_file_text(file))
        assert set(named) <= set(allowed), file


def test_hidden_files_are_not_reference_files(tmp_path):
    (tmp_path / "nested").mkdir()
    (tmp_path / "b.md").write_text("b", encoding="utf-8")
    (tmp_path / ".DS_Store").write_text("", encoding="utf-8")
    (tmp_path / "nested" / "a.md").write_text("a", encoding="utf-8")
    (tmp_path / "nested" / ".hidden.md").write_text("", encoding="utf-8")

    paths = skill_tool._file_paths_below(tmp_path, "references")

    assert sorted(paths) == ["references/b.md", "references/nested/a.md"]


def test_main_file_says_how_to_read_the_reference_files():
    text = skill_tool.read_main_file()

    assert text.startswith('<file path="SKILL.md">\n')
    assert _skill_file_text(skill_tool.MAIN_FILE).strip() in text
    after_the_file = text.split("</file>")[-1]
    assert skill_tool.SKILL_TOOL_NAME in after_the_file
    assert "reference_files" in after_the_file


def test_reference_files_come_once_and_in_the_requested_order():
    russian = "references/language-specific-instructions/Russian.md"
    chinese = "references/language-specific-instructions/Chinese.md"

    text = skill_tool.read_reference_files([russian, chinese, russian])

    assert text == (
        f'<file path="{russian}">\n{_skill_file_text(russian).strip()}\n</file>'
        "\n\n"
        f'<file path="{chinese}">\n{_skill_file_text(chinese).strip()}\n</file>'
    )


@pytest.mark.parametrize(
    "path",
    [
        "SKILL.md",
        "references/../SKILL.md",
        "../language_aliases.json",
        "references/missing.md",
        "references/language-specific-instructions",
    ],
)
def test_a_path_outside_the_reference_files_is_rejected(path):
    with pytest.raises(ValueError, match="Not a reference file of the skill"):
        skill_tool.read_reference_files(["references/all-supported-languages.md", path])
