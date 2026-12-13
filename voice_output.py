"""OpenAI TTS with separate speaker preview and VB-CABLE reply routes."""

import os
import queue
import tempfile
import threading
import wave

import numpy as np
import pyaudiowpatch as pyaudio
import openai_tts_client


TTS_SAMPLE_RATE = openai_tts_client.TTS_SAMPLE_RATE_HZ
CABLE_DEVICE_NAME = "CABLE Input"


class VoiceOutputError(RuntimeError):
    pass


def find_cable_output_device(audio, sample_rate=TTS_SAMPLE_RATE):
    candidates = []
    for index in range(audio.get_device_count()):
        try:
            device = audio.get_device_info_by_index(index)
            name = str(device.get("name", ""))
            if CABLE_DEVICE_NAME.casefold() not in name.casefold():
                continue
            if "VB-Audio" not in name or device.get("maxOutputChannels", 0) < 1:
                continue
            audio.is_format_supported(
                sample_rate,
                output_device=index,
                output_channels=1,
                output_format=pyaudio.paInt16,
            )
            host_api = audio.get_host_api_info_by_index(device["hostApi"])
            api_name = str(host_api.get("name", ""))
            priority = {
                "Windows WASAPI": 0,
                "Windows DirectSound": 1,
                "MME": 2,
            }.get(api_name, 3)
            candidates.append((priority, index, name))
        except Exception:
            continue

    if not candidates:
        raise VoiceOutputError(
            "VB-CABLE playback device was not found. Install VB-CABLE and reboot Windows."
        )

    _, device_index, device_name = min(candidates)
    return device_index, device_name


def find_default_speaker_output_device(audio):
    try:
        device = audio.get_default_output_device_info()
    except Exception as exc:
        raise VoiceOutputError(f"Could not find the Windows default speaker: {exc}") from exc

    name = str(device.get("name", ""))
    if "cable" in name.casefold() or "vb-audio" in name.casefold():
        raise VoiceOutputError(
            "The Windows default output is VB-CABLE. Select physical speakers in Windows Sound settings to preview suggestions."
        )
    if device.get("maxOutputChannels", 0) < 1:
        raise VoiceOutputError("The Windows default speaker has no output channels.")
    return int(device["index"]), name, device


def cable_device_available():
    try:
        audio = pyaudio.PyAudio()
    except Exception:
        return False
    try:
        find_cable_output_device(audio)
        return True
    except VoiceOutputError:
        return False
    finally:
        audio.terminate()


def synthesize_english_wav(text, api_key, voice, instructions=None):
    text = " ".join(str(text or "").split())
    if not text:
        raise VoiceOutputError("The English reply is empty.")

    path = None
    try:
        audio_bytes = openai_tts_client.synthesize_wav(
            text,
            api_key,
            voice,
            instructions=instructions,
        )
        descriptor, path = tempfile.mkstemp(prefix="lybra_openai_tts_", suffix=".wav")
        with os.fdopen(descriptor, "wb") as audio_file:
            audio_file.write(audio_bytes)

        with wave.open(path, "rb") as audio_file:
            if (
                audio_file.getnchannels() != 1
                or audio_file.getsampwidth() != 2
                or audio_file.getframerate() != TTS_SAMPLE_RATE
            ):
                raise VoiceOutputError("OpenAI TTS returned an unsupported WAV format.")
        return path
    except VoiceOutputError:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
        raise
    except Exception as exc:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
        raise VoiceOutputError(f"Could not synthesize the English reply: {exc}") from exc


class VoiceReplyService:
    """Synthesize replies on a worker thread and play only into VB-CABLE."""

    def __init__(self, status_callback=None, output_target="cable"):
        if output_target not in {"cable", "speaker"}:
            raise ValueError("Voice output target must be 'cable' or 'speaker'.")
        self._status_callback = status_callback or (lambda _message: None)
        self._output_target = output_target
        self._commands = queue.Queue()
        self._state_lock = threading.Lock()
        self._enabled = False
        self._api_key = ""
        self._voice = openai_tts_client.DEFAULT_VOICE
        self._instructions = openai_tts_client.DEFAULT_INSTRUCTIONS
        self._generation = 0
        self._shutdown = threading.Event()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def is_enabled(self):
        with self._state_lock:
            return self._enabled

    def output_available(self):
        if self._output_target == "cable":
            return cable_device_available()
        audio = pyaudio.PyAudio()
        try:
            find_default_speaker_output_device(audio)
            return True
        except VoiceOutputError:
            return False
        finally:
            audio.terminate()

    def set_tts_config(self, api_key, voice, instructions=None):
        api_key = (api_key or "").strip()
        voice = (voice or openai_tts_client.DEFAULT_VOICE).strip()
        instructions = (instructions or openai_tts_client.DEFAULT_INSTRUCTIONS).strip()
        with self._state_lock:
            changed = (
                self._api_key != api_key
                or self._voice != voice
                or self._instructions != instructions
            )
            self._api_key = api_key
            self._voice = voice
            self._instructions = instructions
        if changed:
            self.interrupt()

    def tts_configured(self):
        with self._state_lock:
            return bool(self._api_key and self._voice)

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        with self._state_lock:
            changed = self._enabled != enabled
            self._enabled = enabled
            if changed or not enabled:
                self._generation += 1
        if not enabled:
            self._clear_pending()

    def interrupt(self):
        with self._state_lock:
            self._generation += 1
        self._clear_pending()

    def speak(self, text, turn_revision):
        return self._queue_speech(text, turn_revision, require_enabled=True)

    def speak_manual(self, text):
        """Queue an explicitly requested voice reply even when auto mode is off."""
        return self._queue_speech(text, 0, require_enabled=False)

    def _queue_speech(self, text, turn_revision, require_enabled):
        text = " ".join(str(text or "").split())
        if not text:
            self._status_callback("No English reply to speak.")
            return False
        with self._state_lock:
            if (require_enabled and not self._enabled) or self._shutdown.is_set():
                return False
            if not self._api_key:
                self._status_callback("OpenAI API key is missing. Add it in Settings.")
                return False
            generation = self._generation
            api_key = self._api_key
            voice = self._voice
            instructions = self._instructions
        self._commands.put(
            (
                generation,
                int(turn_revision),
                text,
                api_key,
                voice,
                instructions,
                require_enabled,
            )
        )
        self._status_callback(
            "Preparing suggestion voice preview…"
            if self._output_target == "speaker"
            else "Preparing OpenAI voice reply for Chrome…"
        )
        return True

    def _clear_pending(self):
        while True:
            try:
                self._commands.get_nowait()
            except queue.Empty:
                return

    def _is_cancelled(self, generation, require_enabled=True):
        with self._state_lock:
            return (
                self._shutdown.is_set()
                or (require_enabled and not self._enabled)
                or self._generation != generation
            )

    def _play_wav(self, path, generation, require_enabled=True):
        audio = pyaudio.PyAudio()
        output_stream = None
        try:
            if self._output_target == "speaker":
                device_index, device_name, device_info = find_default_speaker_output_device(audio)
            else:
                device_index, device_name = find_cable_output_device(audio)
                device_info = None
            with wave.open(path, "rb") as audio_file:
                sample_rate = audio_file.getframerate()
                channels = audio_file.getnchannels()
                sample_width = audio_file.getsampwidth()
                frame_data = None
                if device_info is not None:
                    supported_format = None
                    preferred_rate = int(device_info.get("defaultSampleRate", sample_rate))
                    preferred_channels = min(2, int(device_info.get("maxOutputChannels", 1)))
                    candidates = [
                        (sample_rate, channels),
                        (preferred_rate, min(channels, preferred_channels)),
                        (preferred_rate, preferred_channels),
                    ]
                    for candidate_rate, candidate_channels in dict.fromkeys(candidates):
                        try:
                            audio.is_format_supported(
                                candidate_rate,
                                output_device=device_index,
                                output_channels=candidate_channels,
                                output_format=pyaudio.get_format_from_width(sample_width),
                            )
                            supported_format = (candidate_rate, candidate_channels)
                            break
                        except Exception:
                            continue
                    if supported_format is None:
                        raise VoiceOutputError(
                            f"The default speaker does not support OpenAI TTS's {sample_rate} Hz audio format."
                        )
                    sample_rate, channels = supported_format
                    if (sample_rate, channels) != (audio_file.getframerate(), audio_file.getnchannels()):
                        raw = audio_file.readframes(audio_file.getnframes())
                        source_channels = audio_file.getnchannels()
                        samples = np.frombuffer(raw, dtype="<i2").reshape(-1, source_channels)
                        mono = samples.astype(np.float32).mean(axis=1)
                        target_length = max(1, round(len(mono) * sample_rate / audio_file.getframerate()))
                        positions = np.arange(target_length, dtype=np.float64) * (
                            audio_file.getframerate() / sample_rate
                        )
                        converted = np.interp(positions, np.arange(len(mono)), mono)
                        if channels > 1:
                            converted = np.repeat(converted[:, None], channels, axis=1)
                        frame_data = np.clip(np.rint(converted), -32768, 32767).astype("<i2").tobytes()
                output_stream = audio.open(
                    format=audio.get_format_from_width(sample_width),
                    channels=channels,
                    rate=sample_rate,
                    output=True,
                    output_device_index=device_index,
                    frames_per_buffer=max(1, sample_rate // 10),
                )
                if frame_data is not None:
                    chunk_bytes = max(1, sample_rate // 10) * channels * sample_width
                    for offset in range(0, len(frame_data), chunk_bytes):
                        if self._is_cancelled(generation, require_enabled):
                            break
                        output_stream.write(frame_data[offset:offset + chunk_bytes])
                else:
                    while not self._is_cancelled(generation, require_enabled):
                        frames = audio_file.readframes(max(1, sample_rate // 10))
                        if not frames:
                            break
                        output_stream.write(frames)
            if not self._is_cancelled(generation, require_enabled):
                self._status_callback(
                    f"Suggestion preview played through {device_name}."
                    if self._output_target == "speaker"
                    else f"English reply sent to {device_name}."
                )
        except VoiceOutputError:
            raise
        except Exception as exc:
            target = "the speakers" if self._output_target == "speaker" else "VB-CABLE"
            raise VoiceOutputError(f"Could not send voice to {target}: {exc}") from exc
        finally:
            if output_stream is not None:
                try:
                    output_stream.stop_stream()
                except Exception:
                    pass
                try:
                    output_stream.close()
                except Exception:
                    pass
            try:
                audio.terminate()
            except Exception:
                pass

    def _run(self):
        while not self._shutdown.is_set():
            try:
                (
                    generation,
                    turn_revision,
                    text,
                    api_key,
                    voice,
                    instructions,
                    require_enabled,
                ) = self._commands.get(timeout=0.2)
            except queue.Empty:
                continue

            if self._is_cancelled(generation, require_enabled):
                continue

            audio_path = None
            try:
                self._status_callback(
                    "Creating suggestion voice preview…"
                    if self._output_target == "speaker"
                    else "Creating OpenAI voice reply…"
                )
                audio_path = synthesize_english_wav(
                    text,
                    api_key,
                    voice,
                    instructions,
                )
                if self._is_cancelled(generation, require_enabled):
                    continue
                self._status_callback(
                    "Playing suggestion through the speakers…"
                    if self._output_target == "speaker"
                    else "Speaking through the Chrome microphone…"
                )
                self._play_wav(audio_path, generation, require_enabled)
            except VoiceOutputError as exc:
                if not self._is_cancelled(generation, require_enabled):
                    self._status_callback(f"Voice reply error: {exc}")
            finally:
                if audio_path and os.path.exists(audio_path):
                    try:
                        os.remove(audio_path)
                    except OSError:
                        pass

    def close(self):
        self.set_enabled(False)
        self._shutdown.set()
        self._clear_pending()
        if self._worker.is_alive():
            self._worker.join(timeout=1.0)


class SpeakerPreviewService(VoiceReplyService):
    """Play clicked suggestion previews through Windows speakers only."""

    def __init__(self, status_callback=None):
        super().__init__(status_callback, output_target="speaker")
        self.set_enabled(True)

    def speak(self, text, turn_revision=0):
        self.interrupt()
        return super().speak(text, turn_revision)

    def close(self):
        super().close()
