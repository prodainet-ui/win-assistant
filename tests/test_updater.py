"""Автообновление: сравнение версий, разбор ответа GitHub, проверка скачанного файла."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from assistant import updater
from assistant.updater import UpdateError, UpdateInfo

SETUP_URL = "https://github.com/prodainet-ui/win-assistant/releases/download/v1.2.0-9/WinAssistant-Setup.exe"


def _release(tag: str = "v1.2.0-9", url: str = SETUP_URL, size: int = 5, digest: str = "") -> bytes:
    return json.dumps({
        "tag_name": tag,
        "name": "Помощник Windows 1.2.0",
        "html_url": "https://github.com/prodainet-ui/win-assistant/releases/tag/" + tag,
        "assets": [
            {"name": "WinAssistant.exe", "browser_download_url": url.replace("-Setup", ""), "size": 9},
            {"name": "WinAssistant-Setup.exe", "browser_download_url": url, "size": size, "digest": digest},
        ],
    }).encode()


@pytest.mark.parametrize(
    ("candidate", "current", "expected"),
    [
        ("v1.2.0-9", "1.1.0", True),
        ("v1.1.0-12", "1.1.0", False),  # тот же номер версии, другая сборка — не обновление
        ("v1.0.5-3", "1.1.0", False),
        ("v2.0", "1.9.9", True),
        ("windows", "1.0.0", False),  # тег без номера версии
    ],
)
def test_is_newer(candidate: str, current: str, expected: bool) -> None:
    assert updater.is_newer(candidate, current) is expected


def test_check_finds_newer_version_with_installer() -> None:
    info = updater.check_for_update("1.1.0", http_get=lambda url: _release(digest="sha256:ABC"))
    assert info is not None
    assert info.version == "1.2.0"
    assert info.setup_url == SETUP_URL
    assert info.setup_sha256 == "abc"


def test_check_returns_none_when_up_to_date() -> None:
    assert updater.check_for_update("1.2.0", http_get=lambda url: _release()) is None


def test_check_rejects_foreign_download_url() -> None:
    bad = "https://evil.example.com/WinAssistant-Setup.exe"
    with pytest.raises(UpdateError):
        updater.check_for_update("1.0.0", http_get=lambda url: _release(url=bad))


def test_check_network_error_becomes_update_error() -> None:
    def boom(url: str) -> bytes:
        raise OSError("нет сети")

    with pytest.raises(UpdateError):
        updater.check_for_update("1.0.0", http_get=boom)


def _info(payload: bytes, sha: str = "", size: int | None = None) -> UpdateInfo:
    return UpdateInfo(
        version="1.2.0", tag="v1.2.0-9", page_url="https://github.com/x",
        setup_url=SETUP_URL, setup_size=len(payload) if size is None else size, setup_sha256=sha,
    )


def test_download_verifies_sha256(tmp_path: Path) -> None:
    payload = b"MZ installer bytes"
    good = hashlib.sha256(payload).hexdigest()
    path = updater.download_update(_info(payload, good), tmp_path, http_stream=lambda url: io.BytesIO(payload))
    assert path.read_bytes() == payload
    assert path.name == "WinAssistant-Setup-1.2.0.exe"


def test_download_rejects_wrong_hash(tmp_path: Path) -> None:
    payload = b"tampered"
    with pytest.raises(UpdateError):
        updater.download_update(_info(payload, "0" * 64), tmp_path, http_stream=lambda url: io.BytesIO(payload))
    assert not list(tmp_path.glob("*.exe"))  # повреждённый файл не оставлен


def test_download_rejects_truncated_file(tmp_path: Path) -> None:
    payload = b"short"
    with pytest.raises(UpdateError):
        updater.download_update(_info(payload, size=999), tmp_path, http_stream=lambda url: io.BytesIO(payload))


def test_installed_build_detection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    exe_dir = tmp_path / "Programs" / "WinAssistant"
    exe_dir.mkdir(parents=True)
    assert updater.is_installed_build(str(exe_dir / "WinAssistant.exe"), frozen=True) is True
    assert updater.is_installed_build(str(tmp_path / "Downloads" / "WinAssistant.exe"), frozen=True) is False
    assert updater.is_installed_build(str(exe_dir / "WinAssistant.exe"), frozen=False) is False


def test_launch_installer_uses_silent_flags(tmp_path: Path) -> None:
    calls: list = []
    updater.launch_installer(tmp_path / "setup.exe", popen=lambda args, **kw: calls.append(args))
    assert calls[0][0].endswith("setup.exe")
    assert "/SILENT" in calls[0] and "/CLOSEAPPLICATIONS" in calls[0]
