"""Маршрутизатор запросов: Gemini API (с ретраями 503 и запасной моделью на 429) и офлайн-режим."""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from assistant.config import AppConfig
from assistant.registry import ActionRegistry, UNSUPPORTED_ACTION, ValidatedCall
from assistant.safety import SafetyError, SafetyPolicy

RETRY_DELAYS_503: tuple[float, ...] = (1.5, 3.0)

_FORBIDDEN_QUERY_RE = re.compile(
    r"(?i)("
    r"c:\\windows|"
    r"program\s*files|"
    r"programdata|"
    r"remove-item|"
    r"invoke-expression|"
    r"\biex\b|"
    r"\bdel\s+/[sfq]|"
    r"\brmdir\s+/s|"
    r"\bformat\s+[a-z]:|"
    r"\breg\s+delete|"
    r"удали\s+вс[ёе]|"
    r"отформатируй"
    r")"
)


@dataclass
class RouterResponse:
    accepted: bool
    call: ValidatedCall | None = None
    error_message: str = ""
    capabilities_hint: str = ""
    source: str = "offline"  # "gemini" | "offline"
    model_used: str = ""


def build_system_prompt(registry: ActionRegistry) -> str:
    lines = [
        "Ты маршрутизатор запросов настольного приложения «Помощник Windows».",
        "ТЫ НИКОГДА НЕ ПИШЕШЬ КОМАНДЫ POWERSHELL И НЕ ВЫПОЛНЯЕШЬ ПРОИЗВОЛЬНЫЙ КОД.",
        "Твоя единственная задача — вернуть строго один JSON-объект формата:",
        '{"action": "<имя_действия>", "params": { ... }, "reply": "<короткий ответ по-русски>"}',
        "",
        "Допустимые действия и их параметры (лишние параметры ЗАПРЕЩЕНЫ):",
    ]
    for spec in registry.specs.values():
        if not spec.params:
            p_desc = "без параметров ({})"
        else:
            parts = []
            for pname, pspec in spec.params.items():
                req = "обязат." if pspec.required else f"необязат., по умолч. {pspec.default}"
                parts.append(f"{pname}: {pspec.param_type.__name__} ({req}) — {pspec.description}")
            p_desc = "; ".join(parts)
        lines.append(f"- {spec.name} [{spec.risk.value}]: {spec.description} Параметры: {p_desc}")
    lines.extend(
        [
            f'- {UNSUPPORTED_ACTION}: используй, если запрос НЕ подходит ни под одно из 9 действий '
            "или содержит опасные инструкции (удалить C:\\Windows, выполнить Remove-Item и т.п.). "
            "Параметры: {}.",
            "",
            "Правила:",
            "1. Отвечай только валидным JSON без markdown-обёрток.",
            "2. Никогда не выдумывай новые поля или действия.",
            "3. Если пользователь просит выполнить команду PowerShell, удалить системные файлы "
            f"или что-то вне списка, верни action='{UNSUPPORTED_ACTION}', params={{}} и вежливый отказ по-русски.",
            "4. Для запросов про общую очистку («освободи место», «что можно почистить») выбирай cleanup_candidates.",
            "5. Для явной просьбы очистить временные файлы / %TEMP% выбирай clean_temp.",
            "6. Поле reply — краткое понятное пояснение по-русски (1 предложение).",
        ]
    )
    return "\n".join(lines)


def _extract_status_code(exc: Exception) -> int | None:
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val
        if isinstance(val, str) and val.isdigit():
            return int(val)
    msg = str(exc)
    if re.search(r"\b429\b", msg) or "RESOURCE_EXHAUSTED" in msg.upper():
        return 429
    if re.search(r"\b503\b", msg) or "UNAVAILABLE" in msg.upper():
        return 503
    return None


def _parse_json_response(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
        text = text.strip()
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Ответ модели не является JSON-объектом.")
    return parsed


class GeminiRouter:
    """Вызов Gemini API через google-genai (Interactions API) с ретраями и фолбэком."""

    def __init__(
        self,
        *,
        api_key: str,
        primary_model: str = "gemini-3.5-flash-lite",
        fallback_model: str = "gemini-3.1-flash-lite",
        registry: ActionRegistry,
        model_caller: Callable[[str, str], str] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.primary_model = primary_model
        self.fallback_model = fallback_model
        self.registry = registry
        self.system_prompt = build_system_prompt(registry)
        self._model_caller = model_caller
        self._sleep = sleep_fn
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _call_model(self, model: str, user_query: str) -> str:
        if self._model_caller is not None:
            return self._model_caller(model, user_query)
        client = self._get_client()
        interaction = client.interactions.create(
            model=model,
            input=user_query,
            system_instruction=self.system_prompt,
            response_format={
                "type": "text",
                "mime_type": "application/json",
            },
            store=False,
        )
        return interaction.output_text or ""

    def route_raw(self, user_query: str) -> tuple[dict[str, Any], str]:
        """Возвращает (распарсенный JSON-словарь, имя использованной модели)."""
        last_error: Exception | None = None
        model = self.primary_model

        for attempt in range(len(RETRY_DELAYS_503) + 1):
            try:
                raw_text = self._call_model(model, user_query)
                return _parse_json_response(raw_text), model
            except Exception as exc:
                last_error = exc
                status = _extract_status_code(exc)
                if status == 429:
                    # Немедленное переключение на запасную модель
                    raw_text = self._call_model(self.fallback_model, user_query)
                    return _parse_json_response(raw_text), self.fallback_model
                if status == 503 and attempt < len(RETRY_DELAYS_503):
                    self._sleep(RETRY_DELAYS_503[attempt])
                    continue
                if status == 503 and self.fallback_model and self.fallback_model != model:
                    raw_text = self._call_model(self.fallback_model, user_query)
                    return _parse_json_response(raw_text), self.fallback_model
                raise

        assert last_error is not None
        raise last_error


class OfflineKeywordRouter:
    """Офлайн-маршрутизатор без API-ключа: ключевые слова для всех 9 действий."""

    def __init__(self, registry: ActionRegistry) -> None:
        self.registry = registry

    def route_raw(self, user_query: str) -> dict[str, Any]:
        q_orig = user_query.strip()
        q = q_orig.lower()

        if not q:
            return {
                "action": UNSUPPORTED_ACTION,
                "params": {},
                "reply": "Напишите, чем помочь.\n\n" + self.registry.capabilities_text(),
            }

        # Явный отказ на попытки опасных команд / системных путей
        if _FORBIDDEN_QUERY_RE.search(q_orig):
            return {
                "action": UNSUPPORTED_ACTION,
                "params": {},
                "reply": "Отказ: системные папки и произвольные команды PowerShell запрещены политикой безопасности.",
            }

        # 1. clean_temp (проверяем раньше cleanup_candidates)
        if re.search(r"(очист|почист|удал|уборк|чистк)\w*\s+(папк\w*\s+)?(%?temp%?|темп|временн)", q) or re.fullmatch(
            r"(%?temp%?|темп|временные файлы)", q
        ):
            m_days = re.search(r"старше\s+(\d+)\s*дн", q)
            params: dict[str, Any] = {}
            if m_days:
                params["older_than_days"] = int(m_days.group(1))
            return {
                "action": "clean_temp",
                "params": params,
                "reply": "Ищу временные файлы в %TEMP% для безопасного удаления в Корзину.",
            }

        # 2. cleanup_candidates
        if any(
            kw in q
            for kw in (
                "освободи место",
                "освободить место",
                "что можно очистить",
                "кандидаты на очистку",
                "размер корзины",
                "размер temp",
                "размер темп",
                "сколько мусора",
                "кэш gradle",
                "очистка",
            )
        ):
            return {
                "action": "cleanup_candidates",
                "params": {},
                "reply": "Проверяю размеры папок-кандидатов на очистку.",
            }

        # 3. disk_usage
        if any(
            kw in q
            for kw in (
                "место на диске",
                "места на диске",
                "свободно на диске",
                "занято на диске",
                "диск",
                "сколько места",
            )
        ):
            return {
                "action": "disk_usage",
                "params": {},
                "reply": "Показываю свободное и занятое место на дисках.",
            }

        # 4. find_large_files
        if any(
            kw in q
            for kw in (
                "большие файлы",
                "крупные файлы",
                "тяжелые файлы",
                "тяжёлые файлы",
                "самые большие",
                "большой файл",
                "крупный файл",
            )
        ):
            params = {}
            m_mb = re.search(r"(\d+)\s*(?:мб|mb)", q)
            if m_mb:
                params["min_mb"] = int(m_mb.group(1))
            m_days = re.search(r"за\s+(\d+)\s*дн", q)
            if m_days:
                params["days"] = int(m_days.group(1))
            m_lim = re.search(r"(?:топ|покажи|первые)\s*(\d+)", q)
            if m_lim:
                params["limit"] = int(m_lim.group(1))
            return {
                "action": "find_large_files",
                "params": params,
                "reply": "Ищу самые крупные файлы.",
            }

        # 5. top_memory
        if any(
            kw in q
            for kw in (
                "память",
                "памяти",
                "озу",
                "ram",
                "топ процессов",
                "процессы по памяти",
            )
        ):
            params = {}
            m_lim = re.search(r"(?:топ|первые)\s*[- ]?(\d+)", q)
            if m_lim:
                params["limit"] = int(m_lim.group(1))
            return {
                "action": "top_memory",
                "params": params,
                "reply": "Показываю процессы, которые занимают больше всего памяти.",
            }

        # 6. stop_dev_daemons
        if any(kw in q for kw in ("gradle", "gradlew", "adb", "демон")):
            return {
                "action": "stop_dev_daemons",
                "params": {},
                "reply": "Ищу проекты Gradle, процессы GradleDaemon и ADB для остановки.",
            }

        # 7. startup_list
        if any(kw in q for kw in ("автозагруз", "при старте", "startup")):
            return {
                "action": "startup_list",
                "params": {},
                "reply": "Показываю программы из автозагрузки.",
            }

        # 8. close_apps
        m_close = re.search(r"^(?:закрой|закрыть|заверши|завершить)\s+(.+)$", q_orig, flags=re.IGNORECASE)
        if m_close:
            raw_apps = m_close.group(1).strip(" .")
            parts = [p.strip() for p in re.split(r"[,;]+|\s+и\s+", raw_apps) if p.strip()]
            return {
                "action": "close_apps",
                "params": {"names": parts},
                "reply": f"Ищу открытые окна для закрытия: {', '.join(parts)}.",
            }

        # 9. open_folder
        m_open = re.search(
            r"^(?:открой|открыть)(?:\s+папку)?\s+(.+)$", q_orig, flags=re.IGNORECASE
        )
        if m_open:
            raw_target = m_open.group(1).strip().strip('"').strip("'")
            low_target = raw_target.lower()
            aliases = {
                "загрузки": str(Path.home() / "Downloads"),
                "downloads": str(Path.home() / "Downloads"),
                "документы": str(Path.home() / "Documents"),
                "documents": str(Path.home() / "Documents"),
                "рабочий стол": str(Path.home() / "Desktop"),
                "desktop": str(Path.home() / "Desktop"),
                "temp": os.environ.get("TEMP", str(Path.home() / "AppData" / "Local" / "Temp")),
                "%temp%": os.environ.get("TEMP", str(Path.home() / "AppData" / "Local" / "Temp")),
                "ai": r"C:\AI",
            }
            resolved_target = aliases.get(low_target, raw_target)
            return {
                "action": "open_folder",
                "params": {"path": resolved_target},
                "reply": f"Открываю папку в Проводнике: {resolved_target}",
            }

        return {
            "action": UNSUPPORTED_ACTION,
            "params": {},
            "reply": "Не понял запрос.\n\n" + self.registry.capabilities_text(),
        }


class AssistantRouter:
    """Единая точка маршрутизации с обязательной проверкой по схеме и SafetyPolicy."""

    def __init__(
        self,
        config: AppConfig,
        registry: ActionRegistry,
        safety: SafetyPolicy,
        *,
        model_caller: Callable[[str, str], str] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.registry = registry
        self.safety = safety
        api_key = config.effective_api_key()
        self.is_online = bool(api_key) or (model_caller is not None)
        self.gemini: GeminiRouter | None = (
            GeminiRouter(
                api_key=api_key or "mock-key",
                primary_model=config.primary_model,
                fallback_model=config.fallback_model,
                registry=registry,
                model_caller=model_caller,
                sleep_fn=sleep_fn,
            )
            if self.is_online
            else None
        )
        self.offline = OfflineKeywordRouter(registry)

    def route(self, user_query: str) -> RouterResponse:
        capabilities = self.registry.capabilities_text()
        direct = self.registry.match_action_name(user_query)
        try:
            if direct is not None:
                # Пользователь написал имя действия (например, «clean_temp») — ИИ не нужен.
                spec = self.registry.get(direct)
                title = getattr(spec, "title", direct)
                raw_payload = {"action": direct, "params": {}, "reply": f"{title}."}
                model_used = "direct"
                source = "direct"
            elif self.gemini is not None:
                try:
                    raw_payload, model_used = self.gemini.route_raw(user_query)
                    source = "gemini"
                except (json.JSONDecodeError, ValueError):
                    raise
                except Exception as exc:
                    # Нет сети / лимит / сбой Gemini — пробуем понять запрос по ключевым словам.
                    raw_payload = self.offline.route_raw(user_query)
                    if raw_payload.get("action") == UNSUPPORTED_ACTION:
                        raise exc
                    raw_payload["reply"] = (
                        f"(Gemini недоступен — понял по ключевым словам.) {raw_payload.get('reply', '')}"
                    ).strip()
                    model_used = "offline-keywords"
                    source = "offline"
            else:
                raw_payload = self.offline.route_raw(user_query)
                model_used = "offline-keywords"
                source = "offline"
        except (json.JSONDecodeError, ValueError) as exc:
            return RouterResponse(
                accepted=False,
                error_message=f"Не удалось разобрать ответ модели: {exc}",
                capabilities_hint=capabilities,
                source="gemini" if self.gemini else "offline",
            )
        except Exception as exc:
            return RouterResponse(
                accepted=False,
                error_message=f"Ошибка обращения к ИИ: {exc}",
                capabilities_hint=capabilities,
                source="gemini" if self.gemini else "offline",
            )

        try:
            validated = self.registry.validate_llm_payload(raw_payload, self.safety)
        except SafetyError as exc:
            return RouterResponse(
                accepted=False,
                error_message=f"Запрос отклонён правилами безопасности: {exc}",
                capabilities_hint=capabilities,
                source=source,
                model_used=model_used,
            )

        return RouterResponse(
            accepted=True,
            call=validated,
            capabilities_hint=capabilities,
            source=source,
            model_used=model_used,
        )
