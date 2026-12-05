# SilentSOS

Local webcam monitoring demo that detects a six-second open-palm emergency signal, records the surrounding 30 seconds, and creates a local AI incident report.

## Setup

Ubuntu 24.04, Python 3.12, FFmpeg, a webcam, and an NVIDIA GPU are expected.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
mkdir -p .local
curl -fsSL https://ollama.com/download/ollama-linux-amd64.tar.zst -o /tmp/ollama.tar.zst
tar --use-compress-program=unzstd -xf /tmp/ollama.tar.zst -C .local
OLLAMA_MODELS="$PWD/.ollama/models" .local/bin/ollama pull qwen3-vl:2b-instruct
```

The 2B model is the tested default. The 4B model produced useful reports but exceeded the 45-second demo target on the RTX 4050 laptop GPU.

## Run

```bash
./run.sh
```

Open <http://127.0.0.1:8000> in Chrome. Hold one open palm toward the camera for six seconds. SilentSOS will alert immediately, retain the previous 15 seconds, record another 15 seconds, and analyze five chronological frames locally.

## Pre-demo check

1. Confirm CAMERA and LOCAL AI both show `ONLINE` / `READY`.
2. Stand roughly 1–2 metres from the camera with all five fingers separated.
3. Confirm the progress bar survives tiny tracking flickers but resets when the hand is lowered.
4. Trigger one full incident, play the MP4, and confirm the local report appears within 45 seconds.
5. Refresh the browser and verify the current session history remains.

No footage is uploaded and no real emergency-service call is made. Clips remain in `./incidents/`; incident cards remain limited to the current server session.
