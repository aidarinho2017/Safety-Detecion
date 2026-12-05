# SilentSOS

Local webcam monitoring demo that detects either a six-second open-palm emergency signal or the three-stage Signal for Help, records the surrounding 30 seconds, and creates a local AI incident report.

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

Open <http://127.0.0.1:8000> in Chrome. Hold one open palm toward the camera for six seconds, or use Signal for Help (open palm, tuck the thumb across the palm, then close four fingers over it). SilentSOS will alert immediately, retain the previous 15 seconds, record another 15 seconds, and analyze five chronological frames locally. The dynamic gesture uses the same pipeline and is labeled separately in the dashboard. Its alert is visual only, without the dashboard siren.

## Pre-demo check

1. Confirm CAMERA and LOCAL AI both show `ONLINE` / `READY`.
2. Stand roughly 1–2 metres from the camera with all five fingers separated.
3. Confirm the progress bar survives tiny tracking flickers but resets when the hand is lowered.
4. Trigger one full incident, play the MP4, and confirm the local report appears within 45 seconds.
5. Refresh the browser and verify the current session history remains.

No footage is uploaded and no real emergency-service call is made. Clips remain in `./incidents/`; incident cards remain limited to the current server session.

## Signal for Help: pre-demo test

With the original dependencies installed, run `python -m unittest discover -s tests -v` using the project's virtual environment. No extra model or package is needed.

1. Show an open palm to the camera. Briefly hold each position (roughly 0.3–0.5 seconds): palm open, thumb tucked across the palm, four fingers closed over the thumb. Keep the same hand visible and complete the sequence within four seconds.
2. Confirm the card says `SIGNAL FOR HELP CONFIRMED` immediately, before the video and AI report are ready. This alert should not play the dashboard siren.
3. Try a fist without the preceding thumb tuck, an interrupted sequence, and the same motion with the other hand. Check that they do not activate the dynamic detector. The existing six-second open-palm trigger remains independently available.
4. Allow the existing 15-second post-alert recording to finish and release the gesture for at least two seconds before testing another incident. Verify the unchanged video playback and local Qwen3-VL report.

The new sequence is a heuristic proof of concept, not a validated safety system. The thresholds in `signal_for_help.py` need live camera calibration. The visual alert is intended for an operator-only screen, not a display visible to someone requesting help. The gesture requests a confidential human check; it does not establish abuse, diagnose an emergency, or call emergency services. See `GESTURE_UPDATE.md` for the change list and test limitations.
