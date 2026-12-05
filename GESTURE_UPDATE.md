# Signal for Help — minimal extension

## Scope
This update is based on the uploaded Safety-Detecion repository, not the other SilentSOS v2 codebase. Existing Ubuntu setup, Qwen3-VL 2B model, Ollama integration, FastAPI routes, 15-second pre/post-confirmation video window, five-frame analysis and simulated dispatch remain unchanged.

## Implementation
- `signal_for_help.py`: three-state geometric classifier and finite-state machine using the same 21 MediaPipe hand landmarks. The hand association uses wrist proximity, palm size and reliable handedness labels; this is a heuristic, not identity tracking.
- `app.py`: calls both detectors on fresh MediaPipe results. Both share the original incident creation, recording queue and cooldown. Adds `signal_stage`, `recording_trigger` and incident `trigger_type` to the state response. The dynamic gesture triggers automatically without waiting for local VLM or operator review. Original static gesture remains six seconds.
- `core.py`: prevents the original timer from confirming on a missing-palm sample during its permitted tracking gap.
- `static/app.js`, `static/index.html`: show the sequence stage and distinguish Signal for Help incidents; suppress the dashboard siren only for the dynamic gesture. The dashboard should be visible only to the operator in real use.
- `tests/test_signal_for_help.py`: synthetic-landmark, sequence and integration tests.

## Initial detector settings
Maximum sequence window: 4 seconds. Maximum tracking gap: 0.45 seconds. Each state needs at least two fresh observations spanning at least 0.07 seconds. Palm orientation/shape is checked geometrically; overly small or degenerate landmark projections are rejected. These parameters are initial engineering choices, not validated user-study results. A normal open palm held six seconds may still independently trigger the original SOS; the new FSM specifically rejects a fist without an observed thumb tuck.

## Verification
30 Python unittest cases passed (12 original + 18 new). The test environment had Python 3.13 but lacked MediaPipe; a temporary import stub was supplied only during the test run. Tests did not execute a MediaPipe camera or VLM inference. All new pose tests use synthetic landmarks. Python compilation and `node --check static/app.js` passed. Full browser/camera/Ollama/FFmpeg end-to-end testing and recognition accuracy on actual hands remain unverified. No measured inference or energy savings are claimed.

## Run on the original laptop
Keep the original `.venv`, `.local`, `.ollama`, and `incidents` directories. Apply the provided patch from the original repository root or replace the changed files with the matching files from the updated archive. Then run:

```bash
.venv/bin/python -m unittest discover -s tests -v
bash run.sh
```

Open http://127.0.0.1:8000. Show the open palm briefly, tuck the thumb across the palm, then close the remaining fingers over it. Keep each position briefly and the hand in view. The new card should appear before the model response. Wait until recording finishes and the release condition is satisfied before trying again. Test incorrect sequences and both left and right hands before the live demo.

The system still accepts only one active recording at a time; this preserves the original implementation. The previous 15 seconds are measured from alert confirmation (not from gesture onset). No real calls are placed. A signal for help indicates a request for support, not evidence that a specific crime, injury or medical condition has occurred.
