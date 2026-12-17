import json
from pathlib import Path

import pytest

from ankify.chrome_extension import text_input as ti


def _entry(text: str, added_at: str, edited_at: str | None = None) -> dict:
    return {"text": text, "added_at": added_at, "edited_at": edited_at}


def _write_file(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = {
        "schema": 1,
        "written_at": "2026-10-31T10:00:00.000Z",
        "text_count": len(entries),
        "texts": entries,
    }
    path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")


HERZEN = _entry("sich etwas zu Herzen nehmen", "2026-10-30T09:00:00.000Z")
BOTHER = _entry("Don't let it bother you!", "2026-10-29T09:00:00.000Z")
TRAIN = _entry(
    "Der Zug hat Verspätung,\nweil der Lokführer krank ist.",
    "2026-10-31T09:00:00.000Z",
    "2026-10-31T09:30:00.000Z",
)


@pytest.fixture
def directory(tmp_path: Path) -> Path:
    return tmp_path / "Downloads" / "ankify"


@pytest.fixture
def processed_file(tmp_path: Path) -> Path:
    return tmp_path / "ankify" / "processed_text_input.json"


def test_read_text_input_file_returns_texts_and_skips_empty_ones(directory):
    path = directory / "text-input-one.json"
    _write_file(
        path,
        [TRAIN, _entry("   ", "2026-10-31T09:00:00.000Z"), _entry("  padded  ", "")],
    )

    texts = ti.read_text_input_file(path)

    assert texts == [
        ti.InputText(
            text=TRAIN["text"], added_at=TRAIN["added_at"], edited_at=TRAIN["edited_at"]
        ),
        ti.InputText(text="padded", added_at="", edited_at=None),
    ]


@pytest.mark.parametrize(
    "content, message",
    [
        ("not json", "Cannot read text input file"),
        ("[]", "does not contain a JSON object"),
        ('{"schema": 2, "texts": []}', "has schema 2"),
        ('{"schema": 1}', "has no 'texts' list"),
        ('{"schema": 1, "texts": ["text"]}', "entry 0 has no 'text' string"),
        ('{"schema": 1, "texts": [{"added_at": "x"}]}', "entry 0 has no 'text' string"),
    ],
)
def test_read_text_input_file_rejects_invalid_files(directory, content, message):
    path = directory / "text-input-bad.json"
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ti.TextInputError, match=message):
        ti.read_text_input_file(path)


def test_read_all_text_input_files_returns_the_texts_of_each_file(directory):
    _write_file(directory / "text-input-profile-a.json", [HERZEN, BOTHER])
    _write_file(directory / "text-input-profile-b.json", [TRAIN, BOTHER])

    files = ti.read_all_text_input_files(directory)

    assert {
        file_name: [item.text for item in items] for file_name, items in files.items()
    } == {
        "text-input-profile-a.json": [HERZEN["text"], BOTHER["text"]],
        "text-input-profile-b.json": [TRAIN["text"], BOTHER["text"]],
    }


def test_merge_text_input_files_sorts_oldest_first_without_duplicates(directory):
    _write_file(directory / "text-input-profile-a.json", [HERZEN, BOTHER])
    # The second Chrome profile has the same text and one more.
    _write_file(directory / "text-input-profile-b.json", [TRAIN, BOTHER])

    texts = ti.merge_text_input_files(ti.read_all_text_input_files(directory))

    assert [item.text for item in texts] == [
        BOTHER["text"],
        HERZEN["text"],
        TRAIN["text"],
    ]


def test_read_all_text_input_files_without_files_returns_nothing(directory):
    assert ti.read_all_text_input_files(directory) == {}

    directory.mkdir(parents=True)
    (directory / "google-translate-a.json").write_text("{}", encoding="utf-8")
    assert ti.read_all_text_input_files(directory) == {}


def test_read_all_text_input_files_fails_when_one_file_is_broken(directory):
    _write_file(directory / "text-input-good.json", [HERZEN])
    (directory / "text-input-broken.json").write_text("{", encoding="utf-8")

    with pytest.raises(ti.TextInputError, match="text-input-broken.json"):
        ti.read_all_text_input_files(directory)


def test_take_new_texts_returns_everything_once(directory, processed_file):
    _write_file(directory / "text-input-a.json", [HERZEN, BOTHER])

    first = ti.take_new_texts(directory, processed_file)
    second = ti.take_new_texts(directory, processed_file)

    assert [item.text for item in first.new_texts] == [BOTHER["text"], HERZEN["text"]]
    assert first.total_texts == 2
    assert first.text_input_files == 1
    assert second.new_texts == []
    assert second.total_texts == 2

    processed = json.loads(processed_file.read_text(encoding="utf-8"))
    assert processed == {
        "schema": 1,
        "files": {"text-input-a.json": sorted([BOTHER["text"], HERZEN["text"]])},
    }


def test_take_new_texts_returns_only_texts_added_since_last_call(
    directory, processed_file
):
    _write_file(directory / "text-input-a.json", [BOTHER])
    ti.take_new_texts(directory, processed_file)

    _write_file(directory / "text-input-a.json", [TRAIN, HERZEN, BOTHER])
    result = ti.take_new_texts(directory, processed_file)

    assert [item.text for item in result.new_texts] == [HERZEN["text"], TRAIN["text"]]


def test_take_new_texts_forgets_deleted_texts(directory, processed_file):
    _write_file(directory / "text-input-a.json", [HERZEN, BOTHER])
    ti.take_new_texts(directory, processed_file)

    # The app user deleted every text in the extension.
    _write_file(directory / "text-input-a.json", [])
    cleared = ti.take_new_texts(directory, processed_file)
    assert cleared.new_texts == []
    assert cleared.total_texts == 0
    assert json.loads(processed_file.read_text(encoding="utf-8"))["files"] == {}

    # The same text added again is new again.
    _write_file(directory / "text-input-a.json", [HERZEN])
    again = ti.take_new_texts(directory, processed_file)
    assert [item.text for item in again.new_texts] == [HERZEN["text"]]


def test_take_new_texts_keeps_the_texts_of_a_missing_file(directory, processed_file):
    file_a = directory / "text-input-a.json"
    file_b = directory / "text-input-b.json"
    _write_file(file_a, [HERZEN])
    _write_file(file_b, [BOTHER, TRAIN])
    first = ti.take_new_texts(directory, processed_file)
    assert len(first.new_texts) == 3

    # The file of the second Chrome profile is gone: deleted by hand, or the
    # extension in that profile has not written it yet. Its texts stay processed.
    file_b.unlink()
    without_b = ti.take_new_texts(directory, processed_file)
    assert without_b.new_texts == []
    assert without_b.total_texts == 1
    assert ti.load_processed_texts(processed_file) == {
        "text-input-a.json": {HERZEN["text"]},
        "text-input-b.json": {BOTHER["text"], TRAIN["text"]},
    }

    # The file is back with one more text. Only that text is new.
    _write_file(file_b, [BOTHER, TRAIN, _entry("neu", "2026-11-01T09:00:00.000Z")])
    back = ti.take_new_texts(directory, processed_file)
    assert [item.text for item in back.new_texts] == ["neu"]


def test_take_new_texts_forgets_a_text_only_when_no_present_file_lists_it(
    directory, processed_file
):
    file_a = directory / "text-input-a.json"
    file_b = directory / "text-input-b.json"
    _write_file(file_a, [BOTHER, HERZEN])
    _write_file(file_b, [BOTHER])
    ti.take_new_texts(directory, processed_file)

    # Deleted in profile a, still in profile b, then added in a again.
    _write_file(file_a, [HERZEN])
    ti.take_new_texts(directory, processed_file)
    _write_file(file_a, [HERZEN, BOTHER])
    assert ti.take_new_texts(directory, processed_file).new_texts == []

    # Deleted in both profiles, then added in profile a again.
    _write_file(file_a, [HERZEN])
    _write_file(file_b, [])
    ti.take_new_texts(directory, processed_file)
    _write_file(file_a, [HERZEN, BOTHER])
    again = ti.take_new_texts(directory, processed_file)
    assert [item.text for item in again.new_texts] == [BOTHER["text"]]


def test_take_new_texts_treats_an_edited_text_as_new(directory, processed_file):
    _write_file(directory / "text-input-a.json", [BOTHER])
    ti.take_new_texts(directory, processed_file)

    edited = _entry(
        "Don't let it bother you.", BOTHER["added_at"], "2026-10-31T09:00:00.000Z"
    )
    _write_file(directory / "text-input-a.json", [edited])
    result = ti.take_new_texts(directory, processed_file)

    assert [item.text for item in result.new_texts] == ["Don't let it bother you."]
    assert json.loads(processed_file.read_text(encoding="utf-8"))["files"] == {
        "text-input-a.json": ["Don't let it bother you."]
    }


def test_take_new_texts_does_not_touch_processed_set_when_files_are_missing(
    directory, processed_file
):
    processed = {"text-input-a.json": {"kept"}}
    ti.save_processed_texts(processed_file, processed)

    result = ti.take_new_texts(directory, processed_file)

    assert result == ti.NewTextsResult(new_texts=[], total_texts=0, text_input_files=0)
    assert ti.load_processed_texts(processed_file) == processed


def test_load_processed_texts_without_file_returns_nothing(processed_file):
    assert ti.load_processed_texts(processed_file) == {}


@pytest.mark.parametrize(
    "content, message",
    [
        ("{", "Cannot read processed texts file"),
        ('{"schema": 2, "files": {}}', "schema 2 is not 1"),
        ('{"schema": 1}', "'files'"),
    ],
)
def test_load_processed_texts_rejects_broken_file(processed_file, content, message):
    processed_file.parent.mkdir(parents=True)
    processed_file.write_text(content, encoding="utf-8")

    with pytest.raises(ti.TextInputError, match=message):
        ti.load_processed_texts(processed_file)


def test_format_markdown_list_numbers_texts_and_indents_extra_lines():
    texts = [
        ti.InputText("Schadenfreude", "", None),
        ti.InputText(
            "Der Zug hat Verspätung,\nweil der Lokführer krank ist.", "", None
        ),
    ]

    assert ti.format_markdown_list(texts).splitlines() == [
        "1. Schadenfreude",
        "2. Der Zug hat Verspätung,",
        "   weil der Lokführer krank ist.",
    ]
    assert ti.format_markdown_list([]) == ""
