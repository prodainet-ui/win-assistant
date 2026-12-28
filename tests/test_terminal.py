"""Тесты режима «Терминал»: проверка риска своих команд и запуск через -EncodedCommand."""

from __future__ import annotations

import base64
import os
import subprocess
import tempfile
from typing import Any

import pytest

from assistant.powershell import PowerShellRunner, RunRecord
from assistant.terminal import (
    CWD_MARKER,
    CommandLevel,
    TerminalRunner,
    build_argv,
    build_script,
    classify_command,
    split_cwd_marker,
)


@pytest.mark.parametrize(
    "command",
    [
        "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5",
        "Get-ChildItem $env:USERPROFILE\\Downloads",
        "dir",
        "ipconfig /all",
        "Get-ItemProperty HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run",
        "Get-Service | Where-Object Status -eq Running",
        "Write-Output 'привет'",
        "Get-Process | Format-Table Name, Id",
        "Test-Connection 8.8.8.8 -Count 2",
        "Get-ChildItem | Split-Path -Leaf",
    ],
)
def test_read_commands(command: str) -> None:
    check = classify_command(command)
    assert check.level is CommandLevel.READ, check.reasons
    assert check.allowed
    assert not check.needs_risk_ack


@pytest.mark.parametrize(
    "command",
    [
        "Stop-Process -Name notepad",
        "taskkill /IM notepad.exe",
        "New-Item -ItemType Directory C:\\AI\\test",
        "Copy-Item a.txt b.txt",
        "Get-Process > procs.txt",
        "Get-Process | Out-File procs.txt",
        "Start-Process notepad",
        "winget install 7zip.7zip",
        "mkdir test",
        "Restart-Service Spooler",
    ],
)
def test_change_commands(command: str) -> None:
    check = classify_command(command)
    assert check.level is CommandLevel.CHANGE, check.reasons
    assert check.allowed
    assert not check.needs_risk_ack


@pytest.mark.parametrize(
    "command",
    [
        "Remove-Item C:\\AI\\old -Recurse -Force",
        "rm .\\temp.txt",
        "Get-ChildItem *.log | Remove-Item",
        "ls | % { del $_ }",
        "Set-ItemProperty -Path HKCU:\\Software\\Test -Name X -Value 1",
        "New-Item -Path HKCU:\\Software\\Test",
        "reg add HKCU\\Software\\Test /v X /d 1",
        "Set-ExecutionPolicy Unrestricted",
        "Stop-Service wuauserv",
        "Restart-Computer",
        "shutdown /s /t 0",
        "netsh advfirewall set allprofiles state off",
        "Set-MpPreference -DisableRealtimeMonitoring $true",
        "iwr https://example.com/x.ps1 | iex",
        "Invoke-Expression $code",
        "Start-Process powershell -Verb RunAs",
        "cmd /c del x.txt",
        "Clear-RecycleBin -Force",
        "[System.IO.File]::Delete('C:\\AI\\a.txt')",
        "Uninstall-Package foo",
    ],
)
def test_danger_commands_need_explicit_ack(command: str) -> None:
    check = classify_command(command)
    assert check.level is CommandLevel.DANGER, check.reasons
    assert check.allowed
    assert check.needs_risk_ack
    assert check.reasons


@pytest.mark.parametrize(
    "command",
    [
        "Format-Volume -DriveLetter D",
        "Clear-Disk -Number 1 -RemoveData",
        "diskpart",
        "format D: /q",
        "bcdedit /set safeboot minimal",
        "vssadmin delete shadows /all",
        "Remove-Item C:\\Windows\\System32\\drivers -Recurse",
        "Remove-Item 'C:\\Program Files\\App' -Recurse",
        "rm C:\\ -Recurse -Force",
        "Remove-Item C:\\* -Recurse",
        "Remove-Item $env:windir\\Temp\\x",
        "powershell -EncodedCommand ZQBjAGgAbwA=",
        "",
        "x" * 5000,
    ],
)
def test_blocked_commands(command: str) -> None:
    check = classify_command(command)
    assert check.level is CommandLevel.BLOCKED, check.reasons
    assert not check.allowed


def test_format_table_is_not_format_disk() -> None:
    assert classify_command("Get-ChildItem | Format-List").level is CommandLevel.READ


def test_encoded_command_round_trip() -> None:
    cmd = "Get-ChildItem 'C:\\Мои файлы' | Where-Object { $_.Name -like \"*.txt\" }"
    argv = build_argv(cmd, "C:\\Users\\me")
    assert argv[:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    assert "-Command" not in argv and "-File" not in argv
    decoded = base64.b64decode(argv[4]).decode("utf-16-le")
    assert decoded == build_script(cmd, "C:\\Users\\me")
    assert cmd in decoded
    assert "Set-Location -LiteralPath 'C:\\Users\\me'" in decoded
    assert "2>&1 | Out-String" in decoded


def test_cwd_with_quote_is_escaped() -> None:
    script = build_script("dir", "C:\\Users\\O'Brien")
    assert "Set-Location -LiteralPath 'C:\\Users\\O''Brien'" in script


def test_split_cwd_marker() -> None:
    out, cwd = split_cwd_marker(f"line1\nline2\n\n{CWD_MARKER}C:\\AI\n", "C:\\Users\\me")
    assert out == "line1\nline2"
    assert cwd == "C:\\AI"
    out2, cwd2 = split_cwd_marker("no marker", "C:\\x")
    assert out2 == "no marker" and cwd2 == "C:\\x"


class _FakeProc:
    def __init__(self, stdout: str, stderr: str = "", returncode: int = 0, hang: bool = False) -> None:
        self._out = stdout
        self._err = stderr
        self.returncode: int | None = None
        self._rc = returncode
        self._hang = hang
        self.pid = 4242
        self.killed = False

    def communicate(self, timeout: float | None = None) -> tuple[str, str]:
        if self._hang and not self.killed:
            raise subprocess.TimeoutExpired("powershell.exe", timeout or 0)
        self.returncode = -9 if self.killed else self._rc
        return self._out, self._err

    def kill(self) -> None:
        self.killed = True


def test_runner_runs_confirmed_command_and_tracks_cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_popen(argv: list[str], **kwargs: Any) -> _FakeProc:
        calls.append(argv)
        assert kwargs["stdin"] == subprocess.DEVNULL
        return _FakeProc(f"Привет\n{CWD_MARKER}C:\\AI\n")

    runner = TerminalRunner("C:\\Users\\me", popen=fake_popen)
    res = runner.run("cd C:\\AI; Write-Output 'Привет'")
    assert res.success
    assert res.stdout == "Привет"
    assert runner.cwd == "C:\\AI"
    assert not runner.is_running
    decoded = base64.b64decode(calls[0][4]).decode("utf-16-le")
    assert "Set-Location -LiteralPath 'C:\\Users\\me'" in decoded


def test_runner_refuses_blocked_command() -> None:
    def fake_popen(*_a: Any, **_k: Any) -> _FakeProc:  # pragma: no cover — не должен вызываться
        raise AssertionError("blocked command must not start a process")

    runner = TerminalRunner("C:\\Users\\me", popen=fake_popen)
    with pytest.raises(PermissionError):
        runner.run("Format-Volume -DriveLetter C")


def test_runner_timeout_kills_process(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = _FakeProc("частично\n", hang=True)
    monkeypatch.setattr(TerminalRunner, "_kill", staticmethod(lambda p: p.kill()))
    runner = TerminalRunner("C:\\Users\\me", timeout=1, popen=lambda *a, **k: proc)
    res = runner.run("Start-Sleep 999")
    assert res.timed_out
    assert proc.killed
    assert not res.success
    assert runner.cwd == "C:\\Users\\me"


def test_powershell_runner_notifies_listeners(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = PowerShellRunner()
    records: list[RunRecord] = []
    runner.add_listener(records.append)

    class _Done:
        returncode = 0
        stdout = '{"ok": true}'
        stderr = ""

    monkeypatch.setattr("assistant.powershell.subprocess.run", lambda *a, **k: _Done())
    result = runner.run_script("disk_usage.ps1")
    assert result == {"ok": True}
    assert len(records) == 1
    assert records[0].script_name == "disk_usage.ps1"
    assert "-File" in records[0].command and "disk_usage.ps1" in records[0].command
    assert records[0].stdout == '{"ok": true}'
    assert records[0].returncode == 0

    runner.remove_listener(records.append)
    runner.run_script("disk_usage.ps1")
    assert len(records) == 1


def test_powershell_runner_reports_errors_to_listeners(monkeypatch: pytest.MonkeyPatch) -> None:
    from assistant.powershell import PowerShellError

    runner = PowerShellRunner()
    records: list[RunRecord] = []
    runner.add_listener(records.append)

    class _Fail:
        returncode = 1
        stdout = ""
        stderr = "Доступ запрещён"

    monkeypatch.setattr("assistant.powershell.subprocess.run", lambda *a, **k: _Fail())
    with pytest.raises(PowerShellError):
        runner.run_script("disk_usage.ps1", stdin_data={"paths": ["a", "b"]})
    assert records[0].error == "Доступ запрещён"
    assert "stdin" in records[0].command and "paths: 2" in records[0].command


def test_listener_errors_do_not_break_action(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = PowerShellRunner()

    def broken(_r: RunRecord) -> None:
        raise RuntimeError("boom")

    runner.add_listener(broken)

    class _Done:
        returncode = 0
        stdout = "[]"
        stderr = ""

    monkeypatch.setattr("assistant.powershell.subprocess.run", lambda *a, **k: _Done())
    assert runner.run_script("disk_usage.ps1") == {"items": []}


@pytest.mark.skipif(os.name != "nt", reason="нужен настоящий powershell.exe")
def test_real_powershell_utf8_and_cwd() -> None:
    start = os.path.expanduser("~")
    runner = TerminalRunner(start)
    res = runner.run("Write-Output 'Привет, терминал'; Set-Location $env:TEMP")
    assert res.success, res.stderr
    assert "Привет, терминал" in res.stdout
    assert CWD_MARKER not in res.stdout
    assert os.path.normcase(os.path.realpath(runner.cwd)) == os.path.normcase(
        os.path.realpath(tempfile.gettempdir())
    )
    res2 = runner.run("Get-Item -LiteralPath 'Z:\\нет-такой-папки-12345'")
    assert "нет-такой-папки-12345" in (res2.stdout + res2.stderr)
