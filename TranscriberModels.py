import json
import os
import threading
from collections import deque

import ctranslate2
from faster_whisper import WhisperModel


def _environment_int(name, default):
    try:
        return max(0, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def get_model(use_api, use_parakeet_eou=False):
    if use_api and use_parakeet_eou:
        raise ValueError("--api and --parakeet-eou cannot be used together.")
    if use_parakeet_eou:
        return ParakeetEouTranscriber()
    if use_api:
        return NvidiaWhisperLargeV3Transcriber()
    return FasterWhisperTranscriber()


class ParakeetEouTranscriber:
    """Windows client for the local NeMo streaming service."""

    supports_streaming = True
    uses_eou = True
    sample_rate = 16000
    frame_samples = 1280  # NeMo consumes 80 ms at 16 kHz per inference step.
    frame_bytes = frame_samples * 2  # mono signed 16-bit PCM

    STREAM_IDS = {"You": 0, "Speaker": 1}

    def __init__(self, url=None):
        try:
            import numpy  # noqa: F401
            from scipy.signal import resample_poly  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(
                "Parakeet EOU client dependencies are missing. "
                "Install requirements-parakeet-client.txt."
            ) from exc
        self.url = url or os.environ.get("PARAKEET_EOU_URL", "ws://127.0.0.1:8765")
        self.socket = None
        self._connect()

    def _connect(self):
        try:
            import websocket
        except ImportError as exc:
            raise RuntimeError(
                "Parakeet EOU client dependencies are missing. "
                "Install requirements-parakeet-client.txt."
            ) from exc

        try:
            self.socket = websocket.create_connection(self.url, timeout=5)
            self.socket.send(json.dumps({"type": "hello", "sample_rate": self.sample_rate}))
            response = json.loads(self.socket.recv())
        except Exception as exc:
            self.close()
            raise RuntimeError(
                f"Could not connect to Parakeet EOU at {self.url}. "
                "Start parakeet_eou_server.py in the Linux/WSL NeMo environment first."
            ) from exc
        if response.get("type") != "ready":
            self.close()
            raise RuntimeError(response.get("error", "Parakeet EOU service did not become ready."))
        self.socket.settimeout(10)
        print(f"[INFO] Connected to Parakeet EOU service at {self.url}")

    def transcribe_stream_chunk(self, audio, stream_id):
        if stream_id not in self.STREAM_IDS:
            raise ValueError(f"Unknown Parakeet stream: {stream_id}")
        if len(audio) != self.frame_bytes:
            raise ValueError(
                f"Expected {self.frame_bytes} bytes of 80 ms PCM audio, got {len(audio)}."
            )

        frame = bytes((self.STREAM_IDS[stream_id],)) + audio
        try:
            self.socket.send_binary(frame)
            response = json.loads(self.socket.recv())
        except Exception:
            self.close()
            self._connect()
            self.socket.send_binary(frame)
            response = json.loads(self.socket.recv())
        if response.get("type") == "error":
            raise RuntimeError(response.get("error", "Parakeet EOU inference failed."))
        if response.get("type") != "transcript" or response.get("stream_id") != stream_id:
            raise RuntimeError("Unexpected response from the Parakeet EOU service.")
        return response

    def reset_stream(self, stream_id):
        if self.socket is not None and stream_id in self.STREAM_IDS:
            try:
                self.socket.send(json.dumps({"type": "reset", "stream_id": stream_id}))
            except Exception:
                self.close()

    def close(self):
        if self.socket is not None:
            try:
                self.socket.close()
            except Exception:
                pass
            self.socket = None


class FasterWhisperTranscriber:
    def __init__(self):
        print("[INFO] Loading Faster Whisper model...")
        try:
            use_cuda = ctranslate2.get_cuda_device_count() > 0
        except RuntimeError:
            use_cuda = False
        device = "cuda" if use_cuda else "cpu"
        compute_type = "float16" if use_cuda else "int8"
        self.model = WhisperModel("tiny.en", device=device, compute_type=compute_type)
        print(f"[INFO] Faster Whisper using GPU: {use_cuda}")

    def get_transcription(self, wav_file_path):
        try:
            segments, _ = self.model.transcribe(wav_file_path, beam_size=5)
            full_text = " ".join(segment.text for segment in segments)
            return full_text.strip()
        except Exception as exc:
            print(exc)
            return ""


class NvidiaWhisperLargeV3Transcriber:
    """Endpoint audio locally, then send each complete utterance to NVIDIA Riva."""

    supports_streaming = True
    uses_eou = True
    requires_api_key = True
    sample_rate = 16000
    frame_samples = 1280  # Capture path supplies 80 ms frames at 16 kHz.
    frame_bytes = frame_samples * 2

    NVCF_HOST = "grpc.nvcf.nvidia.com:443"
    FUNCTION_ID = "b702f636-f60c-4a3d-a6f4-f3568c13bd7d"
    FRAME_BYTES_20MS = 640
    PRE_ROLL_FRAMES = 15
    MIN_VOICED_FRAMES = 8
    EOU_SILENCE_FRAMES = max(
        1,
        _environment_int("WHISPER_EOU_SILENCE_MS", 1200) // 20,
    )
    # Whisper returns a completed utterance after the local VAD endpoint. No
    # extra timer is needed: the auto-suggestion path rechecks that Partner
    # audio has not resumed before sending the completed transcript.
    suggestion_settle_ms = _environment_int("WHISPER_SUGGESTION_SETTLE_MS", 0)
    STREAM_IDS = {"You", "Speaker"}

    def __init__(self, api_key_provider=None, riva_module=None):
        try:
            import webrtcvad
        except ImportError as exc:
            raise RuntimeError(
                "Whisper Large v3 EOU dependencies are missing. "
                "Install requirements.txt, including webrtcvad-wheels."
            ) from exc

        self.api_key_provider = api_key_provider or self._load_saved_api_key
        self._riva = riva_module
        self._service = None
        self._service_key = None
        self._auth = None
        self._states = {
            stream_id: self._new_state(webrtcvad.Vad(2))
            for stream_id in self.STREAM_IDS
        }
        self._request_lock = threading.Lock()
        print(
            "[INFO] Whisper Large v3 selected. Audio is buffered per speaker and sent "
            f"to NVIDIA Riva after {self.EOU_SILENCE_FRAMES * 20} ms of silence."
        )

    @staticmethod
    def _load_saved_api_key():
        try:
            import secret_store

            return secret_store.load_whisper_api_key().strip()
        except Exception:
            return os.environ.get(
                "NVIDIA_WHISPER_API_KEY",
                os.environ.get("WHISPER_NVIDIA_API_KEY", os.environ.get("NVIDIA_API_KEY", "")),
            ).strip()

    @classmethod
    def _new_state(cls, vad):
        return {
            "vad": vad,
            "pending": bytearray(),
            "pre_roll": deque(maxlen=cls.PRE_ROLL_FRAMES),
            "audio": [],
            "speech_active": False,
            "voiced_frames": 0,
            "silence_frames": 0,
        }

    def reset_stream(self, stream_id):
        if stream_id not in self._states:
            return
        vad = self._states[stream_id]["vad"]
        self._states[stream_id] = self._new_state(vad)

    def is_speech_active(self, stream_id):
        return bool(
            stream_id in self._states
            and self._states[stream_id]["speech_active"]
        )

    def transcribe_stream_chunk(self, audio, stream_id):
        if stream_id not in self._states:
            raise ValueError(f"Unknown Whisper stream: {stream_id}")
        if len(audio) != self.frame_bytes:
            raise ValueError(
                f"Expected {self.frame_bytes} bytes of 80 ms PCM audio, got {len(audio)}."
            )

        state = self._states[stream_id]
        state["pending"].extend(audio)
        completed_audio = None

        while len(state["pending"]) >= self.FRAME_BYTES_20MS:
            frame = bytes(state["pending"][: self.FRAME_BYTES_20MS])
            del state["pending"][: self.FRAME_BYTES_20MS]
            is_speech = state["vad"].is_speech(frame, self.sample_rate)

            if not state["speech_active"]:
                state["pre_roll"].append(frame)
                if is_speech:
                    state["speech_active"] = True
                    state["audio"] = list(state["pre_roll"])
                    state["pre_roll"].clear()
                    state["voiced_frames"] = 1
                    state["silence_frames"] = 0
                continue

            state["audio"].append(frame)
            if is_speech:
                state["voiced_frames"] += 1
                state["silence_frames"] = 0
                continue

            state["silence_frames"] += 1
            if state["silence_frames"] >= self.EOU_SILENCE_FRAMES:
                if state["voiced_frames"] >= self.MIN_VOICED_FRAMES:
                    completed_audio = b"".join(state["audio"])
                state["audio"] = []
                state["speech_active"] = False
                state["voiced_frames"] = 0
                state["silence_frames"] = 0
                state["pre_roll"].clear()
                break

        if completed_audio is None:
            return {"text": "", "is_final": False, "is_eou": False}

        text = self._transcribe_complete_utterance(completed_audio)
        return {"text": text, "is_final": True, "is_eou": True}

    def _transcribe_complete_utterance(self, audio):
        api_key = (self.api_key_provider() or "").strip()
        if not api_key:
            raise RuntimeError(
                "Whisper API key is missing. Add it in the Whisper Settings section and save it."
            )

        if self._riva is None:
            try:
                import riva.client as riva
            except ImportError as exc:
                raise RuntimeError(
                    "NVIDIA Riva client is missing. Install requirements.txt."
                ) from exc
        else:
            riva = self._riva

        config = riva.RecognitionConfig(
            encoding=riva.AudioEncoding.LINEAR_PCM,
            sample_rate_hertz=self.sample_rate,
            language_code="multi",
            max_alternatives=1,
            enable_automatic_punctuation=True,
        )
        with self._request_lock:
            if self._service is None or self._service_key != api_key:
                self._close_service()
                self._auth = riva.Auth(
                    use_ssl=True,
                    uri=self.NVCF_HOST,
                    metadata_args=[
                        ["function-id", self.FUNCTION_ID],
                        ["authorization", f"Bearer {api_key}"],
                    ],
                )
                self._service = riva.ASRService(self._auth)
                self._service_key = api_key
            response = self._service.offline_recognize(audio, config)

        if not response.results:
            return ""
        return response.results[0].alternatives[0].transcript.strip()

    def _close_service(self):
        auth = self._auth
        channel = getattr(auth, "channel", None)
        if channel is not None:
            try:
                channel.close()
            except Exception:
                pass
        self._auth = None
        self._service = None
        self._service_key = None

    def close(self):
        with self._request_lock:
            self._close_service()
