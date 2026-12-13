
# 🎧 Lybra

![Lybra Meet AI](assets/lybra-cover.png)

Lybra is a live transcription tool that keeps the user's microphone (You) and Chrome audio (Partner) on separate capture streams.

## 📖 Demo

[Watch the Lybra demo on YouTube](https://youtu.be/gsEoCByOhdc)

## Features

Lybra keeps your microphone (**YOU**) and Chrome meeting audio (**PARTNER**) on separate capture streams. Read both transcripts live, then generate a reply from the selected suggestion provider.

### Opacity Glass

Adjust **Window opacity** in Settings to see the meeting behind Lybra while keeping transcripts and suggestions in view. The slider ranges from 35% to 100%.

![Lybra Opacity Glass over a meeting](assets/opacity-glass.png)

### Language learning with System Prompt

Use the editable **System Prompt** to set a learner level and ask for concise vocabulary or grammar notes, corrections, and practice examples. Suggestions use the built-in Vietnamese translation and English reply format. Speech recognition language support depends on the selected model: local `tiny.en` and Parakeet EOU are English-only, while [NVIDIA Whisper Large v3](https://docs.nvidia.com/nim/speech/latest/asr/deploy-asr-models/whisper.html) supports multilingual transcription. A custom prompt guides suggestions; it does not change which languages the transcription model recognizes.

### Settings

Settings brings API-key controls, voice options, window opacity, and the editable System Prompt together. The screenshot shows a profile prompt example; saved API keys appear masked in the app.

![Lybra Settings](assets/settings.png)

## 🚀 Getting Started

Follow these steps to set up and run Lybra on your local machine.

### 📋 Prerequisites

- Python >=3.10
- (Optional) An OpenAI API key for GPT-Live and speech output; OpenAI, Anthropic Claude, or NVIDIA API keys for reply suggestions; an NVIDIA API key for Whisper Large v3 transcription
- Windows OS (Not tested on others)
- FFmpeg 

If FFmpeg is not installed in your system, you can follow the steps below to install it.

First, you need to install Chocolatey, a package manager for Windows. Open your PowerShell as Administrator and run the following command:
```
Set-ExecutionPolicy Bypass -Scope Process -Force; [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.ServicePointManager]::SecurityProtocol -bor 3072; iex ((New-Object System.Net.WebClient).DownloadString('https://community.chocolatey.org/install.ps1'))
```
Once Chocolatey is installed, you can install FFmpeg by running the following command in your PowerShell:
```
choco install ffmpeg
```
Please ensure that you run these commands in a PowerShell window with administrator privileges. If you face any issues during the installation, you can visit the official Chocolatey and FFmpeg websites for troubleshooting.

### 🔧 Installation

1. Clone the repository:

   ```
   git clone https://github.com/Archiver-KA/Lybra
   ```

2. Navigate to the `Lybra` folder:

   ```
   cd Lybra
   ```

3. Install the required packages:

   ```
   pip install -r requirements.txt
   ```
   
### 🎬 Running Lybra

Run the main script:

```
python main.py
```

For NVIDIA Whisper Large v3 cloud transcription, use:

```
python main.py --whisper-large-v3
```

`python main.py --api` remains an alias. Settings stores NVIDIA Whisper, OpenAI, Claude, and Nemotron keys separately with Windows account encryption. An older shared NVIDIA key migrates only to Whisper; add an OpenAI key separately or set `OPENAI_API_KEY`. GPT-Live 1.1 receives Chrome audio and produces PARTNER transcript deltas.

On first launch, Lybra carries saved settings and encrypted keys from `%APPDATA%\Ecoute` into `%APPDATA%\Lybra`.
The Settings tab loads the generic candidate template from `Profile.sample.txt`; replace its placeholders with your own profile and save it locally.

Choose **OpenAI**, **Claude**, or **NVIDIA** from the provider dropdown in the Suggestion panel. The selected provider receives only transcript text for reply suggestions. Claude defaults to Claude Haiku 5.5; NVIDIA uses Nemotron and retries the configured fallback model when NVIDIA reports a degraded function. OpenAI GPT-6 Luna remains the default provider. OpenAI keys still power GPT-Live and speech output regardless of the selected suggestion provider.

For NVIDIA Whisper Large v3 mode, Lybra buffers 16 kHz audio and uses local WebRTC VAD to submit an utterance after 1.2 seconds of silence. GPT-Live 1.1 is an optional live audio path when an OpenAI key is configured; it streams Chrome audio at 24 kHz and updates the PARTNER transcript. If the Live connection fails or is unavailable, Lybra resumes the selected local or NVIDIA transcription model. Set `WHISPER_EOU_SILENCE_MS` or `WHISPER_SUGGESTION_SETTLE_MS` to tune NVIDIA Whisper's endpoint windows. Audio is uploaded to the selected transcription provider.

## Transcription and reply suggestions

GPT-Live 1.1 receives Chrome process audio over a Live WebSocket connection as mono PCM16 at 24 kHz. It updates PARTNER captions from input transcript deltas; Lybra groups fragments after a short pause because Live transcript events do not mark completed turns. Audio generated by GPT-Live is not played. If the Live connection fails, the selected local or NVIDIA ASR resumes.

The Suggestion dropdown selects OpenAI GPT-6 Luna, Claude Haiku 5.5, or NVIDIA Nemotron. Generate reply and Auto Suggestion send transcript text to the selected provider. OpenAI uses the Responses API with `gpt-6-luna`; Claude uses the Messages API with `claude-haiku-5-5`; NVIDIA uses its OpenAI-compatible Nemotron endpoint and can retry a configured fallback model. Set `OPENAI_SUGGESTION_MODEL`, `CLAUDE_SUGGESTION_MODEL`, `NEMOTRON_MODEL`, or `NEMOTRON_FALLBACK_MODEL` to change model IDs.

The editable System Prompt and PARTNER-only rule apply to all suggestion providers. OpenAI gpt-4o-mini-tts handles suggestion playback, manual **Send voice**, and Auto Voice Reply. Choose a built-in voice and speaking style in Settings; set `OPENAI_TTS_MODEL` to change the speech model.

GPT-Live audio is sent to OpenAI only while GPT-Live is connected. Otherwise, only the selected transcription backend receives audio, and only the selected suggestion provider receives transcript text. The OpenAI key is separate from NVIDIA Whisper credentials; a legacy shared NVIDIA key is never treated as an OpenAI key. See OpenAI's [GPT-Live guide](https://developers.openai.com/api/docs/guides/live) and [text-to-speech guide](https://developers.openai.com/api/docs/guides/text-to-speech), Anthropic's [model overview](https://platform.claude.com/docs/en/models/overview), and NVIDIA's [Nemotron API reference](https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/apireference) for provider details.

## Optional Parakeet EOU streaming backend

Parakeet EOU streams partial transcripts and signals the end of a PARTNER turn. The Windows app sends 80 ms audio frames to a local WebSocket bridge; the bridge runs NVIDIA's `nvidia/parakeet_realtime_eou_120m-v1` through NeMo on an NVIDIA GPU in Linux or WSL. Auto Suggestion waits for the model's end-of-utterance signal before sending the completed PARTNER turn to the selected suggestion provider.

The model supports English audio, mono 16 kHz PCM input, and emits text without punctuation or capitalization. NVIDIA reports 160 ms median and 280 ms p90 end-of-utterance latency in its evaluation setup; actual latency depends on hardware and audio conditions. See NVIDIA's [model card](https://huggingface.co/nvidia/parakeet_realtime_eou_120m-v1) and [NeMo streaming ASR documentation](https://docs.nvidia.com/nemo/labs-voice-agent/about/core-concepts/speech-pipeline/speech-recognition) for setup and model details.

### Start the local bridge

1. In WSL or Linux, check that CUDA is available with `nvidia-smi`.
2. Install [NeMo Labs Voice Agent](https://docs.nvidia.com/nemo/labs-voice-agent/get-started/installation/) in that environment; this provides the `NemoStreamingASRService` used by the bridge.
3. From the Linux environment, run the bridge. For a Windows checkout at `C:\Lybra`, the WSL path is `/mnt/c/Lybra`:

   ```bash
   uv run python /mnt/c/Lybra/parakeet_eou_server.py
   ```

The first bridge startup downloads the Parakeet model. It listens on `ws://127.0.0.1:8765` by default. Set `PARAKEET_EOU_HOST`, `PARAKEET_EOU_PORT`, or the Windows-side `PARAKEET_EOU_URL` to change the endpoint. In the Windows environment, install the optional client and start Lybra with:

```powershell
pip install -r requirements-parakeet-client.txt
python main.py --parakeet-eou
```

Partial YOU and PARTNER transcripts update as audio streams; Auto Suggestion waits for completed PARTNER turns. The manual **Generate reply** button remains available during a turn. Do not combine `--parakeet-eou` with `--api`.

### ⚠️ Limitations

While Lybra provides real-time transcription and response suggestions, there are several known limitations to its functionality that you should be aware of:

**Audio sources:** YOU is captured from the Windows default microphone. PARTNER is captured from Chrome's process tree, so other desktop audio is not included. Start Chrome before Lybra. If Chrome audio plays through speakers, use headphones to prevent the microphone from acoustically picking up and duplicating the Partner's voice as YOU.

The Lybra microphone starts off to avoid capturing stray speech. Turn on **Lybra Mic · Space** to capture your speech for transcript display only. For normal conversation, choose the physical microphone (for example, **Microphone Array (Realtek(R) Audio)**) in Google Meet. Lybra does not relay microphone audio to VB-CABLE or play it through speakers; turning this switch off pauses only Lybra's transcript capture. Chrome's Partner capture continues. Space toggles Lybra capture while the app is focused and is left available for typing inside text fields. Auto Suggestion is triggered by Partner transcript updates; YOU transcript updates do not start or restart it. Live chat is ordered oldest to newest, with new entries at the bottom.

**Auto Voice Reply:** Off by default. When enabled, completed PARTNER turns generate a suggestion with the selected provider and `gpt-4o-mini-tts` speaks only the first English reply through the VB-CABLE playback device. The OpenAI key powers GPT-Live and speech output; use the provider-specific key for Claude or NVIDIA suggestions. Choose a built-in OpenAI voice and speaking style in Settings. **Preview voice** and the **▶** button play through Windows speakers; **Send voice** and Auto Voice Reply route only to VB-CABLE. Install VB-CABLE and reboot Windows before enabling voice replies. For Meet, select **CABLE Output (VB-Audio Virtual Cable)** as the microphone, then restore the physical microphone for normal conversation. Lybra never falls back to physical speakers for replies.

OpenAI requires a clear disclosure that generated speech is AI-generated. The preview includes that disclosure, and the generated voice should be described to anyone who hears a reply. OpenAI currently lists `gpt-4o-mini-tts` for shutdown on January 6, 2027; Lybra reads the speech model from `OPENAI_TTS_MODEL`; plan a migration before that shutdown. OpenAI recommends `gpt-realtime-2.1-mini` on the Realtime API, which requires a different synthesis workflow.

**Whisper Model**: If the --api flag is not used, we utilize the 'tiny' version of the Whisper ASR model, due to its low resource consumption and fast response times. However, this model may not be as accurate as the larger models in transcribing certain types of speech, including accents or uncommon words.

**Language coverage:** The local `tiny.en` model and Parakeet EOU bridge process English audio. For other languages, select a backend that supports them, such as NVIDIA Whisper Large v3. System Prompt instructions can guide translations and language-practice suggestions, but do not change speech-recognition coverage.

## 📖 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🤝 Contributing

Contributions are welcome! Feel free to open issues or submit pull requests to improve Lybra.
