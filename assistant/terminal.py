"""Режим «Терминал»: проверка и запуск команд PowerShell, которые пользователь вводит сам.

Правила безопасности:
- ИИ сюда команды не пишет — только сам пользователь, своими руками.
- Каждая команда перед запуском проходит проверку ``classify_command`` и подтверждение в окне.
- Опасные команды (удаление, реестр, системные настройки, скачивание кода) получают
  красное предупреждение и требуют отдельной галочки «Понимаю риск».
- Самые разрушительные (форматирование дисков, загрузчик, удаление в C:\\Windows,
  Program Files, корне диска и т. п.) не выполняются вообще.
- Текст команды передаётся в powershell.exe через ``-EncodedCommand`` (Base64 UTF-16LE),
  поэтому кавычки и спецсимволы не ломают строку запуска.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

MAX_COMMAND_LENGTH = 4000
MAX_OUTPUT_CHARS = 200_000
DEFAULT_TIMEOUT = 120
CWD_MARKER = "<<WA_CWD>>"


class CommandLevel(str, Enum):
    READ = "read"          # 🟢 похоже на чтение
    CHANGE = "change"      # 🟡 что-то меняет
    DANGER = "danger"      # 🔴 удаление, реестр, системные настройки, чужой код
    BLOCKED = "blocked"    # ⛔ не выполняется

    @property
    def badge(self) -> str:
        return {
            CommandLevel.READ: "🟢 Чтение",
            CommandLevel.CHANGE: "🟡 Изменение",
            CommandLevel.DANGER: "🔴 Опасно",
            CommandLevel.BLOCKED: "⛔ Запрещено",
        }[self]


@dataclass
class CommandCheck:
    command: str
    level: CommandLevel
    reasons: list[str] = field(default_factory=list)

    @property
    def needs_risk_ack(self) -> bool:
        return self.level is CommandLevel.DANGER

    @property
    def allowed(self) -> bool:
        return self.level is not CommandLevel.BLOCKED


# Начало команды: начало строки или после ; | & ( { и переноса строки.
_START = r"(?:^|[;|&({\n]\s*)"


def _cmd(*names: str) -> re.Pattern[str]:
    """Имя команды/алиаса в позиции команды (rm, del, kill …)."""
    alt = "|".join(re.escape(n) for n in names)
    return re.compile(_START + r"(?:" + alt + r")(?:\.exe)?(?=\s|$|;|\|)", re.IGNORECASE | re.MULTILINE)


def _any(*patterns: str) -> re.Pattern[str]:
    """Имя командлета/ключевое слово в любом месте команды."""
    return re.compile(r"(?:" + "|".join(patterns) + r")", re.IGNORECASE)


# ---------------------------------------------------------------- ⛔ запрещено всегда
_BLOCKED_RULES: list[tuple[re.Pattern[str], str]] = [
    (_any(r"\bformat-volume\b", r"\bclear-disk\b", r"\binitialize-disk\b", r"\bremove-partition\b",
          r"\bset-partition\b", r"\bresize-partition\b"),
     "Работа с разделами и форматирование дисков"),
    (_cmd("diskpart", "format", "bcdedit", "bcdboot", "mountvol"),
     "Форматирование дисков или изменение загрузки Windows"),
    (_any(r"\bvssadmin\b[^\n;|]*\bdelete\b", r"\bwbadmin\b[^\n;|]*\bdelete\b", r"\bcipher\b[^\n;|]*/w\b"),
     "Удаление теневых копий или затирание диска"),
    (_any(r"(?:^|\s)-e(?:nc(?:odedcommand)?|c)\b"),
     "Скрытая (закодированная) команда — её нельзя проверить"),
]

_DELETE_RE = re.compile(
    r"(?:\bremove-item\b|\bclear-content\b|\bclear-item\b|"
    + _START + r"(?:rm|del|erase|rd|rmdir|ri)(?=\s|$))",
    re.IGNORECASE | re.MULTILINE,
)

# Защищённые места, где удаление запрещено (как в SafetyPolicy для встроенных действий).
_PROTECTED_RE = re.compile(
    r"(?:[a-z]:\\+windows\b|\\system32\b|\\syswow64\b|[a-z]:\\+program\s*files|"
    r"[a-z]:\\+programdata\b|\$env:(?:windir|systemroot|programfiles|programdata)\b|"
    r"\$env:systemdrive\b\s*(?:['\"\s;|]|\\?\*|$)|"
    r"(?:^|[\s'\"(,=])[a-z]:\\?\*?(?=['\"\s;|),]|$)|"
    r"\bhklm:?\\+system\b)",
    re.IGNORECASE | re.MULTILINE,
)

_REGISTRY_PATH = r"(?:\bhk(?:lm|cu|cr|u|cc)\b:?\\|\bhkey_\w+|\bregistry::)"
_REGISTRY_WRITE_RE = re.compile(
    r"\b(?:set|new|remove|rename|copy|move|clear)-itemproperty\b|"
    r"\b(?:set|new|remove|rename|copy|move|clear)-item\b[^\n;|]*" + _REGISTRY_PATH + "|"
    + _REGISTRY_PATH + r"[^\n;]*\|\s*(?:set|new|remove|rename|clear)-item",
    re.IGNORECASE,
)

# ---------------------------------------------------------------- 🔴 опасно
_DANGER_RULES: list[tuple[re.Pattern[str], str]] = [
    (_DELETE_RE, "Удаляет файлы, папки или их содержимое (не в Корзину, восстановить будет сложно)"),
    (_any(r"\bclear-recyclebin\b"), "Очищает Корзину без возможности восстановления"),
    (re.compile(r"\bremove-(?!item\b)\w+", re.IGNORECASE), "Удаляет объект Windows (команда Remove-…)"),
    (_REGISTRY_WRITE_RE, "Меняет реестр Windows"),
    (re.compile(_START + r"reg(?:\.exe)?\s+(?:add|delete|import|copy|restore|load|unload)\b|\bregedit\b",
                re.IGNORECASE | re.MULTILINE),
     "Меняет реестр Windows (reg.exe / regedit)"),
    (_any(r"\.delete\s*\(", r"::delete\s*\("), "Удаляет файлы или папки напрямую через .NET"),
    (_cmd("cmd", "powershell", "pwsh", "wsl", "bash"),
     "Запускает другую оболочку — команды внутри неё проверить нельзя"),
    (_any(r"\bset-executionpolicy\b", r"\bstop-computer\b", r"\brestart-computer\b",
          r"\b(?:set|stop)-service\b", r"\b(?:disable|enable)-\w+", r"\b(?:set|add)-mppreference\b",
          r"\b(?:set|new|remove)-netfirewall\w*", r"\bset-net\w+", r"\bset-date\b", r"\bset-timezone\b",
          r"\b(?:un)?register-scheduledtask\b", r"\b(?:new|remove|set)-local(?:user|group)\b",
          r"\badd-localgroupmember\b", r"\buninstall-\w+", r"\bset-acl\b",
          r"\bset-winsystemlocale\b", r"\bset-culture\b"),
     "Меняет системные настройки Windows"),
    (_cmd("shutdown", "netsh", "schtasks", "takeown", "icacls", "powercfg", "wmic", "sc", "net",
          "bcdedit", "dism", "sfc", "fsutil", "attrib", "setx"),
     "Системная утилита Windows, которая может изменить настройки"),
    (_any(r"\binvoke-expression\b", r"\binvoke-webrequest\b", r"\binvoke-restmethod\b", r"\bstart-bitstransfer\b",
          r"\bdownload(?:string|file|data)\b", r"\bnew-object\s+(?:system\.)?net\.webclient\b",
          r"-verb\s+runas\b", r"\bfrombase64string\b", r"\binvoke-command\b"),
     "Скачивает или запускает чужой код, либо повышает права"),
    (_cmd("iex", "iwr", "irm", "curl", "wget", "certutil", "bitsadmin", "mshta", "rundll32", "regsvr32"),
     "Скачивает или запускает чужой код"),
]

# ---------------------------------------------------------------- 🟡 изменение
_GENERIC_CHANGE = "Команда может что-то изменить в системе"
_CHANGE_RULES: list[tuple[re.Pattern[str], str]] = [
    (_any(r"\bstop-process\b", r"\.kill\s*\("), "Закрывает программы (несохранённые данные могут пропасть)"),
    (_cmd("kill", "spps", "taskkill", "pkill"), "Закрывает программы (несохранённые данные могут пропасть)"),
    (_any(r"\b(?:move|rename|copy|new)-item\b", r"\b(?:set|add)-content\b", r"\bout-file\b",
          r"\bset-item\b", r"\bexport-\w+", r"\bcompress-archive\b", r"\bexpand-archive\b"),
     "Создаёт, перемещает или меняет файлы"),
    (_cmd("mv", "move", "ren", "rename", "cp", "copy", "cpi", "mi", "ni", "mkdir", "md", "xcopy", "robocopy", "tee"),
     "Создаёт, перемещает или меняет файлы"),
    (re.compile(r"(?<![0-9*&>])>{1,2}(?![&>])"), "Записывает вывод в файл (оператор >)"),
    (_any(r"\bstart-process\b", r"\binvoke-item\b"), "Запускает программу или открывает файл"),
    (_cmd("start", "saps", "ii", "explorer"),
     "Запускает программу или открывает файл"),
    (_any(r"\binstall-\w+", r"\bupdate-\w+", r"\b(?:restart|start|suspend|resume)-service\b"),
     "Устанавливает программы или управляет службами"),
    (_cmd("winget", "choco", "scoop", "pip", "npm", "msiexec"), "Устанавливает или удаляет программы"),
    (re.compile(r"\b(?!start-sleep\b)(?:set|new|add|clear|reset|publish|send|save|stop|restart|start|"
                r"rename|move|copy|enable|unregister|mount|dismount|lock|unlock|grant|revoke|block|"
                r"unblock|protect|unprotect|optimize|repair|sync|undo|merge|submit)-\w+",
                re.IGNORECASE),
     _GENERIC_CHANGE),
]

_READ_NOTE = "Похоже на команду только для чтения. Всё равно проверьте её перед запуском."


def _collect(rules: list[tuple[re.Pattern[str], str]], text: str) -> list[str]:
    reasons: list[str] = []
    for pattern, reason in rules:
        if pattern.search(text) and reason not in reasons:
            reasons.append(reason)
    return reasons


def classify_command(command: str) -> CommandCheck:
    """Определяет уровень риска команды, введённой пользователем."""
    text = (command or "").strip()
    if not text:
        return CommandCheck(command=text, level=CommandLevel.BLOCKED, reasons=["Пустая команда"])
    if len(text) > MAX_COMMAND_LENGTH:
        return CommandCheck(
            command=text,
            level=CommandLevel.BLOCKED,
            reasons=[f"Команда длиннее {MAX_COMMAND_LENGTH} символов — её трудно проверить"],
        )
    if "\x00" in text:
        return CommandCheck(command=text, level=CommandLevel.BLOCKED, reasons=["Недопустимый символ в команде"])

    blocked = _collect(_BLOCKED_RULES, text)
    if _DELETE_RE.search(text) and _PROTECTED_RE.search(text):
        blocked.append("Удаление в системной папке Windows, Program Files или в корне диска")
    if blocked:
        return CommandCheck(command=text, level=CommandLevel.BLOCKED, reasons=blocked)

    danger = _collect(_DANGER_RULES, text)
    if danger:
        return CommandCheck(command=text, level=CommandLevel.DANGER, reasons=danger)

    change = _collect(_CHANGE_RULES, text)
    if len(change) > 1 and _GENERIC_CHANGE in change:
        change.remove(_GENERIC_CHANGE)
    if change:
        return CommandCheck(command=text, level=CommandLevel.CHANGE, reasons=change)

    return CommandCheck(command=text, level=CommandLevel.READ, reasons=[_READ_NOTE])


# ---------------------------------------------------------------- запуск
@dataclass
class TerminalResult:
    command: str
    stdout: str
    stderr: str
    returncode: int | None
    cwd: str
    duration: float
    timed_out: bool = False
    stopped: bool = False
    truncated: bool = False

    @property
    def success(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.stopped


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_script(command: str, cwd: str) -> str:
    """Оборачивает команду: UTF-8 вывод, рабочая папка, ошибки в общий вывод, итоговая папка."""
    return (
        "$ProgressPreference = 'SilentlyContinue'\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "$OutputEncoding = [System.Text.Encoding]::UTF8\n"
        f"Set-Location -LiteralPath {_ps_quote(cwd)}\n"
        "& {\n"
        f"{command}\n"
        "} 2>&1 | Out-String -Width 200\n"
        f"'{CWD_MARKER}' + (Get-Location).ProviderPath\n"
    )


def encode_command(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def build_argv(command: str, cwd: str) -> list[str]:
    return [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-EncodedCommand",
        encode_command(build_script(command, cwd)),
    ]


def split_cwd_marker(stdout: str, fallback: str) -> tuple[str, str]:
    """Отделяет служебную строку с итоговой папкой от вывода команды."""
    lines = stdout.rstrip("\r\n").splitlines()
    cwd = fallback
    for idx in range(len(lines) - 1, -1, -1):
        if lines[idx].startswith(CWD_MARKER):
            cwd = lines[idx][len(CWD_MARKER):].strip() or fallback
            del lines[idx]
            break
    return "\n".join(lines).rstrip(), cwd


class TerminalRunner:
    """Выполняет одну подтверждённую команду за раз; помнит рабочую папку между командами."""

    def __init__(
        self,
        cwd: str | None = None,
        *,
        timeout: int = DEFAULT_TIMEOUT,
        popen: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        self.cwd: str = cwd or str(Path.home())
        self.timeout = timeout
        self._popen = popen
        self._proc: Any = None
        self._stopped = False
        self._lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return self._proc is not None

    def run(self, command: str) -> TerminalResult:
        """Запускает команду. Вызывать только после classify_command и подтверждения пользователя."""
        check = classify_command(command)
        if not check.allowed:
            raise PermissionError("Команда запрещена: " + "; ".join(check.reasons))

        argv = build_argv(check.command, self.cwd)
        start = time.monotonic()
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with self._lock:
            self._stopped = False
            self._proc = self._popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
        proc = self._proc
        timed_out = False
        try:
            stdout, stderr = proc.communicate(timeout=self.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._kill(proc)
            stdout, stderr = proc.communicate()
        finally:
            with self._lock:
                self._proc = None
        duration = time.monotonic() - start

        output, new_cwd = split_cwd_marker(stdout or "", self.cwd)
        self.cwd = new_cwd
        truncated = False
        if len(output) > MAX_OUTPUT_CHARS:
            output = output[:MAX_OUTPUT_CHARS]
            truncated = True
        return TerminalResult(
            command=check.command,
            stdout=output,
            stderr=(stderr or "").strip()[:MAX_OUTPUT_CHARS],
            returncode=proc.returncode,
            cwd=self.cwd,
            duration=duration,
            timed_out=timed_out,
            stopped=self._stopped and not timed_out,
            truncated=truncated,
        )

    def stop(self) -> bool:
        """Прерывает текущую команду (вместе с запущенными ею процессами)."""
        with self._lock:
            proc = self._proc
            if proc is None:
                return False
            self._stopped = True
        self._kill(proc)
        return True

    @staticmethod
    def _kill(proc: Any) -> None:
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    capture_output=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    timeout=15,
                )
            else:
                proc.kill()
        except (OSError, subprocess.SubprocessError):
            try:
                proc.kill()
            except OSError:
                pass
