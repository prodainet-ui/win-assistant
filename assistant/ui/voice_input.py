"""Кнопка 🎤: запись с микрофона (QtMultimedia) и live-распознавание через Gemini."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal

from assistant.voice import MAX_SECONDS, ChunkBuffer, LiveTranscriber, convert_to_pcm16_mono_16k


class _Bridge(QObject):
    """Переносит события из фонового потока распознавания в поток интерфейса."""

    interim = Signal(str)
    final = Signal(str)
    error = Signal(str)
    closed = Signal()


class VoiceInputController(QObject):
    """Управляет одной сессией голосового ввода.

    text_changed(str) — текущий текст (окончательный + промежуточный), обновляется по мере речи;
    finished(str)     — итоговый текст после остановки (может быть пустым);
    failed(str)       — понятное сообщение об ошибке;
    state_changed(bool) — запись идёт / остановлена.
    """

    text_changed = Signal(str)
    finished = Signal(str)
    failed = Signal(str)
    state_changed = Signal(bool)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        transcriber_factory: Callable[..., Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self._factory = transcriber_factory or LiveTranscriber
        self._bridge = _Bridge()
        self._bridge.interim.connect(self._on_interim)
        self._bridge.final.connect(self._on_final)
        self._bridge.error.connect(self._on_error)
        self._bridge.closed.connect(self._on_closed)
        self._transcriber: Any = None
        self._source: Any = None
        self._io: Any = None
        self._fmt: tuple[int, int, str] = (16000, 1, "int16")
        self._buffer = ChunkBuffer()
        self._final_text = ""
        self._interim_text = ""
        self._error_shown = False
        self._limit_timer = QTimer(self)
        self._limit_timer.setSingleShot(True)
        self._limit_timer.timeout.connect(self.stop)

    @property
    def had_error(self) -> bool:
        return self._error_shown

    @property
    def is_active(self) -> bool:
        return self._transcriber is not None

    def start(self, api_key: str, model: str) -> None:
        if self.is_active:
            return
        if not api_key:
            self.failed.emit("Голосовой ввод работает через Gemini: добавьте ключ в «⚙ Настройках».")
            return
        self._final_text = ""
        self._interim_text = ""
        self._error_shown = False
        try:
            self._open_microphone()
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self._transcriber = self._factory(
            api_key,
            model=model,
            on_interim=self._bridge.interim.emit,
            on_final=self._bridge.final.emit,
            on_error=self._bridge.error.emit,
            on_closed=self._bridge.closed.emit,
        )
        self._transcriber.start()
        self._limit_timer.start(MAX_SECONDS * 1000)
        self.state_changed.emit(True)

    def stop(self) -> None:
        """Выключает микрофон; итоговый текст придёт через finished после ответа сервера."""
        self._limit_timer.stop()
        self._close_microphone()
        if self._transcriber is not None:
            rest = self._buffer.flush()
            if rest:
                self._transcriber.feed(rest)
            self._transcriber.stop()

    # --- микрофон
    def _open_microphone(self) -> None:
        from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices

        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            raise RuntimeError("Микрофон не найден. Подключите микрофон или проверьте «Параметры → Звук».")
        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            fmt = device.preferredFormat()
        names = {
            QAudioFormat.SampleFormat.UInt8: "uint8",
            QAudioFormat.SampleFormat.Int16: "int16",
            QAudioFormat.SampleFormat.Int32: "int32",
            QAudioFormat.SampleFormat.Float: "float",
        }
        sample_format = names.get(fmt.sampleFormat())
        if sample_format is None:
            raise RuntimeError("Формат звука микрофона не поддерживается.")
        self._fmt = (fmt.sampleRate(), fmt.channelCount(), sample_format)
        self._buffer = ChunkBuffer()
        self._source = QAudioSource(device, fmt, self)
        self._io = self._source.start()
        if self._io is None:
            self._source = None
            raise RuntimeError(
                "Нет доступа к микрофону. Разрешите его: «Параметры → Конфиденциальность → Микрофон → "
                "Разрешить классическим приложениям доступ к микрофону»."
            )
        self._io.readyRead.connect(self._on_audio)

    def _close_microphone(self) -> None:
        if self._source is not None:
            try:
                self._source.stop()
            except Exception:
                pass
        self._source = None
        self._io = None

    def _on_audio(self) -> None:
        if self._io is None or self._transcriber is None:
            return
        raw = bytes(self._io.readAll())
        if not raw:
            return
        pcm = convert_to_pcm16_mono_16k(raw, *self._fmt)
        for chunk in self._buffer.push(pcm):
            self._transcriber.feed(chunk)

    # --- события распознавания (уже в потоке интерфейса)
    def _current_text(self) -> str:
        return " ".join(t for t in (self._final_text, self._interim_text) if t).strip()

    def _on_interim(self, text: str) -> None:
        self._interim_text = text.strip()
        self.text_changed.emit(self._current_text())

    def _on_final(self, text: str) -> None:
        self._final_text = f"{self._final_text} {text.strip()}".strip()
        self._interim_text = ""
        self.text_changed.emit(self._current_text())

    def _on_error(self, message: str) -> None:
        if not self._error_shown:
            self._error_shown = True
            self.failed.emit(message)
        self._limit_timer.stop()
        self._close_microphone()

    def _on_closed(self) -> None:
        self._limit_timer.stop()
        self._close_microphone()
        self._transcriber = None
        text = self._current_text()
        self.state_changed.emit(False)
        self.finished.emit(text)
