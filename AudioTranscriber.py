import wave
import os
import queue
import threading
import tempfile
import custom_speech_recognition as sr
import io
import time
import pyaudiowpatch as pyaudio

PHRASE_TIMEOUT = 3.05
MAX_PHRASES = 10


class AudioTranscriber:
    def __init__(self, mic_source, speaker_source, model):
        self.transcript_lock = threading.RLock()
        self.transcript_data = {"You": [], "Speaker": []}
        self.manual_partner_data = []
        self.manual_my_reply_data = []
        self.transcript_changed_event = threading.Event()
        self.audio_model = model
        self.stream_reset_lock = threading.Lock()
        self.stream_reset_requested = set()
        self.audio_sources = {
            "You": {
                "sample_rate": mic_source.SAMPLE_RATE,
                "sample_width": mic_source.SAMPLE_WIDTH,
                "channels": mic_source.channels,
                "last_sample": bytes(),
                "last_spoken": None,
                "new_phrase": True,
                "generation": 0,
                "process_data_func": self.process_mic_data,
            },
            "Speaker": {
                "sample_rate": speaker_source.SAMPLE_RATE,
                "sample_width": speaker_source.SAMPLE_WIDTH,
                "channels": speaker_source.channels,
                "last_sample": bytes(),
                "last_spoken": None,
                "new_phrase": True,
                "generation": 0,
                "process_data_func": self.process_speaker_data,
            },
        }
        self.source_enabled = {"You": threading.Event(), "Speaker": threading.Event()}
        self.source_enabled["You"].set()
        self.source_enabled["Speaker"].set()

    def _request_stream_reset(self, *source_names):
        if not getattr(self.audio_model, "supports_streaming", False):
            return
        with self.stream_reset_lock:
            self.stream_reset_requested.update(source_names)

    def set_source_enabled(self, source_name, enabled, audio_queue=None):
        if source_name not in self.source_enabled:
            raise ValueError(f"Unknown audio source: {source_name}")

        source_enabled = self.source_enabled[source_name]
        if source_enabled.is_set() == bool(enabled):
            return

        if enabled:
            source_enabled.set()
        else:
            source_enabled.clear()

        with self.transcript_lock:
            source_info = self.audio_sources[source_name]
            source_info["generation"] += 1
            source_info["last_sample"] = bytes()
            source_info["last_spoken"] = None
            source_info["new_phrase"] = True

        if audio_queue is not None:
            while True:
                try:
                    audio_queue.get_nowait()
                except queue.Empty:
                    break

        self._request_stream_reset(source_name)

    def transcribe_audio_queue(self, speaker_queue, mic_queue):
        if getattr(self.audio_model, "supports_streaming", False):
            self.transcribe_streaming_audio_queues(speaker_queue, mic_queue)
            return

        while True:
            pending_transcriptions = []

            mic_data = []
            while True:
                try:
                    data, time_spoken = mic_queue.get_nowait()
                    if not self.source_enabled["You"].is_set():
                        continue
                    self.update_last_sample_and_phrase_status("You", data, time_spoken)
                    mic_data.append((data, time_spoken))
                except queue.Empty:
                    break

            speaker_data = []
            while True:
                try:
                    data, time_spoken = speaker_queue.get_nowait()
                    if not self.source_enabled["Speaker"].is_set():
                        continue
                    self.update_last_sample_and_phrase_status("Speaker", data, time_spoken)
                    speaker_data.append((data, time_spoken))
                except queue.Empty:
                    break

            if mic_data:
                source_info = self.audio_sources["You"]
                path = None
                generation = source_info["generation"]
                try:
                    fd, path = tempfile.mkstemp(suffix=".wav")
                    os.close(fd)
                    source_info["process_data_func"](source_info["last_sample"], path)
                    text = self.audio_model.get_transcription(path)
                    if (
                        text
                        and text.lower() != "you"
                        and self.source_enabled["You"].is_set()
                        and generation == source_info["generation"]
                    ):
                        latest_time = max(time for _, time in mic_data)
                        pending_transcriptions.append(("You", text, latest_time, generation))
                except Exception as exc:
                    print(f"Transcription error for You: {exc}")
                finally:
                    if path and os.path.exists(path):
                        os.unlink(path)

            if speaker_data:
                source_info = self.audio_sources["Speaker"]
                path = None
                generation = source_info["generation"]
                try:
                    fd, path = tempfile.mkstemp(suffix=".wav")
                    os.close(fd)
                    source_info["process_data_func"](source_info["last_sample"], path)
                    text = self.audio_model.get_transcription(path)
                    if (
                        text
                        and text.lower() != "you"
                        and self.source_enabled["Speaker"].is_set()
                        and generation == source_info["generation"]
                    ):
                        latest_time = max(time for _, time in speaker_data)
                        pending_transcriptions.append(("Speaker", text, latest_time, generation))
                except Exception as exc:
                    print(f"Transcription error for Speaker: {exc}")
                finally:
                    if path and os.path.exists(path):
                        os.unlink(path)

            if pending_transcriptions:
                pending_transcriptions.sort(key=lambda item: item[2])
                for who_spoke, text, time_spoken, generation in pending_transcriptions:
                    if (
                        not self.source_enabled[who_spoke].is_set()
                        or generation != self.audio_sources[who_spoke]["generation"]
                    ):
                        continue
                    self.update_transcript(who_spoke, text, time_spoken)
                self.transcript_changed_event.set()

            threading.Event().wait(0.1)

    def transcribe_streaming_audio_queues(self, speaker_queue, mic_queue):
        import numpy as np
        from scipy.signal import resample_poly
        from math import gcd

        stream_names = {"You": mic_queue, "Speaker": speaker_queue}
        while True:
            with self.stream_reset_lock:
                reset_streams = tuple(self.stream_reset_requested)
                self.stream_reset_requested.clear()
            if reset_streams:
                for who_spoke in reset_streams:
                    self.audio_model.reset_stream(who_spoke)
                    self.audio_sources[who_spoke]["last_sample"] = bytes()
                    self.audio_sources[who_spoke]["last_spoken"] = None
                    self.audio_sources[who_spoke]["new_phrase"] = True

            pending = []
            for who_spoke, audio_queue in stream_names.items():
                while True:
                    try:
                        data, time_spoken = audio_queue.get_nowait()
                        pending.append((time_spoken, who_spoke, data))
                    except queue.Empty:
                        break

            if not pending:
                threading.Event().wait(0.005)
                continue

            pending.sort(key=lambda item: item[0])
            for time_spoken, who_spoke, data in pending:
                if not self.source_enabled[who_spoke].is_set():
                    continue
                source_info = self.audio_sources[who_spoke]
                generation = source_info["generation"]
                try:
                    if source_info["sample_width"] != 2:
                        raise ValueError("Parakeet EOU streaming requires 16-bit PCM audio.")

                    samples = np.frombuffer(data, dtype="<i2")
                    channels = source_info["channels"] or 1
                    samples = samples[: len(samples) - (len(samples) % channels)]
                    if not len(samples):
                        continue
                    if channels > 1:
                        samples = samples.reshape(-1, channels).astype(np.float32).mean(axis=1)
                    else:
                        samples = samples.astype(np.float32, copy=False)

                    sample_rate = source_info["sample_rate"]
                    divisor = gcd(sample_rate, self.audio_model.sample_rate)
                    mono_16k = resample_poly(
                        samples,
                        self.audio_model.sample_rate // divisor,
                        sample_rate // divisor,
                    )
                    expected_samples = self.audio_model.frame_samples
                    if len(mono_16k) < expected_samples:
                        mono_16k = np.pad(mono_16k, (0, expected_samples - len(mono_16k)))
                    elif len(mono_16k) > expected_samples:
                        mono_16k = mono_16k[:expected_samples]
                    pcm_16k = np.clip(np.rint(mono_16k), -32768, 32767).astype("<i2").tobytes()

                    result = self.audio_model.transcribe_stream_chunk(pcm_16k, who_spoke)
                    if (
                        not self.source_enabled[who_spoke].is_set()
                        or generation != source_info["generation"]
                    ):
                        continue
                    text = (result.get("text") or "").strip()
                    is_final = bool(result.get("is_final"))
                    is_eou = bool(result.get("is_eou"))
                    if text:
                        self.update_transcript(
                            who_spoke,
                            text,
                            time_spoken,
                            is_final=is_final,
                            is_eou=is_eou,
                        )
                        source_info["new_phrase"] = False
                        self.transcript_changed_event.set()
                    if is_final:
                        source_info["new_phrase"] = True
                except Exception as exc:
                    print(f"Streaming transcription error for {who_spoke}: {exc}")

    def update_last_sample_and_phrase_status(self, who_spoke, data, time_spoken):
        source_info = self.audio_sources[who_spoke]
        if (
            source_info["last_spoken"]
            and time_spoken - source_info["last_spoken"] > PHRASE_TIMEOUT
        ):
            source_info["last_sample"] = bytes()
            source_info["new_phrase"] = True
        else:
            source_info["new_phrase"] = False

        source_info["last_sample"] += data
        source_info["last_spoken"] = time_spoken

    def process_mic_data(self, data, temp_file_name):
        audio_data = sr.AudioData(
            data,
            self.audio_sources["You"]["sample_rate"],
            self.audio_sources["You"]["sample_width"],
        )
        wav_data = io.BytesIO(audio_data.get_wav_data())
        with open(temp_file_name, "w+b") as file_handle:
            file_handle.write(wav_data.read())

    def process_speaker_data(self, data, temp_file_name):
        with wave.open(temp_file_name, "wb") as wave_file:
            wave_file.setnchannels(self.audio_sources["Speaker"]["channels"])
            audio = pyaudio.PyAudio()
            wave_file.setsampwidth(audio.get_sample_size(pyaudio.paInt16))
            wave_file.setframerate(self.audio_sources["Speaker"]["sample_rate"])
            wave_file.writeframes(data)

    def update_transcript(self, who_spoke, text, time_spoken, is_final=False, is_eou=False):
        with self.transcript_lock:
            transcript = self.transcript_data[who_spoke]
            if self.audio_sources[who_spoke]["new_phrase"] or not transcript:
                transcript.append((who_spoke, text, time_spoken, False, is_final, is_eou))
            else:
                if time_spoken < transcript[0][2]:
                    return
                was_marked = transcript[0][3]
                transcript[0] = (
                    who_spoke,
                    text,
                    time_spoken,
                    was_marked,
                    is_final,
                    is_eou,
                )
            transcript.sort(key=lambda entry: entry[2], reverse=True)
            del transcript[MAX_PHRASES:]

    def add_manual_partner_text(self, text):
        text = text.strip()
        if not text:
            return False

        with self.transcript_lock:
            self.manual_partner_data.append(
                ("Speaker", text, time.monotonic(), False, True, True)
            )
            self.manual_partner_data.sort(key=lambda entry: entry[2], reverse=True)
            del self.manual_partner_data[MAX_PHRASES:]

        return True

    def add_manual_my_reply(self, text):
        text = text.strip()
        if not text:
            return False

        with self.transcript_lock:
            self.manual_my_reply_data.append(
                ("You", text, time.monotonic(), True, True, True)
            )
            self.manual_my_reply_data.sort(key=lambda entry: entry[2], reverse=True)
            del self.manual_my_reply_data[MAX_PHRASES:]

        return True


    def get_transcript_entries(self):
        with self.transcript_lock:
            all_entries = (
                self.transcript_data["You"]
                + self.transcript_data["Speaker"]
                + self.manual_partner_data
                + self.manual_my_reply_data
            )
            combined = sorted(
                all_entries,
                key=lambda entry: entry[2],
                reverse=True,
            )[:MAX_PHRASES]
            return [
                {
                    "speaker": speaker,
                    "text": text,
                    "timestamp": timestamp,
                    "is_my_reply": is_my_reply,
                    "is_final": is_final,
                    "is_eou": is_eou,
                }
                for speaker, text, timestamp, is_my_reply, is_final, is_eou in combined
            ]

    def get_transcript(self):
        return "".join(
            f"{entry['speaker']}: [{entry['text']}]\n\n"
            for entry in self.get_transcript_entries()
        )

    def mark_latest_user_reply(self):
        with self.transcript_lock:
            transcript = self.transcript_data["You"]
            if not transcript or transcript[0][3]:
                return False
            speaker, text, timestamp, _, is_final, is_eou = transcript[0]
            transcript[0] = (speaker, text, timestamp, True, is_final, is_eou)
            return True

    def clear_transcript_data(self):
        with self.transcript_lock:
            self.transcript_data["You"].clear()
            self.transcript_data["Speaker"].clear()
            self.manual_partner_data.clear()
            self.manual_my_reply_data.clear()
            self.audio_sources["You"]["last_sample"] = bytes()
            self.audio_sources["Speaker"]["last_sample"] = bytes()
            self.audio_sources["You"]["new_phrase"] = True
            self.audio_sources["Speaker"]["new_phrase"] = True
            self.audio_sources["You"]["last_spoken"] = None
            self.audio_sources["Speaker"]["last_spoken"] = None
            self.audio_sources["You"]["generation"] += 1
            self.audio_sources["Speaker"]["generation"] += 1
            self._request_stream_reset("You", "Speaker")
