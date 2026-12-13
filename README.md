
# 🎧 Lybra

Lybra is the rebranded continuation of Ecoute, a live transcription tool that keeps the user's microphone (You) and Chrome audio (Partner) on separate capture streams.

## Sponsored By: Recall.ai - Meeting Transcription API

If you’re working with speech detection or transcription for meetings, consider checking out [Recall.ai](https://www.recall.ai/product/meeting-transcription-api/?utm_source=github&utm_medium=sponsorship&utm_campaign=lybra), an API that works with Zoom, Google Meet, Microsoft Teams, and more. Recall.ai diarizes by pulling the speaker data and separate audio streams from the meeting platforms, which means 100% accurate speaker diarization with actual speaker names and speaker emails.

## 📖 Demo

https://github.com/user-attachments/assets/5616421f-838d-439f-8b15-0df7b8d33459

Lybra is designed to help users in their conversations by providing live transcriptions.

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

### ⚠️ Limitations

While Lybra provides real-time transcription and response suggestions, there are several known limitations to its functionality that you should be aware of:

**Audio sources:** YOU is captured from the Windows default microphone. PARTNER is captured from Chrome's process tree, so other desktop audio is not included. Start Chrome before Lybra. If Chrome audio plays through speakers, use headphones to prevent the microphone from acoustically picking up and duplicating the Partner's voice as YOU.

The Lybra microphone starts off to avoid capturing stray speech. Turn on **Lybra Mic · Space** to capture your speech for transcript display only. For normal conversation, choose the physical microphone (for example, **Microphone Array (Realtek(R) Audio)**) in Google Meet. Lybra does not relay microphone audio to VB-CABLE or play it through speakers; turning this switch off pauses only Lybra's transcript capture. Chrome's Partner capture continues. Space toggles Lybra capture while the app is focused and is left available for typing inside text fields. Auto Suggestion is triggered by Partner transcript updates; YOU transcript updates do not start or restart it. Live chat is ordered oldest to newest, with new entries at the bottom.

**Auto Voice Reply:** Off by default. When enabled, completed PARTNER turns generate a suggestion with the selected provider and `gpt-4o-mini-tts` speaks only the first English reply through the VB-CABLE playback device. The OpenAI key powers GPT-Live and speech output; use the provider-specific key for Claude or NVIDIA suggestions. Choose a built-in OpenAI voice and speaking style in Settings. **Preview voice** and the **▶** button play through Windows speakers; **Send voice** and Auto Voice Reply route only to VB-CABLE. Install VB-CABLE and reboot Windows before enabling voice replies. For Meet, select **CABLE Output (VB-Audio Virtual Cable)** as the microphone, then restore the physical microphone for normal conversation. Lybra never falls back to physical speakers for replies.

OpenAI requires a clear disclosure that generated speech is AI-generated. The preview includes that disclosure, and the generated voice should be described to anyone who hears a reply. OpenAI currently lists `gpt-4o-mini-tts` for shutdown on January 6, 2027; Lybra reads the speech model from `OPENAI_TTS_MODEL`; plan a migration before that shutdown. OpenAI recommends `gpt-realtime-2.1-mini` on the Realtime API, which requires a different synthesis workflow.

**Whisper Model**: If the --api flag is not used, we utilize the 'tiny' version of the Whisper ASR model, due to its low resource consumption and fast response times. However, this model may not be as accurate as the larger models in transcribing certain types of speech, including accents or uncommon words.

**Language**: If you are not using the --api flag the Whisper model used in Lybra is set to English. As a result, it may not accurately transcribe non-English languages or dialects. We are actively working to add multi-language support to future versions of the program.

## 📖 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🤝 Contributing

Contributions are welcome! Feel free to open issues or submit pull requests to improve Lybra.

## Real-time transcription and provider-selectable suggestions

The Suggestion dropdown selects OpenAI GPT-6 Luna, Claude Haiku 5.5, or NVIDIA Nemotron. Save the matching API key in Settings; Claude and Nemotron keys use separate Windows-encrypted storage. GPT-Live 1.1 receives Chrome's process audio over the Live WebSocket connection as mono PCM16 at 24 kHz. It updates PARTNER captions from input transcript deltas; the app groups fragments after a short pause because Live transcript events do not mark completed turns. Audio generated by GPT-Live is not played. If the Live connection fails, the selected local or NVIDIA ASR resumes.

Generate reply and Auto Suggestion send only transcript text to the selected provider. OpenAI uses the Responses API with `gpt-6-luna` and low reasoning effort; Claude uses the Messages API with `claude-haiku-5-5`; NVIDIA uses its OpenAI-compatible Nemotron endpoint. Set `OPENAI_SUGGESTION_MODEL`, `CLAUDE_SUGGESTION_MODEL`, `NEMOTRON_MODEL`, or `NEMOTRON_FALLBACK_MODEL` to change model IDs. The editable system prompt and PARTNER-only rule apply to all providers. GPT-4o mini TTS remains on OpenAI for suggestion playback, manual Send voice, and Auto Voice Reply. Choose a built-in voice and a speaking style in Settings; change the speech model with `OPENAI_TTS_MODEL`.

The OpenAI API key is separate from NVIDIA Whisper credentials; a legacy shared NVIDIA key is never treated as an OpenAI key. Only the selected suggestion provider receives transcript text; GPT-Live audio goes to OpenAI only while GPT-Live is connected. See OpenAI's [GPT-Live guide](https://developers.openai.com/api/docs/guides/live) and [text-to-speech guide](https://developers.openai.com/api/docs/guides/text-to-speech), Anthropic's [model overview](https://platform.claude.com/docs/en/models/overview), and NVIDIA's [Nemotron API reference](https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/apireference) for current API and model details.

## Streaming transcription with Parakeet EOU

Parakeet EOU can stream partial transcripts and signal the end of a partner turn. The Windows app sends 80 ms audio frames to a small local WebSocket bridge; the bridge runs NVIDIA's `nvidia/parakeet_realtime_eou_120m-v1` through NeMo on an NVIDIA GPU in Linux or WSL. Auto Suggestion waits for the model's EOU signal, then sends the completed partner turn to the selected suggestion provider.

The model supports English audio, mono 16 kHz PCM input, and emits text without punctuation or capitalization. NVIDIA reports 160 ms median and 280 ms p90 EOU latency in its evaluation setup; actual latency depends on hardware and audio conditions. See the [model card](https://huggingface.co/nvidia/parakeet_realtime_eou_120m-v1) and [NeMo streaming ASR documentation](https://docs.nvidia.com/nemo/labs-voice-agent/about/core-concepts/speech-pipeline/speech-recognition).

### Start the local bridge

1. In WSL or Linux, check that CUDA is available with `nvidia-smi`.
2. Install [NeMo Labs Voice Agent](https://docs.nvidia.com/nemo/labs-voice-agent/get-started/installation/) in its Linux environment. Its installation provides the `NemoStreamingASRService` used by the bridge.
3. From that environment, run the bridge script in this checkout. For a checkout at `C:\Lybra`, the WSL path is `/mnt/c/Lybra`:

   ```bash
   uv run python /mnt/c/Lybra/parakeet_eou_server.py
   ```

   The first startup downloads the Parakeet model. The bridge listens on `ws://127.0.0.1:8765` by default. Set `PARAKEET_EOU_HOST`, `PARAKEET_EOU_PORT`, or the Windows-side `PARAKEET_EOU_URL` environment variable to change the endpoint.

### Start Lybra with Parakeet

In the Windows Python environment used for Lybra, install the optional client dependencies and start the app with the EOU backend:

```powershell
pip install -r requirements-parakeet-client.txt
python main.py --parakeet-eou
```

Turn on **Auto Suggestion** in the Transcript tab. Partial partner and microphone transcripts update as audio streams; automatic suggestions wait for a completed PARTNER turn. The manual **Generate reply** button remains available while a partner turn is in progress. Do not combine `--parakeet-eou` with `--api`.
