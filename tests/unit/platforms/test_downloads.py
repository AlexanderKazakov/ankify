import json
from pathlib import Path

import pytest

from ankify.platforms import downloads


@pytest.fixture
def computer(monkeypatch, tmp_path):
    """A home folder with translated Downloads and one Chrome installation."""
    home = tmp_path / "home"

    class FakePlatform:
        reported: Path | None = home / "Загрузки"

        def downloads_folder(self):
            return self.reported

        def chrome_data_folders(self):
            return [home / "missing", home / "chrome"]

    platform = FakePlatform()
    monkeypatch.setattr(downloads, "current_platform", lambda: platform)
    monkeypatch.setattr(Path, "home", lambda: home)
    platform.home = home
    return platform


def write_chrome_preferences(home: Path, profile: str, text: str) -> None:
    folder = home / "chrome" / profile
    folder.mkdir(parents=True)
    (folder / "Preferences").write_text(text, encoding="utf-8")


def test_candidates_in_the_order_of_likelihood(computer, tmp_path):
    chrome_folder = tmp_path / "from chrome"
    write_chrome_preferences(
        computer.home,
        "Default",
        json.dumps({"download": {"default_directory": str(chrome_folder)}}),
    )

    assert list(downloads.candidate_ankify_folders()) == [
        computer.home / "Загрузки" / "ankify",
        computer.home / "Downloads" / "ankify",
        chrome_folder / "ankify",
    ]
    assert downloads.ankify_folder() == computer.home / "Загрузки" / "ankify"


def test_candidates_have_no_repeats(computer):
    computer.reported = computer.home / "Downloads"

    assert list(downloads.candidate_ankify_folders()) == [
        computer.home / "Downloads" / "ankify"
    ]


def test_default_folder_is_used_when_the_system_reports_none(computer):
    computer.reported = None

    assert downloads.ankify_folder() == computer.home / "Downloads" / "ankify"


@pytest.mark.parametrize(
    "preferences",
    [
        "{",
        "[]",
        "{}",
        '{"download": {}}',
        '{"download": {"default_directory": 1}}',
        '{"download": {"default_directory": "relative"}}',
    ],
)
def test_unusable_chrome_preferences_are_skipped(computer, preferences):
    write_chrome_preferences(computer.home, "Default", preferences)

    assert len(list(downloads.candidate_ankify_folders())) == 2
