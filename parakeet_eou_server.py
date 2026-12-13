"""Local WebSocket bridge to NVIDIA's streaming Parakeet EOU model.

Run this in the Linux/WSL NeMo Voice Agent environment. The Windows app sends
80 ms, mono, 16 kHz signed 16-bit PCM frames, prefixed by a one-byte stream id.
"""

import asyncio
import json
import os
import re

from nemo_voice_agent.pipecat.services.nemo.streaming_asr import NemoStreamingASRService
from websockets.asyncio.server import serve


MODEL_NAME = "nvidia/parakeet_realtime_eou_120m-v1"
SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280
FRAME_BYTES = FRAME_SAMPLES * 2
STREAM_IDS = {0: "You", 1: "Speaker"}
END_TOKEN = re.compile(r"\s*<(?:EOU|EOB)>\s*$", re.IGNORECASE)


def create_asr_service():
    print(f"[INFO] Loading {MODEL_NAME} on CUDA...")
    return NemoStreamingASRService(
        model=MODEL_NAME,
        device="cuda",
        sample_rate=SAMPLE_RATE,
        att_context_size=[70, 1],
        frame_len_in_secs=0.08,
        chunk_size_in_secs=0.08,
        ignore_eou_eob=False,
    )


def result_to_payload(result):
    text = (result.text or "").strip()
    has_eou_token = bool(re.search(r"<EOU>\s*$", text, re.IGNORECASE))
    has_eob_token = bool(re.search(r"<EOB>\s*$", text, re.IGNORECASE))
    text = END_TOKEN.sub("", text).strip()

    is_eou = bool(result.is_final and has_eou_token)
    is_eob = bool(result.is_final and has_eob_token)
    if result.is_final and not is_eou and not is_eob:
        eou_prob = getattr(result, "eou_prob", None)
        eob_prob = getattr(result, "eob_prob", None)
        if eou_prob is not None and eob_prob is not None:
            is_eou = eou_prob >= eob_prob
            is_eob = not is_eou
        else:
            # A final result without token text is treated as EOU by the
            # streaming service; EOB results include their EOB suffix.
            is_eou = True

    return {
        "type": "transcript",
        "text": text,
        "is_final": bool(result.is_final),
        "is_eou": is_eou,
        "eou_latency": getattr(result, "eou_latency", None),
        "processing_time": getattr(result, "processing_time", None),
    }


async def handle_connection(websocket, asr_service):
    try:
        hello = json.loads(await websocket.recv())
    except (json.JSONDecodeError, TypeError):
        await websocket.send(json.dumps({"type": "error", "error": "Send a JSON hello first."}))
        return

    if hello.get("type") != "hello" or hello.get("sample_rate") != SAMPLE_RATE:
        await websocket.send(
            json.dumps(
                {
                    "type": "error",
                    "error": "Expected hello with sample_rate=16000 and mono s16le audio.",
                }
            )
        )
        return

    for stream_id in STREAM_IDS.values():
        await asyncio.to_thread(asr_service.reset_state, stream_id)

    await websocket.send(
        json.dumps(
            {
                "type": "ready",
                "model": MODEL_NAME,
                "sample_rate": SAMPLE_RATE,
                "frame_samples": FRAME_SAMPLES,
            }
        )
    )
    print("[INFO] Lybra client connected.")

    try:
        async for message in websocket:
            if isinstance(message, str):
                try:
                    control = json.loads(message)
                except json.JSONDecodeError:
                    continue
                if control.get("type") == "reset":
                    stream_id = control.get("stream_id")
                    if stream_id in ("You", "Speaker"):
                        await asyncio.to_thread(asr_service.reset_state, stream_id)
                continue

            if len(message) != FRAME_BYTES + 1:
                await websocket.send(
                    json.dumps(
                        {
                            "type": "error",
                            "error": f"Expected one 80 ms PCM frame ({FRAME_BYTES} bytes) plus stream id.",
                        }
                    )
                )
                continue

            stream_id = STREAM_IDS.get(message[0])
            if stream_id is None:
                await websocket.send(
                    json.dumps({"type": "error", "error": "Unknown audio stream id."})
                )
                continue

            try:
                result = await asyncio.to_thread(
                    asr_service.transcribe,
                    message[1:],
                    stream_id=stream_id,
                )
                payload = result_to_payload(result)
                payload["stream_id"] = stream_id
                await websocket.send(json.dumps(payload))

                if payload["is_final"]:
                    await asyncio.to_thread(asr_service.reset_state, stream_id)
            except Exception as exc:
                await websocket.send(json.dumps({"type": "error", "error": str(exc)}))
    except Exception as exc:
            print(f"[INFO] Lybra client disconnected: {exc}")


async def main():
    host = os.environ.get("PARAKEET_EOU_HOST", "127.0.0.1")
    port = int(os.environ.get("PARAKEET_EOU_PORT", "8765"))
    asr_service = create_asr_service()
    print(f"[INFO] Parakeet EOU streaming service ready at ws://{host}:{port}")
    async with serve(lambda websocket: handle_connection(websocket, asr_service), host, port):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
