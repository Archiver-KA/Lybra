import custom_speech_recognition as sr
import capture_system_or_process_audio as cspa
import ctypes
from ctypes import wintypes
import queue
import threading
import time
from array import array

RECORD_TIMEOUT = 3
ENERGY_THRESHOLD = 1000
DYNAMIC_ENERGY_THRESHOLD = False

class BaseRecorder:
    def __init__(self, source):
        self.recorder = sr.Recognizer()
        self.recorder.energy_threshold = ENERGY_THRESHOLD
        self.recorder.dynamic_energy_threshold = DYNAMIC_ENERGY_THRESHOLD

        if source is None:
            raise ValueError("audio source can't be None")

        self.source = source
        self.capture_enabled = threading.Event()
        self.capture_enabled.set()
        self._stream_lock = threading.RLock()
        self._stream_open = False
        self._stream_mode = None
        self._audio_queue = None
        self._stream_stop_event = None
        self._stream_thread = None
        self._background_stop = None
        self._background_callback = None
        self._phrase_time_limit = None

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if not enabled:
            self.capture_enabled.clear()
            if self._stream_mode is True:
                with self._stream_lock:
                    self._close_stream()
            elif self._stream_mode is False and self._background_stop is not None:
                stop = self._background_stop
                self._background_stop = None
                stop(wait_for_stop=True)
            return

        if self.capture_enabled.is_set():
            return

        if self._stream_mode is True:
            with self._stream_lock:
                if not self._stream_open:
                    self.source.__enter__()
                    self._stream_open = True
            self.capture_enabled.set()
        elif self._stream_mode is False and self._audio_queue is not None:
            self.capture_enabled.set()
            try:
                self._start_background_listener()
            except Exception:
                self.capture_enabled.clear()
                raise
        else:
            self.capture_enabled.set()

    def _close_stream(self):
        if not self._stream_open:
            return
        try:
            self.source.__exit__(None, None, None)
        finally:
            self._stream_open = False

    def _start_background_listener(self):
        if self._background_callback is None or self._audio_queue is None:
            return
        self._background_stop = self.recorder.listen_in_background(
            self.source,
            self._background_callback,
            phrase_time_limit=self._phrase_time_limit,
        )

    def is_enabled(self):
        return self.capture_enabled.is_set()

    def adjust_for_noise(self, device_name, msg):
        print(f"[INFO] Adjusting for ambient noise from {device_name}. " + msg)
        with self.source:
            self.recorder.adjust_for_ambient_noise(self.source)
        print(f"[INFO] Completed ambient noise adjustment for {device_name}.")

    def record_into_queue(self, audio_queue, stream_audio=False, additional_queues=None):
        self._audio_queue = audio_queue
        destination_queues = [audio_queue, *(additional_queues or [])]

        def enqueue_to_queue(destination_queue, data, time_spoken, drop_oldest=False):
            try:
                destination_queue.put_nowait((data, time_spoken))
            except queue.Full:
                if not drop_oldest:
                    destination_queue.put((data, time_spoken))
                    return
                try:
                    destination_queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    destination_queue.put_nowait((data, time_spoken))
                except queue.Full:
                    pass

        def enqueue_audio(data, time_spoken):
            for index, destination_queue in enumerate(destination_queues):
                enqueue_to_queue(destination_queue, data, time_spoken, drop_oldest=index > 0)

        # A secondary consumer (GPT-Live) needs continuous audio. When the
        # local transcriber is utterance-based, assemble the primary queue from
        # the same 80 ms capture frames so both consumers share one capture.
        dual_stream = bool(additional_queues) and not stream_audio
        self._stream_mode = bool(stream_audio or dual_stream)
        if self._stream_mode:
            stop_event = threading.Event()
            self._stream_stop_event = stop_event
            if self.capture_enabled.is_set():
                try:
                    self.source.__enter__()
                    self._stream_open = True
                except Exception as exc:
                    print(f"Audio source error: {exc}")
                    raise

            def record_stream():
                phrase_data = bytearray()
                phrase_started_at = None
                last_voice_at = None

                def flush_phrase(time_spoken):
                    nonlocal phrase_started_at, last_voice_at
                    if phrase_data:
                        enqueue_to_queue(audio_queue, bytes(phrase_data), time_spoken)
                        phrase_data.clear()
                    phrase_started_at = None
                    last_voice_at = None

                try:
                    source = self.source
                    frame_count = max(1, round(source.SAMPLE_RATE * 0.08))
                    while not stop_event.is_set():
                        if not self.capture_enabled.wait(timeout=0.1):
                            continue
                        with self._stream_lock:
                            if (
                                stop_event.is_set()
                                or not self.capture_enabled.is_set()
                                or not self._stream_open
                            ):
                                continue
                            data = source.stream.read(frame_count)
                            if data and self.capture_enabled.is_set():
                                time_spoken = time.monotonic()
                                if stream_audio:
                                    enqueue_audio(data, time_spoken)
                                else:
                                    for destination_queue in destination_queues[1:]:
                                        enqueue_to_queue(
                                            destination_queue,
                                            data,
                                            time_spoken,
                                            drop_oldest=True,
                                        )
                                    samples = array("h")
                                    samples.frombytes(data[:len(data) - len(data) % 2])
                                    energy = 0.0
                                    if samples:
                                        energy = (
                                            sum(sample * sample for sample in samples) / len(samples)
                                        ) ** 0.5
                                    if energy >= self.recorder.energy_threshold:
                                        if phrase_started_at is None:
                                            phrase_started_at = time_spoken
                                        phrase_data.extend(data)
                                        last_voice_at = time_spoken
                                    elif phrase_started_at is not None:
                                        phrase_data.extend(data)
                                        if (
                                            (last_voice_at is not None and time_spoken - last_voice_at >= 0.9)
                                            or time_spoken - phrase_started_at >= 8.0
                                        ):
                                            flush_phrase(time_spoken)
                except Exception as exc:
                    if not stop_event.is_set():
                        print(f"Audio capture error: {exc}")
                finally:
                    if phrase_data:
                        flush_phrase(time.monotonic())
                    with self._stream_lock:
                        self._close_stream()

            self._stream_thread = threading.Thread(target=record_stream, daemon=True)
            self._stream_thread.start()

            def stop_stream():
                stop_event.set()
                self.capture_enabled.clear()
                with self._stream_lock:
                    self._close_stream()
                if self._stream_thread is not None:
                    self._stream_thread.join(timeout=1.0)

            return stop_stream

        def record_callback(_, audio:sr.AudioData) -> None:
            if not self.capture_enabled.is_set():
                return
            data = audio.get_raw_data()
            time_spoken = time.monotonic()
            enqueue_audio(data, time_spoken)

        self._background_callback = record_callback
        self._phrase_time_limit = RECORD_TIMEOUT
        if self.capture_enabled.is_set():
            self._start_background_listener()
        return lambda: self.set_enabled(False)

class DefaultMicRecorder(BaseRecorder):
    def __init__(self):
        super().__init__(source=sr.Microphone(sample_rate=16000))
        self.adjust_for_noise("Default Mic", "Please make some noise from the Default Mic...")


def _find_chrome_process_ids():
    class ProcessEntry32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(ProcessEntry32W),
    )
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(ProcessEntry32W),
    )
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if snapshot == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())

    chrome_processes = []
    try:
        entry = ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(entry)
        found = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            if entry.szExeFile.lower() == "chrome.exe":
                chrome_processes.append(
                    (int(entry.th32ProcessID), int(entry.th32ParentProcessID))
                )
            found = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)

    chrome_ids = {process_id for process_id, _ in chrome_processes}
    return [
        process_id
        for process_id, parent_id in chrome_processes
        if parent_id not in chrome_ids
    ]


class _ChromeCaptureStream:
    def __init__(self, capture_stream, sample_width, channels):
        self.capture_stream = capture_stream
        self.sample_width = sample_width
        self.channels = channels
        self.pending = bytearray()

    def read(self, frames):
        byte_count = frames * self.sample_width * self.channels
        deadline = time.monotonic() + 0.4
        while len(self.pending) < byte_count and time.monotonic() < deadline:
            missing_frames = max(
                1,
                (byte_count - len(self.pending)) // (self.sample_width * self.channels),
            )
            outcome = self.capture_stream.read(
                frames=missing_frames,
                timeout_ms=100,
            )
            for block in outcome.blocks:
                self.pending.extend(block.to_bytes())
            if not outcome.blocks:
                time.sleep(0.002)

        audio = bytes(self.pending[:byte_count])
        del self.pending[:byte_count]
        if len(audio) < byte_count:
            audio += bytes(byte_count - len(audio))
        return audio


class _ChromeProcessSource(sr.AudioSource):
    """16 kHz mono source isolated to Chrome's process tree on Windows."""

    def __init__(self):
        self.SAMPLE_RATE = 16000
        self.SAMPLE_WIDTH = 2
        self.CHUNK = 1280
        self.channels = 1
        self.audio = None
        self.stream = None
        self.process_ids = []

    def __enter__(self):
        self.process_ids = _find_chrome_process_ids()
        if not self.process_ids:
            raise RuntimeError("Chrome is not running; start Chrome before Lybra.")

        targets = [cspa.process(pid, scope="tree") for pid in self.process_ids]
        converter = cspa.OutputConverter(
            rate=self.SAMPLE_RATE,
            channels=self.channels,
            sample_format=cspa.SampleType.I16,
        )
        capture = cspa.capture(
            targets,
            output_converter=converter,
            silence_on_idle=True,
        )
        try:
            self.audio = capture.__enter__()
        except Exception:
            capture.__exit__(None, None, None)
            raise
        self.stream = _ChromeCaptureStream(
            self.audio,
            sample_width=self.SAMPLE_WIDTH,
            channels=self.channels,
        )
        print(
            "[INFO] Partner audio is isolated to Chrome process tree(s): "
            + ", ".join(str(pid) for pid in self.process_ids)
        )
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        capture = self.audio
        self.audio = None
        self.stream = None
        if capture is not None:
            capture.__exit__(exc_type, exc_value, traceback)


class DefaultSpeakerRecorder(BaseRecorder):
    def __init__(self):
        super().__init__(source=_ChromeProcessSource())
