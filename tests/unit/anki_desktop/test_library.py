import subprocess
import sys
from pathlib import Path

import pytest

from ankify.anki_desktop import library
from ankify.anki_desktop.errors import AnkiDesktopError
from ankify.platforms import current_platform


@pytest.fixture
def fake_uv(monkeypatch, tmp_path):
    """Creates the files of an environment without a download."""
    calls: list[list[str]] = []

    def run_uv(arguments):
        calls.append([str(item) for item in arguments])
        if arguments[0] == "venv":
            folder = Path(arguments[-1])
            python = current_platform().environment_python(folder)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.touch()
            home = tmp_path / "interpreter"
            home.mkdir(exist_ok=True)
            (folder / "pyvenv.cfg").write_text(f"home = {home}\n", encoding="utf-8")

    monkeypatch.setattr(library, "LIBRARY_FOLDER", tmp_path / "anki-library")
    monkeypatch.setattr(library, "_run_uv", run_uv)
    return calls


def test_library_is_installed_once_in_the_version_of_anki(fake_uv):
    first = library.library_python("26.11")
    second = library.library_python("26.11")

    assert first == second
    assert first.exists()
    assert [call[0] for call in fake_uv] == ["venv", "pip"]
    assert fake_uv[1][-1] == "anki==26.11"
    assert "--exclude-newer" in fake_uv[1]


def test_library_of_the_previous_anki_version_is_deleted(fake_uv):
    old = library.library_python("25.09.4")
    foreign_folder = library.LIBRARY_FOLDER / "something else"
    foreign_folder.mkdir()

    new = library.library_python("26.11")

    assert new.exists()
    assert not old.exists()
    assert foreign_folder.exists()


def test_library_is_installed_again_after_an_interrupted_installation(
    fake_uv, monkeypatch
):
    run_uv = library._run_uv

    def failing_download(arguments):
        if arguments[0] == "pip":
            raise AnkiDesktopError("offline")
        run_uv(arguments)

    monkeypatch.setattr(library, "_run_uv", failing_download)
    with pytest.raises(AnkiDesktopError, match="offline"):
        library.library_python("26.11")

    monkeypatch.setattr(library, "_run_uv", run_uv)
    library.library_python("26.11")

    assert [call[0] for call in fake_uv] == ["venv", "venv", "pip"]


def test_library_is_installed_again_when_its_interpreter_is_gone(fake_uv, tmp_path):
    library.library_python("26.11")
    (tmp_path / "interpreter").rmdir()

    library.library_python("26.11")

    assert [call[0] for call in fake_uv] == ["venv", "pip", "venv", "pip"]


def run_script(monkeypatch, tmp_path, code: str) -> str:
    script = tmp_path / "script.py"
    script.write_text(code, encoding="utf-8")
    monkeypatch.setattr(library, "SCRIPT", script)
    return library.run_import_script(Path(sys.executable), ["argument"])


def test_script_output_is_returned(monkeypatch, tmp_path):
    output = run_script(monkeypatch, tmp_path, "import sys; print(sys.argv[1], 'ж')")

    assert output.strip() == "argument ж"


def test_script_does_not_see_credentials_and_python_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKIFY__PROVIDERS__AZURE__SUBSCRIPTION_KEY", "secret")
    monkeypatch.setenv("PYTHONPATH", "/somewhere")

    output = run_script(monkeypatch, tmp_path, "import os; print(sorted(os.environ))")

    assert "ANKIFY__" not in output
    assert "PYTHONPATH" not in output
    assert "PATH" in output


def test_crashed_script_without_output_is_an_error(monkeypatch, tmp_path):
    with pytest.raises(AnkiDesktopError, match="ModuleNotFoundError"):
        run_script(monkeypatch, tmp_path, "import a_missing_module")


def test_output_before_the_timeout_is_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(library, "SCRIPT_TIMEOUT_S", 2.0)

    output = run_script(
        monkeypatch,
        tmp_path,
        "import time; print('imported', flush=True); time.sleep(60)",
    )

    assert output.strip() == "imported"


def test_timeout_without_output_is_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(library, "SCRIPT_TIMEOUT_S", 0.5)

    with pytest.raises(AnkiDesktopError, match="did not finish"):
        run_script(monkeypatch, tmp_path, "import time; time.sleep(60)")


def test_failed_uv_command_reports_the_reason(monkeypatch):
    def failed_run(command, *, timeout_s):
        assert "--no-config" in command
        return subprocess.CompletedProcess(command, 1, "", "details\nerror: offline\n")

    monkeypatch.setattr(library, "_run", failed_run)

    with pytest.raises(AnkiDesktopError, match="error: offline"):
        library._run_uv(["venv"])
