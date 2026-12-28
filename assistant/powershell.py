"""Безопасный запуск готовых скриптов PowerShell из assistant/ps/*.ps1 через -File."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from assistant.safety import SafetyError

SCRIPT_NAME_RE = re.compile(r"^[a-z0-9_]+\.ps1$")
PARAM_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,31}$")


class PowerShellError(Exception):
    """Ошибка выполнения скрипта PowerShell."""


@dataclass
class RunRecord:
    """Сведения о запуске встроенного скрипта — для вкладки «Терминал»."""

    script_name: str
    command: str
    stdout: str = ""
    stderr: str = ""
    returncode: int | None = None
    error: str = ""
    duration: float = 0.0


RunListener = Callable[[RunRecord], None]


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
        self._listeners: list[RunListener] = []

    def add_listener(self, listener: RunListener) -> None:
        """Подписка на каждый запуск скрипта (вызывается из фонового потока)."""
        if listener not in self._listeners:
            self._listeners.append(listener)

    def remove_listener(self, listener: RunListener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _notify(self, record: RunRecord) -> None:
        for listener in list(self._listeners):
            try:
                listener(record)
            except Exception:  # noqa: BLE001 — журнал терминала не должен ломать действие
                pass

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
        stdin_summary: str | None = None
        if stdin_data is not None:
            input_str = json.dumps(stdin_data, ensure_ascii=False)
            stdin_summary = _summarize_stdin(stdin_data)
        record = RunRecord(
            script_name=script_name,
            command=self.format_command_preview(script_name, params, stdin_summary),
        )

        effective_timeout = self.default_timeout if timeout is None else timeout
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        started = time.monotonic()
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
            record.error = f"Превышено время ожидания скрипта {script_name} ({effective_timeout} с)."
            record.duration = time.monotonic() - started
            self._notify(record)
            raise PowerShellError(record.error) from exc
        except OSError as exc:
            record.error = f"Не удалось запустить powershell.exe: {exc}"
            record.duration = time.monotonic() - started
            self._notify(record)
            raise PowerShellError(record.error) from exc

        record.duration = time.monotonic() - started
        record.stdout = proc.stdout or ""
        record.stderr = proc.stderr or ""
        record.returncode = proc.returncode

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            record.error = err or f"Скрипт {script_name} завершился с кодом {proc.returncode}."
            self._notify(record)
            raise PowerShellError(record.error)

        out = (proc.stdout or "").strip()
        if not out:
            self._notify(record)
            return {}
        try:
            parsed = json.loads(out)
        except json.JSONDecodeError as exc:
            record.error = f"Некорректный JSON-ответ от {script_name}: {out[:300]}"
            self._notify(record)
            raise PowerShellError(record.error) from exc
        self._notify(record)
        if isinstance(parsed, dict):
            return parsed
        return {"items": parsed}


def _summarize_stdin(stdin_data: Any) -> str:
    """Короткое описание данных, переданных скрипту через stdin."""
    if isinstance(stdin_data, list):
        return f"JSON-список из {len(stdin_data)} элементов"
    if isinstance(stdin_data, dict):
        parts = []
        for key, val in stdin_data.items():
            if isinstance(val, list):
                parts.append(f"{key}: {len(val)} шт.")
            else:
                parts.append(f"{key}: {str(val)[:60]}")
        return "JSON {" + ", ".join(parts[:6]) + "}"
    return str(stdin_data)[:120]
