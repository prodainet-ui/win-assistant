"""Голосовой ввод (Live): преобразование звука и сессия распознавания без сети."""

from __future__ import annotations

import math
import time
from array import array
from contextlib import asynccontextmanager
from types import SimpleNamespace

from assistant.voice import (
    CHUNK_BYTES,
    ChunkBuffer,
    LiveTranscriber,
    convert_to_pcm16_mono_16k,
)


def _sine(rate: int, seconds: float, channels: int, typecode: str, scale: float) -> bytes:
    frames = int(rate * seconds)
    data = array(typecode)
    for i in range(frames):
        v = math.sin(2 * math.pi * 440 * i / rate) * 0.5 * scale
        for _ in range(channels):
            data.append(int(v) if typecode != "f" else v)
    return data.tobytes()


def test_passthrough_when_already_16k_mono_int16() -> None:
    raw = _sine(16000, 0.1, 1, "h", 32767)
    assert convert_to_pcm16_mono_16k(raw, 16000, 1, "int16") == raw


def test_48k_stereo_float_becomes_16k_mono_int16() -> None:
    raw = _sine(48000, 0.5, 2, "f", 1.0)
    out = convert_to_pcm16_mono_16k(raw, 48000, 2, "float")
    assert len(out) == 16000 * 0.5 * 2  # 8000 сэмплов по 2 байта
    samples = array("h")
    samples.frombytes(out)
    assert max(samples) > 10000  # сигнал не потерялся
    assert min(samples) < -10000


def test_44100_int16_resampled_length() -> None:
    raw = _sine(44100, 1.0, 1, "h", 32767)
    out = convert_to_pcm16_mono_16k(raw, 44100, 1, "int16")
    assert abs(len(out) // 2 - 16000) <= 1


def test_chunk_buffer_splits_into_100ms_chunks() -> None:
    buf = ChunkBuffer()
    chunks = buf.push(b"\x00" * (CHUNK_BYTES * 2 + 10))
    assert [len(c) for c in chunks] == [CHUNK_BYTES, CHUNK_BYTES]
    assert len(buf.flush()) == 10
    assert buf.flush() == b""


class FakeSession:
    """Имитирует Live-сессию: отвечает промежуточным и окончательным текстом."""

    def __init__(self, script: list[dict]) -> None:
        self.sent_audio: list[bytes] = []
        self.ended = False
        self._script = list(script)

    async def send_realtime_input(self, audio=None, audio_stream_end=None):  # noqa: ANN001
        if audio_stream_end:
            self.ended = True
            return
        data = audio["data"] if isinstance(audio, dict) else audio.data
        self.sent_audio.append(data)

    async def receive(self):
        import asyncio

        while not self._script and not self.ended:
            await asyncio.sleep(0.01)
        while self._script:
            item = self._script.pop(0)
            content = SimpleNamespace(
                interim_input_transcription=SimpleNamespace(text=item["interim"]) if "interim" in item else None,
                input_transcription=SimpleNamespace(text=item["final"]) if "final" in item else None,
                turn_complete=item.get("turn_complete", False),
            )
            yield SimpleNamespace(server_content=content)
        if self.ended:
            yield SimpleNamespace(server_content=SimpleNamespace(
                interim_input_transcription=None, input_transcription=None, turn_complete=True))


def _run_session(script: list[dict], chunks: int = 3) -> tuple[FakeSession, dict]:
    session = FakeSession(script)
    events: dict = {"interim": [], "final": [], "error": [], "closed": 0}

    @asynccontextmanager
    async def connect():
        yield session

    tr = LiveTranscriber(
        "key",
        connect_fn=connect,
        on_interim=events["interim"].append,
        on_final=events["final"].append,
        on_error=events["error"].append,
        on_closed=lambda: events.__setitem__("closed", events["closed"] + 1),
        final_wait=2.0,
    )
    tr.start()
    for _ in range(chunks):
        tr.feed(b"\x01\x00" * 1600)
    time.sleep(0.2)
    tr.stop()
    tr.join(5)
    return session, events


def test_live_session_streams_audio_and_reports_text() -> None:
    session, events = _run_session([
        {"interim": "освободи"},
        {"interim": "освободи место"},
        {"final": "Освободи место."},
    ])
    assert len(session.sent_audio) == 3
    assert session.ended is True  # отправлен конец потока
    assert events["interim"] == ["освободи", "освободи место"]
    assert events["final"] == ["Освободи место."]
    assert events["error"] == []
    assert events["closed"] == 1


def test_live_session_error_is_reported_not_raised() -> None:
    events: dict = {"error": [], "closed": 0}

    @asynccontextmanager
    async def broken():
        raise RuntimeError("403 API key not valid")
        yield  # pragma: no cover

    tr = LiveTranscriber(
        "bad",
        connect_fn=broken,
        on_error=events["error"].append,
        on_closed=lambda: events.__setitem__("closed", 1),
    )
    tr.start()
    tr.stop()
    tr.join(5)
    assert events["closed"] == 1
    assert len(events["error"]) == 1
    assert "ключ" in events["error"][0]
