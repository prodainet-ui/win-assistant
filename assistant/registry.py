"""Реестр разрешённых действий (9 действий версии 1), схемы параметров и валидация ответа ИИ."""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from assistant.safety import SafetyPolicy, ValidationError

UNSUPPORTED_ACTION = "unsupported"
_ALLOWED_TOP_KEYS = frozenset({"action", "params", "reply"})


ACTION_EXAMPLES: dict[str, str] = {
    "disk_usage": "сколько места на дисках",
    "find_large_files": "найди большие файлы за 7 дней",
    "top_memory": "что занимает память",
    "cleanup_candidates": "освободи место",
    "clean_temp": "почисти temp старше 3 дней",
    "close_apps": "закрой notepad",
    "stop_dev_daemons": "останови gradle и adb",
    "open_folder": "открой папку загрузки",
    "startup_list": "покажи автозагрузку",
}


class RiskLevel(str, Enum):
    READ = "read"
    CHANGE = "change"
    DELETE = "delete"

    @property
    def badge(self) -> str:
        if self is RiskLevel.READ:
            return "🟢 Чтение"
        if self is RiskLevel.CHANGE:
            return "🟡 Изменение"
        return "🔴 Удаление в Корзину"


@dataclass(frozen=True)
class ParamSpec:
    param_type: type
    required: bool = False
    default: Any = None
    min_val: int | None = None
    max_val: int | None = None
    is_path: bool = False
    is_process_list: bool = False
    description: str = ""


@dataclass(frozen=True)
class ActionSpec:
    name: str
    risk: RiskLevel
    title: str
    description: str
    params: dict[str, ParamSpec] = field(default_factory=dict)


@dataclass
class ValidatedCall:
    action: str
    params: dict[str, Any]
    reply: str
    spec: ActionSpec | None


def _build_default_specs() -> list[ActionSpec]:
    return [
        ActionSpec(
            name="disk_usage",
            risk=RiskLevel.READ,
            title="Место на дисках",
            description="Показывает свободное и занятое место по всем готовым дискам.",
            params={},
        ),
        ActionSpec(
            name="find_large_files",
            risk=RiskLevel.READ,
            title="Поиск крупных файлов",
            description="Ищет самые большие файлы в разрешённой папке (root, min_mb, days, limit).",
            params={
                "root": ParamSpec(
                    param_type=str,
                    required=False,
                    default=None,
                    is_path=True,
                    description="Папка поиска (по умолчанию профиль пользователя).",
                ),
                "min_mb": ParamSpec(
                    param_type=int,
                    required=False,
                    default=100,
                    min_val=1,
                    max_val=1_000_000,
                    description="Минимальный размер файла в МБ (по умолчанию 100).",
                ),
                "days": ParamSpec(
                    param_type=int,
                    required=False,
                    default=None,
                    min_val=1,
                    max_val=36500,
                    description="Только файлы, изменённые за последние N дней.",
                ),
                "limit": ParamSpec(
                    param_type=int,
                    required=False,
                    default=20,
                    min_val=1,
                    max_val=500,
                    description="Максимум результатов (по умолчанию 20).",
                ),
            },
        ),
        ActionSpec(
            name="top_memory",
            risk=RiskLevel.READ,
            title="Потребление памяти",
            description="Показывает процессы с наибольшим потреблением оперативной памяти (limit).",
            params={
                "limit": ParamSpec(
                    param_type=int,
                    required=False,
                    default=10,
                    min_val=1,
                    max_val=200,
                    description="Количество процессов (по умолчанию 10).",
                ),
            },
        ),
        ActionSpec(
            name="cleanup_candidates",
            risk=RiskLevel.READ,
            title="Кандидаты на очистку",
            description="Показывает размер %TEMP%, Корзины, папки «Загрузки» и кэша Gradle.",
            params={},
        ),
        ActionSpec(
            name="clean_temp",
            risk=RiskLevel.DELETE,
            title="Очистка %TEMP% (в Корзину)",
            description="Находит файлы в %TEMP% старше N дней и отправляет выбранные в Корзину.",
            params={
                "older_than_days": ParamSpec(
                    param_type=int,
                    required=False,
                    default=2,
                    min_val=0,
                    max_val=3650,
                    description="Возраст файлов в днях (по умолчанию 2).",
                ),
            },
        ),
        ActionSpec(
            name="close_apps",
            risk=RiskLevel.CHANGE,
            title="Закрытие программ",
            description="Мягко закрывает выбранные программы с окном (CloseMainWindow). Системные процессы запрещены.",
            params={
                "names": ParamSpec(
                    param_type=list,
                    required=True,
                    is_process_list=True,
                    description="Список имён программ, например ['notepad', 'chrome'].",
                ),
            },
        ),
        ActionSpec(
            name="stop_dev_daemons",
            risk=RiskLevel.CHANGE,
            title="Остановка Gradle и ADB",
            description="Запускает gradlew --stop в найденных проектах, adb kill-server и завершает GradleDaemon.",
            params={},
        ),
        ActionSpec(
            name="open_folder",
            risk=RiskLevel.READ,
            title="Открыть папку",
            description="Открывает указанную разрешённую папку в Проводнике Windows.",
            params={
                "path": ParamSpec(
                    param_type=str,
                    required=True,
                    is_path=True,
                    description="Путь к разрешённой папке.",
                ),
            },
        ),
        ActionSpec(
            name="startup_list",
            risk=RiskLevel.READ,
            title="Программы автозагрузки",
            description="Показывает программы из реестра Run и папки автозагрузки (только чтение).",
            params={},
        ),
    ]


class ActionRegistry:
    """Фиксированный реестр разрешённых действий с проверкой схемы и политики безопасности."""

    def __init__(self, specs: list[ActionSpec] | None = None) -> None:
        items = specs if specs is not None else _build_default_specs()
        self._specs: dict[str, ActionSpec] = {s.name: s for s in items}

    @property
    def specs(self) -> dict[str, ActionSpec]:
        return dict(self._specs)

    def get(self, name: str) -> ActionSpec | None:
        return self._specs.get(name)

    def capabilities_text(self) -> str:
        lines = ["Вот что я умею — напишите своими словами или как в примере:"]
        for spec in self._specs.values():
            icon = "🟢" if spec.risk is RiskLevel.READ else ("🟡" if spec.risk is RiskLevel.CHANGE else "🔴")
            example = ACTION_EXAMPLES.get(spec.name, "")
            sample = f" — «{example}»" if example else ""
            lines.append(f"  {icon} {spec.title}{sample}  ({spec.name})")
        lines.append("🟢 выполняется сразу · 🟡 и 🔴 — только после вашего «Выполнить» · 🔴 удаление только в Корзину")
        return "\n".join(lines)

    def match_action_name(self, text: str) -> str | None:
        """«clean_temp», «Clean Temp», «clean-temp» → clean_temp. Иначе None."""
        key = re.sub(r"[\s\-]+", "_", text.strip().lower()).strip("_.!?")
        spec = self._specs.get(key)
        if spec is None:
            return None
        # Действия с обязательными параметрами (close_apps, open_folder) по одному имени не запускаем
        if any(getattr(p, "required", False) for p in spec.params.values()):
            return None
        return key

    def export_json_schema(self) -> dict[str, Any]:
        """Экспортирует описание схемы ответа для системного промпта / валидации."""
        action_enum = list(self._specs.keys()) + [UNSUPPORTED_ACTION]
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": action_enum},
                "params": {"type": "object"},
                "reply": {"type": "string"},
            },
            "required": ["action", "params", "reply"],
        }

    def validate_llm_payload(self, payload: Any, safety: SafetyPolicy) -> ValidatedCall:
        """Строго проверяет JSON-ответ ИИ (или офлайн-роутера) перед выполнением."""
        if not isinstance(payload, dict):
            raise ValidationError("Ответ модели должен быть JSON-объектом.")

        extra_top = set(payload.keys()) - _ALLOWED_TOP_KEYS
        if extra_top:
            raise ValidationError(f"Лишние поля верхнего уровня: {sorted(extra_top)}")

        action = payload.get("action")
        if not isinstance(action, str) or not action.strip():
            raise ValidationError("Поле 'action' должно быть непустой строкой.")
        action = action.strip()

        raw_params = payload.get("params")
        if raw_params is None:
            raw_params = {}
        if not isinstance(raw_params, dict):
            raise ValidationError("Поле 'params' должно быть JSON-объектом.")

        raw_reply = payload.get("reply", "")
        if not isinstance(raw_reply, str):
            raise ValidationError("Поле 'reply' должно быть строкой.")
        reply = raw_reply.strip()

        if action == UNSUPPORTED_ACTION:
            if raw_params:
                raise ValidationError("Для неподдерживаемого запроса параметры должны быть пустыми.")
            return ValidatedCall(
                action=UNSUPPORTED_ACTION,
                params={},
                reply=reply or self.capabilities_text(),
                spec=None,
            )

        spec = self._specs.get(action)
        if spec is None:
            raise ValidationError(f"Неизвестное действие: {action}")

        extra_params = set(raw_params.keys()) - set(spec.params.keys())
        if extra_params:
            raise ValidationError(
                f"Лишние параметры для действия '{action}': {sorted(extra_params)}"
            )

        validated_params: dict[str, Any] = {}
        for pname, pspec in spec.params.items():
            val = raw_params.get(pname)
            if pname not in raw_params or val is None:
                if pspec.required:
                    raise ValidationError(
                        f"Для действия '{action}' не указан обязательный параметр '{pname}'."
                    )
                if pspec.is_path and pspec.default is None and action == "find_large_files" and pname == "root":
                    default_root = self._default_find_root(safety)
                    validated_params[pname] = str(safety.validate_path(default_root))
                else:
                    validated_params[pname] = pspec.default
                continue

            if pspec.param_type is int:
                if isinstance(val, bool) or not isinstance(val, int):
                    raise ValidationError(
                        f"Параметр '{pname}' должен быть целым числом."
                    )
                if pspec.min_val is not None and val < pspec.min_val:
                    raise ValidationError(
                        f"Параметр '{pname}' должен быть >= {pspec.min_val}."
                    )
                if pspec.max_val is not None and val > pspec.max_val:
                    raise ValidationError(
                        f"Параметр '{pname}' должен быть <= {pspec.max_val}."
                    )
                validated_params[pname] = val

            elif pspec.param_type is str:
                if not isinstance(val, str):
                    raise ValidationError(f"Параметр '{pname}' должен быть строкой.")
                if pspec.is_path:
                    validated_params[pname] = str(safety.validate_path(val))
                else:
                    validated_params[pname] = val.strip()

            elif pspec.param_type is list:
                if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                    raise ValidationError(f"Параметр '{pname}' должен быть списком строк.")
                if pspec.is_process_list:
                    validated_params[pname] = safety.validate_process_names(val)
                else:
                    validated_params[pname] = [x.strip() for x in val if x.strip()]

            else:
                raise ValidationError(f"Неподдерживаемый тип параметра '{pname}'.")

        return ValidatedCall(action=action, params=validated_params, reply=reply, spec=spec)

    @staticmethod
    def _default_find_root(safety: SafetyPolicy) -> Path:
        home = Path.home().resolve(strict=False)
        for root in safety.allowed_roots:
            try:
                if home.is_relative_to(root):
                    return home
            except ValueError:
                continue
        if safety.allowed_roots:
            return safety.allowed_roots[0]
        return home
