import subprocess
import sys
from pathlib import Path

import pytest

from ankify import platforms
from ankify.platforms import base, linux, windows
from ankify.platforms.linux import Linux
from ankify.platforms.macos import MacOS
from ankify.platforms.windows import Windows


@pytest.mark.parametrize(
    ("name", "expected"),
    [("darwin", MacOS), ("win32", Windows), ("linux", Linux), ("freebsd14", Linux)],
)
def test_current_platform(monkeypatch, name, expected):
    monkeypatch.setattr(sys, "platform", name)

    assert type(platforms.current_platform()) is expected


def test_this_computer_is_supported():
    platform = platforms.current_platform()

    assert platform.anki_data_folders()
    assert platform.chrome_data_folders()
    downloads_folder = platform.downloads_folder()
    assert downloads_folder is None or downloads_folder.is_absolute()


# Linux
##########################################################################


def fake_xdg_user_dir(monkeypatch, output: str) -> None:
    def run(command, **kwargs):
        assert command == ["xdg-user-dir", "DOWNLOAD"]
        return subprocess.CompletedProcess(command, 0, output, "")

    monkeypatch.setattr(linux.subprocess, "run", run)


def test_linux_uses_the_translated_downloads_folder(monkeypatch):
    fake_xdg_user_dir(monkeypatch, "/home/person/Загрузки\n")

    assert Linux().downloads_folder() == Path("/home/person/Загрузки")


@pytest.mark.parametrize("output", ["", "\n", f"{Path.home()}\n"])
def test_linux_without_a_configured_downloads_folder(monkeypatch, output):
    fake_xdg_user_dir(monkeypatch, output)

    assert Linux().downloads_folder() is None


def test_linux_without_xdg_user_dir(monkeypatch):
    def run(command, **kwargs):
        raise FileNotFoundError(command[0])

    monkeypatch.setattr(linux.subprocess, "run", run)

    assert Linux().downloads_folder() is None


def test_linux_knows_the_flatpak_folder():
    folders = Linux().anki_data_folders()

    assert Path.home() / ".local/share/Anki2" in folders
    assert Path.home() / ".var/app/net.ankiweb.Anki/data/Anki2" in folders


@pytest.mark.parametrize("has_anki_command", [True, False])
def test_linux_opens_a_deck(monkeypatch, has_anki_command):
    commands: list[list[str]] = []

    def start_program(command):
        commands.append(command)
        return command[0] != "anki" or has_anki_command

    monkeypatch.setattr(linux, "start_program", start_program)

    assert Linux().open_deck_in_anki(Path("/decks/deck.apkg")) is True
    expected = [["anki", "/decks/deck.apkg"]]
    if not has_anki_command:
        expected.append(["xdg-open", "/decks/deck.apkg"])
    assert commands == expected


# Windows. `known_folder` itself only works on Windows.
##########################################################################


def test_windows_uses_the_folders_windows_reports(monkeypatch):
    moved = {
        windows.DOWNLOADS: Path("/d/Downloads"),
        windows.ROAMING_APP_DATA: Path("/d/Roaming"),
        windows.LOCAL_APP_DATA: Path("/d/Local"),
    }
    monkeypatch.setattr(windows, "known_folder", moved.get)

    assert Windows().downloads_folder() == Path("/d/Downloads")
    assert Windows().anki_data_folders() == [Path("/d/Roaming/Anki2")]
    assert Path("/d/Local/Google/Chrome/User Data") in Windows().chrome_data_folders()


def test_windows_falls_back_to_the_default_folders(monkeypatch):
    monkeypatch.setattr(windows, "known_folder", lambda folder_id: None)

    assert Windows().downloads_folder() is None
    assert Windows().anki_data_folders() == [Path.home() / "AppData/Roaming/Anki2"]


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_windows_knows_its_folders():
    for folder_id in (
        windows.DOWNLOADS,
        windows.ROAMING_APP_DATA,
        windows.LOCAL_APP_DATA,
    ):
        assert windows.known_folder(folder_id).is_absolute()


# Starting programs
##########################################################################


def test_start_program_reports_success_and_failure(monkeypatch):
    assert base.start_program([sys.executable, "-c", "pass"]) is True
    assert base.start_program([sys.executable, "-c", "raise SystemExit(3)"]) is False
    assert base.start_program(["a-program-that-does-not-exist"]) is False


def test_start_program_leaves_a_running_program_alone(monkeypatch):
    class RunningProcess:
        def __init__(self, command, **kwargs):
            pass

        def wait(self, timeout):
            raise subprocess.TimeoutExpired("anki", timeout)

        def kill(self):
            raise AssertionError("must not be stopped")

        terminate = kill

    monkeypatch.setattr(base.subprocess, "Popen", RunningProcess)

    assert base.start_program(["anki", "deck.apkg"]) is True
