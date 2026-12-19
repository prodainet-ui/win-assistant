"""Автообновление: проверка новой версии в GitHub Releases, скачивание и запуск установщика.

Источник обновлений один — github.com/prodainet-ui/win-assistant. Установщик скачивается
только по ссылке из этого репозитория, размер и SHA-256 (если GitHub его сообщает) проверяются.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

REPO = "prodainet-ui/win-assistant"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
ALLOWED_DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
SETUP_ASSET = "WinAssistant-Setup.exe"
SILENT_ARGS = ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"]

HttpGet = Callable[[str], bytes]
HttpStream = Callable[[str], Any]  # объект с .read(n) и контекстным менеджером


class UpdateError(Exception):
    """Ошибка проверки или скачивания обновления."""


@dataclass
class UpdateInfo:
    version: str
    tag: str
    page_url: str
    setup_url: str
    setup_size: int
    setup_sha256: str  # пусто, если GitHub не сообщил хеш


def parse_version(text: str) -> tuple[int, ...]:
    """«v1.2.0-7» / «Помощник Windows 1.2.0» / «1.2» → (1, 2, 0). Номер сборки после «-» не учитывается."""
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    if not m:
        return ()
    return tuple(int(g) if g is not None else 0 for g in m.groups())


def is_newer(candidate: str, current: str) -> bool:
    cand, cur = parse_version(candidate), parse_version(current)
    return bool(cand) and cand > cur


def _user_agent() -> str:
    from assistant import __version__

    return f"WinAssistant/{__version__}"


def _default_get(url: str) -> bytes:
    req = urllib.request.Request(
        url, headers={"User-Agent": _user_agent(), "Accept": "application/vnd.github+json"}
    )
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 — только https-адреса GitHub
        return resp.read()


def _default_stream(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": _user_agent()})
    return urllib.request.urlopen(req, timeout=30)  # noqa: S310


def check_for_update(current_version: str, http_get: HttpGet | None = None) -> UpdateInfo | None:
    """Возвращает сведения о новой версии или None, если обновлений нет."""
    get = http_get or _default_get
    try:
        data = json.loads(get(LATEST_API).decode("utf-8"))
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError(f"Не удалось проверить обновления: {exc}") from exc
    if not isinstance(data, dict):
        raise UpdateError("GitHub вернул неожиданный ответ.")

    tag = str(data.get("tag_name") or "")
    version_src = tag or str(data.get("name") or "")
    if not is_newer(version_src, current_version):
        return None

    asset = next(
        (a for a in data.get("assets") or [] if isinstance(a, dict) and a.get("name") == SETUP_ASSET),
        None,
    )
    if asset is None:
        return None  # сборка ещё не готова — проверим в следующий раз
    url = str(asset.get("browser_download_url") or "")
    if not url.startswith(ALLOWED_DOWNLOAD_PREFIX):
        raise UpdateError("Ссылка на установщик ведёт не в репозиторий приложения — обновление отклонено.")
    digest = str(asset.get("digest") or "")
    sha = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else ""
    version = ".".join(str(p) for p in parse_version(version_src))
    return UpdateInfo(
        version=version,
        tag=tag,
        page_url=str(data.get("html_url") or RELEASES_PAGE),
        setup_url=url,
        setup_size=int(asset.get("size") or 0),
        setup_sha256=sha,
    )


def download_update(
    info: UpdateInfo,
    dest_dir: Path | None = None,
    *,
    http_stream: HttpStream | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Скачивает установщик во временную папку и проверяет размер и SHA-256."""
    if not info.setup_url.startswith(ALLOWED_DOWNLOAD_PREFIX):
        raise UpdateError("Недопустимая ссылка на установщик.")
    folder = dest_dir or Path(os.environ.get("TEMP") or Path.home()) / "WinAssistant-update"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"WinAssistant-Setup-{info.version}.exe"
    partial = target.with_suffix(".part")

    sha = hashlib.sha256()
    received = 0
    stream = (http_stream or _default_stream)(info.setup_url)
    try:
        with stream as resp, open(partial, "wb") as out:
            while True:
                block = resp.read(256 * 1024)
                if not block:
                    break
                out.write(block)
                sha.update(block)
                received += len(block)
                if progress:
                    progress(received, info.setup_size)
    except Exception as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"Не удалось скачать обновление: {exc}") from exc

    if info.setup_size and received != info.setup_size:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"Файл скачан не полностью ({received} из {info.setup_size} байт).")
    if info.setup_sha256 and sha.hexdigest() != info.setup_sha256:
        partial.unlink(missing_ok=True)
        raise UpdateError("Контрольная сумма установщика не совпала — файл повреждён или подменён.")
    partial.replace(target)
    return target


def installed_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Programs" / "WinAssistant"


def is_installed_build(executable: str | None = None, frozen: bool | None = None) -> bool:
    """True — программа поставлена установщиком (её можно обновить автоматически).
    False — портативный exe или запуск из исходников (обновление вручную со страницы релизов)."""
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if not is_frozen:
        return False
    exe = Path(executable or sys.executable)
    try:
        return os.path.normcase(str(exe.resolve().parent)) == os.path.normcase(str(installed_dir().resolve()))
    except OSError:
        return False


def launch_installer(path: Path, popen: Callable[..., Any] = subprocess.Popen) -> None:
    """Запускает установщик в тихом режиме; он закроет программу, обновит её и запустит снова."""
    popen([str(path), *SILENT_ARGS], close_fds=True)
