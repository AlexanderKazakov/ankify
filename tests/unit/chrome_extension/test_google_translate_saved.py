import json
from pathlib import Path

import pytest

from ankify.chrome_extension import google_translate_saved as gts


def _row(
    source_language: str,
    target_language: str,
    source_text: str,
    target_text: str,
    saved_at: str,
) -> dict:
    return {
        "id": f"id-{source_text}",
        "source_language": source_language,
        "target_language": target_language,
        "source_text": source_text,
        "target_text": target_text,
        "saved_at": saved_at,
    }


def _key(row: dict) -> gts.PhraseKey:
    return (
        row["source_language"],
        row["target_language"],
        row["source_text"],
        row["target_text"],
    )


def _write_snapshot(
    path: Path, rows: list[dict], account: str | None = "a@b.c"
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = {
        "schema": 1,
        "account": account,
        "fetched_at": "2026-10-06T10:00:00.000Z",
        "row_count": len(rows),
        "rows": rows,
    }
    path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")


CAT = _row("ru", "en", "кошка", "cat", "2026-10-05T22:50:01.882Z")
EXCESS = _row("en", "ru", "excess", "избыток", "2026-10-04T12:37:01.219Z")
BOTHER = _row(
    "en",
    "ru",
    "Don't let it bother you!",
    "Не берите это в голову!",
    "2026-10-04T12:38:06.795Z",
)


@pytest.fixture
def snapshots_directory(tmp_path: Path) -> Path:
    return tmp_path / "Downloads" / "ankify"


@pytest.fixture
def processed_file(tmp_path: Path) -> Path:
    return tmp_path / "ankify" / "processed_saved_phrases.json"


def test_read_snapshot_file_returns_phrases_with_account(snapshots_directory):
    path = snapshots_directory / "google-translate-one.json"
    _write_snapshot(path, [CAT], account="person@example.com")

    phrases = gts.read_snapshot_file(path)

    assert phrases == [
        gts.SavedPhrase(
            source_language="ru",
            target_language="en",
            source_text="кошка",
            target_text="cat",
            saved_at="2026-10-05T22:50:01.882Z",
            account="person@example.com",
        )
    ]
    assert phrases[0].key == ("ru", "en", "кошка", "cat")


@pytest.mark.parametrize(
    "content, message",
    [
        ("not json", "Cannot read snapshot file"),
        ("[]", "does not contain a JSON object"),
        ('{"schema": 2, "rows": []}', "has schema 2"),
        ('{"schema": 1}', "has no 'rows' list"),
        ('{"schema": 1, "rows": ["text"]}', "row 0 is not an object"),
        (
            '{"schema": 1, "rows": [{"source_language": "en"}]}',
            "row 0 has no text field",
        ),
    ],
)
def test_read_snapshot_file_rejects_invalid_files(
    snapshots_directory, content, message
):
    path = snapshots_directory / "google-translate-bad.json"
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")

    with pytest.raises(gts.SnapshotError, match=message):
        gts.read_snapshot_file(path)


def test_read_all_snapshots_returns_the_phrases_of_each_file(snapshots_directory):
    _write_snapshot(
        snapshots_directory / "google-translate-profile-a.json", [CAT, EXCESS]
    )
    _write_snapshot(
        snapshots_directory / "google-translate-profile-b.json", [EXCESS, BOTHER]
    )

    snapshots = gts.read_all_snapshots(snapshots_directory)

    assert {
        file_name: [phrase.source_text for phrase in phrases]
        for file_name, phrases in snapshots.items()
    } == {
        "google-translate-profile-a.json": ["кошка", "excess"],
        "google-translate-profile-b.json": ["excess", "Don't let it bother you!"],
    }


def test_merge_snapshots_sorts_oldest_first_without_duplicates(snapshots_directory):
    _write_snapshot(
        snapshots_directory / "google-translate-profile-a.json", [CAT, EXCESS]
    )
    # The second account saved the same phrase and one more.
    _write_snapshot(
        snapshots_directory / "google-translate-profile-b.json", [EXCESS, BOTHER]
    )

    phrases = gts.merge_snapshots(gts.read_all_snapshots(snapshots_directory))

    assert [phrase.source_text for phrase in phrases] == [
        "excess",
        "Don't let it bother you!",
        "кошка",
    ]


def test_read_all_snapshots_without_files_returns_nothing(snapshots_directory):
    assert gts.read_all_snapshots(snapshots_directory) == {}

    snapshots_directory.mkdir(parents=True)
    (snapshots_directory / "other.json").write_text("{}", encoding="utf-8")
    (snapshots_directory / "text-input-a.json").write_text("{}", encoding="utf-8")
    assert gts.read_all_snapshots(snapshots_directory) == {}


def test_read_all_snapshots_fails_when_one_file_is_broken(snapshots_directory):
    _write_snapshot(snapshots_directory / "google-translate-good.json", [CAT])
    (snapshots_directory / "google-translate-broken.json").write_text(
        "{", encoding="utf-8"
    )

    with pytest.raises(gts.SnapshotError, match="google-translate-broken.json"):
        gts.read_all_snapshots(snapshots_directory)


def test_take_new_phrases_returns_everything_once(snapshots_directory, processed_file):
    _write_snapshot(snapshots_directory / "google-translate-a.json", [CAT, EXCESS])

    first = gts.take_new_phrases(snapshots_directory, processed_file)
    second = gts.take_new_phrases(snapshots_directory, processed_file)

    assert [phrase.source_text for phrase in first.new_phrases] == ["excess", "кошка"]
    assert first.total_saved == 2
    assert first.snapshot_files == 1
    assert second.new_phrases == []
    assert second.total_saved == 2

    processed = json.loads(processed_file.read_text(encoding="utf-8"))
    assert processed == {
        "schema": 1,
        "files": {
            "google-translate-a.json": [
                ["en", "ru", "excess", "избыток"],
                ["ru", "en", "кошка", "cat"],
            ],
        },
    }


def test_take_new_phrases_returns_only_rows_added_since_last_call(
    snapshots_directory, processed_file
):
    _write_snapshot(snapshots_directory / "google-translate-a.json", [EXCESS])
    gts.take_new_phrases(snapshots_directory, processed_file)

    _write_snapshot(
        snapshots_directory / "google-translate-a.json", [CAT, EXCESS, BOTHER]
    )
    result = gts.take_new_phrases(snapshots_directory, processed_file)

    assert [phrase.source_text for phrase in result.new_phrases] == [
        "Don't let it bother you!",
        "кошка",
    ]


def test_take_new_phrases_forgets_rows_that_were_removed_from_google(
    snapshots_directory, processed_file
):
    _write_snapshot(snapshots_directory / "google-translate-a.json", [CAT, EXCESS])
    gts.take_new_phrases(snapshots_directory, processed_file)

    # The app user cleared the Saved list in Google Translate.
    _write_snapshot(snapshots_directory / "google-translate-a.json", [])
    cleared = gts.take_new_phrases(snapshots_directory, processed_file)
    assert cleared.new_phrases == []
    assert cleared.total_saved == 0
    assert json.loads(processed_file.read_text(encoding="utf-8"))["files"] == {}

    # The same phrase saved again is new again.
    _write_snapshot(snapshots_directory / "google-translate-a.json", [CAT])
    again = gts.take_new_phrases(snapshots_directory, processed_file)
    assert [phrase.source_text for phrase in again.new_phrases] == ["кошка"]


def test_take_new_phrases_keeps_the_phrases_of_a_missing_snapshot_file(
    snapshots_directory, processed_file
):
    file_a = snapshots_directory / "google-translate-a.json"
    file_b = snapshots_directory / "google-translate-b.json"
    _write_snapshot(file_a, [CAT])
    _write_snapshot(file_b, [EXCESS, BOTHER])
    first = gts.take_new_phrases(snapshots_directory, processed_file)
    assert len(first.new_phrases) == 3

    # The file of the second account is gone: deleted by hand, or the extension in
    # that Chrome profile has not written it yet. Its phrases stay processed.
    file_b.unlink()
    without_b = gts.take_new_phrases(snapshots_directory, processed_file)
    assert without_b.new_phrases == []
    assert without_b.total_saved == 1
    assert gts.load_processed_keys(processed_file) == {
        "google-translate-a.json": {_key(CAT)},
        "google-translate-b.json": {_key(EXCESS), _key(BOTHER)},
    }

    # The file is back with one more phrase. Only that phrase is new.
    retranslated = _row("ru", "en", "кошка", "a cat", "2026-10-06T09:00:00.000Z")
    _write_snapshot(file_b, [EXCESS, BOTHER, retranslated])
    back = gts.take_new_phrases(snapshots_directory, processed_file)
    assert [phrase.target_text for phrase in back.new_phrases] == ["a cat"]


def test_take_new_phrases_forgets_a_phrase_only_when_no_present_file_lists_it(
    snapshots_directory, processed_file
):
    file_a = snapshots_directory / "google-translate-a.json"
    file_b = snapshots_directory / "google-translate-b.json"
    _write_snapshot(file_a, [EXCESS, CAT])
    _write_snapshot(file_b, [EXCESS])
    gts.take_new_phrases(snapshots_directory, processed_file)

    # Removed from account a, still saved in account b, then saved in a again.
    _write_snapshot(file_a, [CAT])
    gts.take_new_phrases(snapshots_directory, processed_file)
    _write_snapshot(file_a, [CAT, EXCESS])
    assert gts.take_new_phrases(snapshots_directory, processed_file).new_phrases == []

    # Removed from both accounts, then saved in account a again.
    _write_snapshot(file_a, [CAT])
    _write_snapshot(file_b, [])
    gts.take_new_phrases(snapshots_directory, processed_file)
    _write_snapshot(file_a, [CAT, EXCESS])
    again = gts.take_new_phrases(snapshots_directory, processed_file)
    assert [phrase.source_text for phrase in again.new_phrases] == ["excess"]


def test_take_new_phrases_treats_the_whole_row_as_the_key(
    snapshots_directory, processed_file
):
    _write_snapshot(snapshots_directory / "google-translate-a.json", [CAT])
    gts.take_new_phrases(snapshots_directory, processed_file)

    # Same source text, different translation: a different phrase.
    retranslated = _row("ru", "en", "кошка", "a cat", "2026-10-06T09:00:00.000Z")
    _write_snapshot(
        snapshots_directory / "google-translate-a.json", [CAT, retranslated]
    )
    result = gts.take_new_phrases(snapshots_directory, processed_file)

    assert [phrase.target_text for phrase in result.new_phrases] == ["a cat"]


def test_take_new_phrases_does_not_touch_processed_set_when_snapshots_are_missing(
    snapshots_directory, processed_file
):
    processed = {"google-translate-a.json": {("ru", "en", "кошка", "cat")}}
    gts.save_processed_keys(processed_file, processed)

    result = gts.take_new_phrases(snapshots_directory, processed_file)

    assert result == gts.NewPhrasesResult(
        new_phrases=[], total_saved=0, snapshot_files=0
    )
    assert gts.load_processed_keys(processed_file) == processed


def test_load_processed_keys_without_file_returns_nothing(processed_file):
    assert gts.load_processed_keys(processed_file) == {}


@pytest.mark.parametrize(
    "content, message",
    [
        ("{", "Cannot read processed phrases file"),
        ('{"schema": 2, "files": {}}', "schema 2 is not 1"),
        ('{"schema": 1}', "'files'"),
    ],
)
def test_load_processed_keys_rejects_broken_file(processed_file, content, message):
    processed_file.parent.mkdir(parents=True)
    processed_file.write_text(content, encoding="utf-8")

    with pytest.raises(gts.SnapshotError, match=message):
        gts.load_processed_keys(processed_file)


@pytest.mark.parametrize(
    "code, name",
    [
        ("en", "English"),
        ("ru", "Russian"),
        ("zh-CN", "Chinese"),
        ("zh-TW", "Taiwanese"),
        ("pt-PT", "Portuguese European"),
        ("iw", "Hebrew"),
        ("English", "English"),
        ("xx", "xx"),
    ],
)
def test_language_name(code, name):
    assert gts.language_name(code) == name


def test_format_markdown_table_uses_language_names_and_escapes_cells():
    phrases = [
        gts.SavedPhrase("en", "ru", "a | b", "x\ny", "", None),
        gts.SavedPhrase("ru", "en", "кошка", "cat", "", None),
    ]

    table = gts.format_markdown_table(phrases)

    assert table.splitlines() == [
        "| Source language | Target language | Source text | Target text |",
        "|---|---|---|---|",
        "| English | Russian | a \\| b | x y |",
        "| Russian | English | кошка | cat |",
    ]
