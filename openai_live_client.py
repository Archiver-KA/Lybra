"""GPT-Live audio session used for low-latency partner transcription."""

import asyncio
import base64
import json
import queue
import threading

import numpy as np
from scipy.signal import resample_poly


LIVE_MODEL = "gpt-live-1.1"
LIVE_ENDPOINT = "wss://api.openai.com/v1/live/sessions"
LIVE_SAMPLE_RATE = 24000
LIVE_FRAME_SAMPLES = 1920  # 80 ms at 24 kHz


class OpenAILiveClient:
    def __init__(self, api_key, audio_queue, on_transcript, on_status=None, instructions=None):
        self.api_key = (api_key or "").strip()
        self.audio_queue = audio_queue
        self.on_transcript = on_transcript
        self.on_status = on_status or (lambda _status, _detail="": None)
        self.instructions = (instructions or "").strip() or (
            "You are a silent transcription listener for a meeting. The incoming audio is only "
            "the other meeting participant. Do not answer, greet, or speak to anyone. Produce "
            "accurate input transcript events and remain silent."
        )
        self._stop_requested = threading.Event()
        self._thread = None
        self._started = threading.Event()

    def start(self):
        if not self.api_key:
            raise ValueError("OpenAI API key is missing.")
        if self._thread and self._thread.is_alive():
            return
        self._stop_requested.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout=3.0):
        self._stop_requested.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def is_started(self):
        return self._started.is_set()

    def _notify(self, status, detail=""):
        try:
            self.on_status(status, detail)
        except Exception:
            pass

    def _run(self):
        try:
            asyncio.run(self._run_session())
        except Exception as exc:
            if not self._stop_requested.is_set():
                self._notify("error", str(exc))

    async def _run_session(self):
        try:
            from websockets.asyncio.client import connect
        except ImportError as exc:
            raise RuntimeError(
                "GPT-Live WebSocket support is unavailable. Install dependencies with: "
                "pip install -r requirements.txt."
            ) from exc

        async with connect(
            LIVE_ENDPOINT,
            additional_headers={"Authorization": f"Bearer {self.api_key}"},
            open_timeout=30,
            ping_interval=20,
            ping_timeout=20,
        ) as connection:
            await connection.send(
                json.dumps(
                    {
                        "type": "session.start",
                        "session": {
                            "model": LIVE_MODEL,
                            "instructions": self.instructions,
                            "audio": {
                                "format": {"type": "audio/pcm", "rate": LIVE_SAMPLE_RATE},
                                "output": {"voice": "marin"},
                            },
                        },
                    }
                )
            )

            def process_event(event):
                event_type = event.get("type", "")
                if event_type == "session.input_transcript.delta":
                    text = event.get("delta", "") or ""
                    if text:
                        try:
                            self.on_transcript(
                                text,
                                event.get("start_ms"),
                                event.get("end_ms"),
                            )
                        except Exception:
                            pass
                elif event_type == "error":
                    error = event.get("error") or {}
                    message = error.get("message") or event.get("message") or str(event)
                    raise RuntimeError(f"GPT-Live session error: {message}")
                return event_type

            try:
                while True:
                    payload = await asyncio.wait_for(connection.recv(), timeout=30)
                    event = json.loads(payload)
                    event_type = process_event(event)
                    if event_type == "session.started":
                        self._started.set()
                        session = event.get("session") or {}
                        self._notify("connected", session.get("id", ""))
                        break
                    if event_type == "session.closed":
                        self._notify("closed", "")
                        return
            except asyncio.TimeoutError as exc:
                raise TimeoutError("GPT-Live did not start within 30 seconds.") from exc

            loop = asyncio.get_running_loop()

            async def send_audio():
                try:
                    while not self._stop_requested.is_set():
                        try:
                            item = await loop.run_in_executor(
                                None, self.audio_queue.get, True, 0.1
                            )
                        except queue.Empty:
                            continue
                        data = item[0] if isinstance(item, tuple) else item
                        if not data:
                            continue
                        samples = np.frombuffer(data, dtype="<i2")
                        if samples.size == 0:
                            continue
                        samples_24k = resample_poly(samples, 3, 2)
                        samples_24k = np.clip(
                            np.rint(samples_24k), -32768, 32767
                        ).astype("<i2", copy=False)
                        for offset in range(0, len(samples_24k), LIVE_FRAME_SAMPLES):
                            if self._stop_requested.is_set():
                                break
                            frame = samples_24k[offset:offset + LIVE_FRAME_SAMPLES]
                            await connection.send(
                                json.dumps(
                                    {
                                        "type": "session.input_audio.append",
                                        "audio": base64.b64encode(
                                            frame.tobytes()
                                        ).decode("ascii"),
                                    }
                                )
                            )
                            await asyncio.sleep(len(frame) / LIVE_SAMPLE_RATE)
                    try:
                        await connection.send(json.dumps({"type": "session.close"}))
                    except Exception:
                        pass
                except Exception as exc:
                    if not self._stop_requested.is_set():
                        self._notify("error", str(exc))
                        self._stop_requested.set()
                        try:
                            await connection.close()
                        except Exception:
                            pass

            sender = asyncio.create_task(send_audio())
            try:
                async for payload in connection:
                    event = json.loads(payload)
                    event_type = process_event(event)
                    if event_type == "session.closed":
                        self._notify("closed", "")
                        break
            finally:
                self._stop_requested.set()
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
                self._started.clear()
        self._notify("closed", "")
