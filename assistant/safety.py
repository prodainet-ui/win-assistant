"""Модуль безопасности: проверка путей, запрещённых процессов и входных данных."""

from __future__ import annotations

import os
import re
from pathlib import Path, PureWindowsPath


class SafetyError(Exception):
    """Базовое исключение нарушения политики безопасности."""


class PathNotAllowedError(SafetyError):
    """Путь находится вне разрешённых корней или в запрещённой области."""


class ProtectedProcessError(SafetyError):
    """Попытка завершить системный или защищённый процесс."""


class ValidationError(SafetyError):
    """Некорректное действие или параметры."""


PROTECTED_PROCESSES: frozenset[str] = frozenset(
    {
        "explorer",
        "svchost",
        "csrss",
        "winlogon",
        "lsass",
        "dwm",
        "services",
        "system",
        "registry",
        "smss",
        "wininit",
        "fontdrvhost",
        "sihost",
        "taskhostw",
        "conhost",
        "idle",
        "winassistant",
        "powershell",
        "pwsh",
        "cmd",
        "securityhealthsystray",
        "spoolsv",
        "audiodg",
        "wmiprvse",
        "searchindexer",
    }
)

FORBIDDEN_SEGMENT_NAMES: frozenset[str] = frozenset(
    {
        "$recycle.bin",
        "system volume information",
    }
)

_PROCESS_NAME_RE = re.compile(r"^[A-Za-z0-9._\- ]{1,64}$")
_UNEXPANDED_ENV_RE = re.compile(r"%[A-Za-z_][A-Za-z0-9_()]*%")


def default_forbidden_dirs() -> list[Path]:
    candidates = [
        r"C:\Windows",
        r"C:\Program Files",
        r"C:\Program Files (x86)",
        r"C:\ProgramData",
        os.environ.get("SystemRoot", ""),
        os.environ.get("WINDIR", ""),
        os.environ.get("ProgramFiles", ""),
        os.environ.get("ProgramFiles(x86)", ""),
        os.environ.get("ProgramData", ""),
    ]
    seen: set[str] = set()
    result: list[Path] = []
    for raw in candidates:
        if not raw or not raw.strip():
            continue
        p = Path(raw.strip()).resolve(strict=False)
        key = os.path.normcase(str(p))
        if key not in seen:
            seen.add(key)
            result.append(p)
    return result


def normalize_process_name(name: str) -> str:
    """Нормализует имя процесса: убирает пробелы и суффикс .exe."""
    cleaned = name.strip()
    if cleaned.lower().endswith(".exe"):
        cleaned = cleaned[:-4]
    return cleaned.strip()


def _is_within(child: Path, parent: Path) -> bool:
    child_norm = Path(os.path.normcase(str(child)))
    parent_norm = Path(os.path.normcase(str(parent)))
    return child_norm.is_relative_to(parent_norm)


def _is_drive_root(path: Path) -> bool:
    if not path.anchor:
        return False
    return os.path.normcase(str(path)) == os.path.normcase(str(Path(path.anchor)))


class SafetyPolicy:
    """Политика безопасности для путей и процессов."""

    def __init__(
        self,
        allowed_roots: list[Path | str],
        forbidden_dirs: list[Path | str] | None = None,
    ) -> None:
        self.forbidden_dirs: list[Path] = (
            [Path(p).resolve(strict=False) for p in forbidden_dirs]
            if forbidden_dirs is not None
            else default_forbidden_dirs()
        )
        self.allowed_roots: list[Path] = []
        for raw in allowed_roots:
            if not raw:
                continue
            expanded = os.path.expandvars(str(raw).strip())
            if not expanded:
                continue
            resolved = Path(expanded).resolve(strict=False)
            if _is_drive_root(resolved):
                continue
            if any(_is_within(resolved, fb) for fb in self.forbidden_dirs):
                continue
            self.allowed_roots.append(resolved)

    def validate_root_for_settings(self, raw_path: str | Path) -> Path:
        """Проверяет папку перед добавлением в список разрешённых корней в настройках."""
        raw_str = str(raw_path).strip()
        if not raw_str or "\x00" in raw_str:
            raise PathNotAllowedError("Пустой или недопустимый путь.")
        if raw_str.startswith(("\\\\", "//")):
            raise PathNotAllowedError("Сетевые (UNC) пути запрещены.")
        if ".." in PureWindowsPath(raw_str).parts or ".." in Path(raw_str).parts:
            raise PathNotAllowedError("Пути с '..' запрещены.")
        expanded = os.path.expandvars(raw_str)
        resolved = Path(expanded).resolve(strict=False)
        if _is_drive_root(resolved):
            raise PathNotAllowedError(f"Корень диска запрещён: {resolved}")
        for fb in self.forbidden_dirs:
            if _is_within(resolved, fb):
                raise PathNotAllowedError(f"Системная папка запрещена: {resolved}")
        if any(part.lower() in FORBIDDEN_SEGMENT_NAMES for part in resolved.parts):
            raise PathNotAllowedError(f"Системный каталог запрещён: {resolved}")
        return resolved

    def validate_path(self, raw_path: str | Path) -> Path:
        """Проверяет, что путь безопасен и находится внутри разрешённых корней."""
        if not isinstance(raw_path, (str, Path)):
            raise PathNotAllowedError("Путь должен быть строкой.")
        raw_str = str(raw_path).strip()
        if not raw_str:
            raise PathNotAllowedError("Путь не может быть пустым.")
        if "\x00" in raw_str:
            raise PathNotAllowedError("Путь содержит недопустимый нулевой байт.")
        if raw_str.startswith(("\\\\", "//")):
            raise PathNotAllowedError("Сетевые (UNC) пути запрещены.")
        if ".." in PureWindowsPath(raw_str).parts or ".." in Path(raw_str).parts:
            raise PathNotAllowedError(f"Обход директорий ('..') запрещён: {raw_str}")

        expanded = os.path.expandvars(raw_str)
        if _UNEXPANDED_ENV_RE.search(expanded) and not Path(expanded).exists():
            raise PathNotAllowedError(f"Неизвестная переменная окружения в пути: {raw_str}")

        resolved = Path(expanded).resolve(strict=False)

        if _is_drive_root(resolved):
            raise PathNotAllowedError(f"Корень диска запрещён: {resolved}")

        for part in resolved.parts:
            if part.lower() in FORBIDDEN_SEGMENT_NAMES:
                raise PathNotAllowedError(f"Доступ к системной папке запрещён: {resolved}")

        for fb in self.forbidden_dirs:
            if _is_within(resolved, fb):
                raise PathNotAllowedError(f"Путь находится в запрещённой папке: {resolved}")

        if not any(_is_within(resolved, root) for root in self.allowed_roots):
            raise PathNotAllowedError(f"Путь вне разрешённых корней: {resolved}")

        return resolved

    def is_protected_process(self, name: str) -> bool:
        """Возвращает True, если процесс защищён от закрытия."""
        base = normalize_process_name(name).lower()
        return base in PROTECTED_PROCESSES

    def validate_process_names(self, names: list[str]) -> list[str]:
        """Проверяет список имён процессов и отклоняет системные или опасные имена."""
        if not isinstance(names, list) or not names:
            raise ValidationError("Список имён процессов должен быть непустым.")
        seen: set[str] = set()
        result: list[str] = []
        for raw in names:
            if not isinstance(raw, str):
                raise ValidationError("Имя процесса должно быть строкой.")
            base = normalize_process_name(raw)
            if not base or not _PROCESS_NAME_RE.fullmatch(base):
                raise ValidationError(f"Недопустимое имя процесса: {raw!r}")
            low = base.lower()
            if low in PROTECTED_PROCESSES:
                raise ProtectedProcessError(
                    f"Системный процесс запрещено закрывать: {raw}"
                )
            if low not in seen:
                seen.add(low)
                result.append(base)
        return result
