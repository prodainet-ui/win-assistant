"""Безопасный запуск готовых скриптов PowerShell из assistant/ps/*.ps1 через -File."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from assistant.safety import SafetyError

SCRIPT_NAME_RE = re.compile(r"^[a-z0-9_]+\.ps1$")
PARAM_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,31}$")


class PowerShellError(Exception):
    """Ошибка выполнения скрипта PowerShell."""


def get_ps_dir() -> Path:
    """Возвращает каталог со встроенными .ps1-скриптами (учитывает PyInstaller)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return (Path(sys._MEIPASS) / "assistant" / "ps").resolve()
    return (Path(__file__).resolve().parent / "ps").resolve()


def as_list(value: Any) -> list[Any]:
    """Нормализует результат ConvertTo-Json из PowerShell 5.1 в Python list."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    return [value]


class PowerShellRunner:
    """Запускает исключительно проверенные .ps1-скрипты из assistant/ps/ через -File."""

    def __init__(self, ps_dir: Path | None = None, default_timeout: int = 60) -> None:
        self.ps_dir: Path = (ps_dir or get_ps_dir()).resolve()
        self.default_timeout: int = default_timeout

    def resolve_script(self, script_name: str) -> Path:
        """Разрешает имя .ps1 и гарантирует, что файл лежит строго внутри assistant/ps/."""
        if not isinstance(script_name, str) or not SCRIPT_NAME_RE.fullmatch(script_name):
            raise SafetyError(f"Недопустимое имя скрипта PowerShell: {script_name!r}")
        candidate = (self.ps_dir / script_name).resolve()
        if candidate.parent != self.ps_dir or not candidate.is_file():
            raise SafetyError(f"Скрипт не найден в assistant/ps/: {script_name!r}")
        return candidate

    def build_argv(
        self,
        script_name: str,
        params: dict[str, str | int] | None = None,
    ) -> list[str]:
        script_path = self.resolve_script(script_name)
        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
        ]
        if params:
            for key, val in params.items():
                if val is None:
                    continue
                if not PARAM_NAME_RE.fullmatch(key):
                    raise SafetyError(f"Недопустимое имя параметра PowerShell: {key!r}")
                cmd.extend([f"-{key}", str(val)])
        return cmd

    def format_command_preview(
        self,
        script_name: str,
        params: dict[str, str | int] | None = None,
        stdin_summary: str | None = None,
    ) -> str:
        argv = self.build_argv(script_name, params)
        rendered: list[str] = []
        for token in argv:
            if " " in token or "\t" in token:
                rendered.append(f'"{token}"')
            else:
                rendered.append(token)
        line = " ".join(rendered)
        if stdin_summary:
            line += f"\n# stdin: {stdin_summary}"
        return line

    def run_script(
        self,
        script_name: str,
        params: dict[str, str | int] | None = None,
        stdin_data: Any = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        cmd = self.build_argv(script_name, params)
        input_str: str | None = None
        if stdin_data is not None:
            input_str = json.dumps(stdin_data, ensure_ascii=False)

        effective_timeout = self.default_timeout if timeout is None else timeout
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                cmd,
                input=input_str,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=effective_timeout,
                creationflags=creationflags,
            )
        except subprocess.TimeoutExpired as exc:
            raise PowerShellError(
                f"Превышено время ожидания скрипта {script_name} ({effective_timeout} с)."
            ) from exc
        except OSError as exc:
            raise PowerShellError(f"Не удалось запустить powershell.exe: {exc}") from exc

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise PowerShellError(
                err or f"Скрипт {script_name} завершился с кодом {proc.returncode}."
            )

        out = (proc.stdout or "").strip()
        if not out:
            return {}
        try:
            parsed = json.loads(out)
        except json.JSONDecodeError as exc:
            raise PowerShellError(
                f"Некорректный JSON-ответ от {script_name}: {out[:300]}"
            ) from exc
        if isinstance(parsed, dict):
            return parsed
        return {"items": parsed}
