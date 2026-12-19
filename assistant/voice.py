"""Голосовой ввод в реальном времени (Live): микрофон → Gemini Live API (gemini-3.5-transcribe-live).

Звук отправляется кусками по ~100 мс (PCM 16 бит, 16 кГц, моно); сервер возвращает
промежуточный текст (пока человек говорит) и окончательный (когда фраза закончилась).
Сетевая часть работает в отдельном потоке со своим asyncio-циклом, чтобы не тормозить окно.
"""

from __future__ import annotations

import asyncio
import queue
import sys
import threading
from array import array
from typing import Any, Callable

TARGET_RATE = 16000
MIME_TYPE = f"audio/pcm;rate={TARGET_RATE}"
CHUNK_BYTES = 3200  # 100 мс: 16000 сэмплов/с × 2 байта × 0,1 с
DEFAULT_MODEL = "gemini-3.5-transcribe-live"
DEFAULT_LANGUAGE = "ru-RU"
MAX_SECONDS = 120  # защита от забытого включённого микрофона (лимит сессии Google — 10 минут)


# ---------------------------------------------------------------- преобразование звука

def _decode_frames(data: bytes, channels: int, sample_format: str) -> list[float]:
    """Байты → список моно-сэмплов в диапазоне [-1, 1] (каналы усредняются)."""
    fmt = sample_format.lower()
    if fmt == "int16":
        arr = array("h")
        usable = len(data) - (len(data) % 2)
        arr.frombytes(data[:usable])
        scale = 32768.0
    elif fmt == "int32":
        arr = array("i")
        usable = len(data) - (len(data) % 4)
        arr.frombytes(data[:usable])
        scale = 2147483648.0
    elif fmt == "float":
        arr = array("f")
        usable = len(data) - (len(data) % 4)
        arr.frombytes(data[:usable])
        scale = 1.0
    elif fmt == "uint8":
        arr = array("B", data)
        return _mono([(v - 128) / 128.0 for v in arr], channels)
    else:
        raise ValueError(f"Неподдерживаемый формат звука: {sample_format}")
    if sys.byteorder != "little":
        arr.byteswap()
    return _mono([v / scale for v in arr], channels)


def _mono(samples: list[float], channels: int) -> list[float]:
    if channels <= 1:
        return samples
    frames = len(samples) // channels
    return [sum(samples[i * channels:(i + 1) * channels]) / channels for i in range(frames)]


def _resample(samples: list[float], src_rate: int, dst_rate: int) -> list[float]:
    if src_rate == dst_rate or not samples:
        return samples
    out_len = int(len(samples) * dst_rate / src_rate)
    step = src_rate / dst_rate
    last = len(samples) - 1
    out: list[float] = []
    for i in range(out_len):
        pos = i * step
        j = int(pos)
        frac = pos - j
        a = samples[j]
        b = samples[j + 1] if j < last else a
        out.append(a + (b - a) * frac)
    return out


def convert_to_pcm16_mono_16k(data: bytes, sample_rate: int, channels: int, sample_format: str) -> bytes:
    """Любой формат микрофона → PCM 16 бит, моно, 16 кГц, little-endian (что ждёт Live API)."""
    if sample_rate == TARGET_RATE and channels == 1 and sample_format.lower() == "int16":
        return data[: len(data) - (len(data) % 2)]
    samples = _resample(_decode_frames(data, channels, sample_format), sample_rate, TARGET_RATE)
    out = array("h", (max(-32768, min(32767, int(round(s * 32767)))) for s in samples))
    if sys.byteorder != "little":
        out.byteswap()
    return out.tobytes()


class ChunkBuffer:
    """Копит мелкие порции звука и отдаёт куски по ~100 мс."""

    def __init__(self, chunk_bytes: int = CHUNK_BYTES) -> None:
        self.chunk_bytes = chunk_bytes
        self._buf = bytearray()

    def push(self, data: bytes) -> list[bytes]:
        self._buf.extend(data)
        chunks: list[bytes] = []
        while len(self._buf) >= self.chunk_bytes:
            chunks.append(bytes(self._buf[: self.chunk_bytes]))
            del self._buf[: self.chunk_bytes]
        return chunks

    def flush(self) -> bytes:
        rest = bytes(self._buf)
        self._buf.clear()
        return rest


# ---------------------------------------------------------------- сессия Live API

def _make_blob(chunk: bytes) -> Any:
    try:
        from google.genai import types

        return types.Blob(data=chunk, mime_type=MIME_TYPE)
    except Exception:  # SDK недоступен (тесты)
        return {"data": chunk, "mime_type": MIME_TYPE}


def _text_of(obj: Any) -> str:
    if obj is None:
        return ""
    if isinstance(obj, dict):
        return str(obj.get("text") or "")
    return str(getattr(obj, "text", "") or "")


def _field(obj: Any, name: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


class LiveTranscriber:
    """Поток распознавания: feed(pcm) — отправить звук, stop() — закончить и дождаться итогового текста.

    Колбэки вызываются из фонового потока; в интерфейсе их нужно передавать через сигналы Qt.
    """

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_MODEL,
        language: str = DEFAULT_LANGUAGE,
        on_interim: Callable[[str], None] | None = None,
        on_final: Callable[[str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_closed: Callable[[], None] | None = None,
        connect_fn: Callable[[], Any] | None = None,
        final_wait: float = 4.0,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.language = language
        self.on_interim = on_interim or (lambda _t: None)
        self.on_final = on_final or (lambda _t: None)
        self.on_error = on_error or (lambda _m: None)
        self.on_closed = on_closed or (lambda: None)
        self._connect_fn = connect_fn
        self.final_wait = final_wait
        self._audio: queue.Queue[bytes | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stopping = threading.Event()

    # --- публичное API
    def start(self) -> None:
        self._thread = threading.Thread(target=self._thread_main, name="LiveTranscriber", daemon=True)
        self._thread.start()

    def feed(self, pcm16k: bytes) -> None:
        if pcm16k and not self._stopping.is_set():
            self._audio.put(pcm16k)

    def stop(self) -> None:
        if not self._stopping.is_set():
            self._stopping.set()
            self._audio.put(None)

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    # --- внутреннее
    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as exc:  # на всякий случай: ошибка не должна ронять приложение
            self.on_error(str(exc))
        finally:
            self.on_closed()

    def _default_connect(self) -> Any:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.api_key)
        try:
            transcription = types.AudioTranscriptionConfig(language_codes=[self.language])
        except Exception:  # старая версия SDK без language_codes
            transcription = types.AudioTranscriptionConfig()
        config = types.LiveConnectConfig(response_modalities=["TEXT"], input_audio_transcription=transcription)
        return client.aio.live.connect(model=self.model, config=config)

    async def _run(self) -> None:
        connect = self._connect_fn or self._default_connect
        try:
            async with connect() as session:
                sender = asyncio.create_task(self._send_loop(session))
                receiver = asyncio.create_task(self._recv_loop(session))
                done, _ = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_EXCEPTION)
                for task in done:
                    if task.exception() is not None:
                        for other in (sender, receiver):
                            other.cancel()
                        self.stop()
                        raise task.exception()  # type: ignore[misc]
                if receiver in done:  # сервер закрыл сессию сам — заканчиваем и отправку
                    self.stop()
                await sender
                try:
                    await asyncio.wait_for(receiver, timeout=self.final_wait)
                except asyncio.TimeoutError:
                    receiver.cancel()
        except Exception as exc:
            self.on_error(_friendly_error(exc))

    async def _send_loop(self, session: Any) -> None:
        loop = asyncio.get_running_loop()
        started = loop.time()
        while True:
            chunk = await asyncio.to_thread(self._audio.get)
            if chunk is None or loop.time() - started > MAX_SECONDS:
                break
            await session.send_realtime_input(audio=_make_blob(chunk))
        self._stopping.set()
        try:
            await session.send_realtime_input(audio_stream_end=True)
        except Exception:
            pass  # сессия уже закрыта сервером — итоговый текст всё равно получен

    async def _recv_loop(self, session: Any) -> None:
        while True:
            got_any = False
            async for message in session.receive():
                got_any = True
                content = _field(message, "server_content")
                if content is None:
                    continue
                interim = _text_of(_field(content, "interim_input_transcription"))
                if interim:
                    self.on_interim(interim)
                final = _text_of(_field(content, "input_transcription"))
                if final:
                    self.on_final(final)
                if self._stopping.is_set() and _field(content, "turn_complete"):
                    return
            if self._stopping.is_set() and not got_any:
                return
            if not got_any:
                await asyncio.sleep(0.05)


def _friendly_error(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "api key" in low or "permission" in low or "401" in low or "403" in low:
        return "Gemini отклонил ключ. Проверьте ключ в «⚙ Настройках»."
    if "429" in low or "quota" in low or "resource_exhausted" in low:
        return "Исчерпан лимит Gemini для голосового ввода. Попробуйте позже."
    if "not found" in low or "404" in low:
        return "Модель голосового ввода не найдена. Проверьте её название в «⚙ Настройках»."
    return f"Ошибка голосового ввода: {text}"
