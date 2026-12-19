"""Конфигурация приложения (хранится в %APPDATA%\\WinAssistant\\config.json)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


def get_app_data_dir() -> Path:
    base = os.environ.get("APPDATA")
    if base:
        return Path(base) / "WinAssistant"
    return Path.home() / "AppData" / "Roaming" / "WinAssistant"


def get_default_config_path() -> Path:
    return get_app_data_dir() / "config.json"


def _dedupe_paths(paths: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in paths:
        if not raw or not raw.strip():
            continue
        norm = os.path.normcase(os.path.normpath(os.path.expandvars(raw.strip())))
        if norm not in seen:
            seen.add(norm)
            result.append(os.path.normpath(os.path.expandvars(raw.strip())))
    return result


def default_allowed_roots() -> list[str]:
    temp_dir = os.environ.get("TEMP") or str(Path.home() / "AppData" / "Local" / "Temp")
    return _dedupe_paths([str(Path.home()), r"C:\AI", temp_dir])


@dataclass
class AppConfig:
    gemini_api_key: str = ""
    primary_model: str = "gemini-3.5-flash-lite"
    fallback_model: str = "gemini-3.1-flash-lite"
    theme: str = "dark"
    allowed_roots: list[str] = field(default_factory=default_allowed_roots)
    known_project_dirs: list[str] = field(default_factory=lambda: [r"C:\AI"])
    java_home: str = ""
    # Голосовой ввод (Live)
    voice_model: str = "gemini-3.5-transcribe-live"
    voice_auto_send: bool = True
    # Автообновление
    check_updates: bool = True
    last_update_check: str = ""
    skipped_version: str = ""

    def effective_api_key(self) -> str:
        """Возвращает ключ из окружения GEMINI_API_KEY или из конфигурации."""
        env_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if env_key:
            return env_key
        return self.gemini_api_key.strip()


def load_config(config_path: Path | None = None) -> AppConfig:
    path = config_path or get_default_config_path()
    cfg = AppConfig()
    if not path.is_file():
        return cfg
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return cfg
    if not isinstance(raw, dict):
        return cfg

    if isinstance(raw.get("gemini_api_key"), str):
        cfg.gemini_api_key = raw["gemini_api_key"].strip()
    if isinstance(raw.get("primary_model"), str) and raw["primary_model"].strip():
        cfg.primary_model = raw["primary_model"].strip()
    if isinstance(raw.get("fallback_model"), str) and raw["fallback_model"].strip():
        cfg.fallback_model = raw["fallback_model"].strip()
    if raw.get("theme") in ("dark", "light"):
        cfg.theme = raw["theme"]
    if isinstance(raw.get("allowed_roots"), list):
        roots = [str(x) for x in raw["allowed_roots"] if isinstance(x, str) and x.strip()]
        if roots:
            cfg.allowed_roots = _dedupe_paths(roots)
    if isinstance(raw.get("known_project_dirs"), list):
        proj_dirs = [str(x) for x in raw["known_project_dirs"] if isinstance(x, str) and x.strip()]
        cfg.known_project_dirs = _dedupe_paths(proj_dirs)
    if isinstance(raw.get("java_home"), str):
        cfg.java_home = raw["java_home"].strip()
    if isinstance(raw.get("voice_model"), str) and raw["voice_model"].strip():
        cfg.voice_model = raw["voice_model"].strip()
    for flag in ("voice_auto_send", "check_updates"):
        if isinstance(raw.get(flag), bool):
            setattr(cfg, flag, raw[flag])
    for text_field in ("last_update_check", "skipped_version"):
        if isinstance(raw.get(text_field), str):
            setattr(cfg, text_field, raw[text_field].strip())
    return cfg


def save_config(cfg: AppConfig, config_path: Path | None = None) -> Path:
    path = config_path or get_default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(cfg)
    data["allowed_roots"] = _dedupe_paths(cfg.allowed_roots)
    data["known_project_dirs"] = _dedupe_paths(cfg.known_project_dirs)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def resolve_java_home(
    cfg: AppConfig,
    *,
    home_dir: Path | None = None,
    env_java_home: str | None = None,
) -> Path | None:
    """Определяет JAVA_HOME: config.json → ~/.jdks → переменная окружения JAVA_HOME."""
    if cfg.java_home.strip():
        candidate = Path(os.path.expandvars(cfg.java_home.strip()))
        if (candidate / "bin" / "java.exe").is_file():
            return candidate

    jdks_dir = (home_dir or Path.home()) / ".jdks"
    if jdks_dir.is_dir():
        found: list[tuple[float, str, Path]] = []
        try:
            for entry in jdks_dir.iterdir():
                if not entry.is_dir():
                    continue
                if (entry / "bin" / "java.exe").is_file():
                    try:
                        mtime = entry.stat().st_mtime
                    except OSError:
                        mtime = 0.0
                    found.append((mtime, entry.name, entry))
        except OSError:
            found = []
        if found:
            found.sort(key=lambda item: (item[0], item[1]), reverse=True)
            return found[0][2]

    env_val = os.environ.get("JAVA_HOME", "") if env_java_home is None else env_java_home
    if env_val.strip():
        candidate = Path(env_val.strip())
        if (candidate / "bin" / "java.exe").is_file():
            return candidate

    return None
