from __future__ import annotations

import base64
import json
import queue
import re
import subprocess
import threading
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

import cv2
import mediapipe as mp
import numpy as np
import requests
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from core import GestureTimer, is_open_palm
from signal_for_help import HandObservation, SignalForHelpDetector


ROOT = Path(__file__).parent
MODEL_NAME = "qwen3-vl:2b-instruct"
OLLAMA_URL = "http://127.0.0.1:11434"
FPS = 15
ACTIONS = {
    "threat": "Dispatch police",
    "medical": "Dispatch ambulance",
    "fall": "Dispatch ambulance",
    "fire": "Dispatch fire service",
    "none_visible": "Review footage",
    "unclear": "Review footage",
}
REPORT_TYPES = set(ACTIONS)
REPORT_CONFIDENCE = {"low", "medium", "high"}
DISPATCH_CHOICES = {"police", "medical", "fire", "other", "ignore"}


def validate_report(report: dict) -> dict:
    required = {"what_happened", "type", "confidence"}
    if not isinstance(report, dict) or not required.issubset(report):
        raise RuntimeError("The local model returned an incomplete report")
    if not isinstance(report["type"], str) or report["type"] not in REPORT_TYPES:
        raise RuntimeError("The local model returned an invalid incident type")
    if not isinstance(report["confidence"], str) or report["confidence"] not in REPORT_CONFIDENCE or not isinstance(report["what_happened"], str):
        raise RuntimeError("The local model returned an invalid report")
    sentence = re.split(r"(?<=[.!?])\s+", report["what_happened"].strip(), maxsplit=1)[0]
    report["what_happened"] = " ".join(sentence.split()[:30]).rstrip(",;:")
    if report["what_happened"] and report["what_happened"][-1] not in ".!?":
        report["what_happened"] += "."
    report["action"] = ACTIONS[report["type"]]
    return report


def parse_model_report(content: str) -> dict:
    try:
        return validate_report(json.loads(content))
    except json.JSONDecodeError as error:
        partial = re.search(r'"what_happened"\s*:\s*"([^"]+)', content)
        if not partial:
            raise RuntimeError("The local model returned an unreadable report") from error
        return validate_report({
            "what_happened": partial.group(1),
            "type": "unclear",
            "confidence": "low",
        })


def _parse_range(value: str, size: int) -> tuple[int, int]:
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value)
    if not match or not any(match.groups()):
        raise ValueError("Invalid byte range")
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    else:
        length = int(last)
        if length <= 0:
            raise ValueError("Invalid byte range")
        start, end = max(0, size - length), size - 1
    if start >= size or start > end:
        raise ValueError("Invalid byte range")
    return start, end


class SilentSOS:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.warming = threading.Event()
        self.warming.set()
        self.timer = GestureTimer()
        self.signal_detector = SignalForHelpDetector()
        self.signal_stage = "waiting"
        self.frames: deque[tuple[float, bytes]] = deque()
        self.latest_frame: bytes | None = None
        self.camera_status = "STARTING"
        self.model_status = "CHECKING"
        self.gesture_progress = 0.0
        self.active: dict | None = None
        self.incidents: list[dict] = []
        self.encode_jobs: queue.Queue[tuple[str, list[tuple[float, bytes]], int] | None] = queue.Queue()
        self.analysis_jobs: queue.Queue[tuple[str, list[tuple[float, bytes]], int] | None] = queue.Queue()
        self.incidents_dir = ROOT / "incidents"
        self.incidents_dir.mkdir(exist_ok=True)
        self.capture_thread = threading.Thread(target=self._capture_loop, daemon=True)
        self.encode_thread = threading.Thread(target=self._encode_worker, daemon=True)
        self.analysis_thread = threading.Thread(target=self._analysis_worker, daemon=True)
        self.model_thread = threading.Thread(target=self._model_loop, daemon=True)
        self.warm_thread = threading.Thread(target=self._warm_model, daemon=True)
        self.needs_release = False
        self.release_started: float | None = None

    def start(self) -> None:
        self.capture_thread.start()
        self.encode_thread.start()
        self.analysis_thread.start()
        self.warm_thread.start()
        self.model_thread.start()

    def close(self) -> None:
        self.stop.set()
        self.encode_jobs.put(None)
        self.analysis_jobs.put(None)
        self.capture_thread.join(timeout=3)
        self.encode_thread.join(timeout=3)
        self.analysis_thread.join(timeout=3)

    def _warm_model(self) -> None:
        self.model_status = "LOADING MODEL"
        try:
            requests.post(
                f"{OLLAMA_URL}/api/generate",
                json={"model": MODEL_NAME, "prompt": "", "keep_alive": "30m"},
                timeout=120,
            )
        except requests.RequestException:
            pass
        self.model_status = "READY"
        self.warming.clear()

    def _model_loop(self) -> None:
        while not self.stop.is_set():
            self._check_model()
            self.stop.wait(10)

    def _check_model(self) -> None:
        try:
            response = requests.get(f"{OLLAMA_URL}/api/tags", timeout=2)
            response.raise_for_status()
            names = {model["name"] for model in response.json().get("models", [])}
            status = "READY" if MODEL_NAME in names else "MODEL NOT INSTALLED"
        except requests.RequestException:
            status = "OLLAMA OFFLINE"
        if not self.warming.is_set():
            self.model_status = status

    def _open_camera(self):
        capture = cv2.VideoCapture(0, cv2.CAP_V4L2)
        capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        capture.set(cv2.CAP_PROP_FPS, FPS)
        return capture

    def _capture_loop(self) -> None:
        hands = mp.solutions.hands.Hands(
            static_image_mode=False,
            max_num_hands=2,
            min_detection_confidence=0.65,
            min_tracking_confidence=0.6,
        )
        capture = None
        last_detection = 0.0
        open_palm = False
        detected_hands = []

        while not self.stop.is_set():
            if capture is None or not capture.isOpened():
                capture = self._open_camera()
                if not capture.isOpened():
                    with self.lock:
                        self.camera_status = "OFFLINE"
                        self.timer.reset()
                        self.signal_detector.reset()
                        self.signal_stage = "waiting"
                        self.gesture_progress = 0.0
                    capture.release()
                    time.sleep(2)
                    continue
                with self.lock:
                    self.camera_status = "ONLINE"

            ok, frame = capture.read()
            now = time.monotonic()
            if not ok:
                capture.release()
                capture = None
                self._camera_interrupted()
                detected_hands = []
                open_palm = False
                last_detection = 0.0
                continue

            encoded_ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
            if not encoded_ok:
                continue
            jpeg = encoded.tobytes()

            fresh_detection = now - last_detection >= 0.1
            observations = []
            if fresh_detection:
                small = cv2.resize(frame, (640, 360))
                result = hands.process(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
                detected_hands = result.multi_hand_landmarks or []
                open_palm = any(is_open_palm(hand.landmark) for hand in detected_hands)
                handedness = result.multi_handedness or []
                for index, hand in enumerate(detected_hands):
                    label = None
                    if index < len(handedness) and handedness[index].classification:
                        best = handedness[index].classification[0]
                        if best.score >= 0.8:
                            label = best.label
                    observations.append(HandObservation(hand.landmark, label))
                last_detection = now

            display_frame = frame.copy()
            for hand in detected_hands:
                mp.solutions.drawing_utils.draw_landmarks(
                    display_frame, hand, mp.solutions.hands.HAND_CONNECTIONS
                )
            display_ok, display_encoded = cv2.imencode(
                ".jpg", display_frame, [cv2.IMWRITE_JPEG_QUALITY, 82]
            )

            with self.lock:
                if display_ok:
                    self.latest_frame = display_encoded.tobytes()
                self.frames.append((now, jpeg))
                while self.frames and now - self.frames[0][0] > 15:
                    self.frames.popleft()

                if fresh_detection:
                    self._process_gestures(open_palm, observations, now)

                if self.active is not None and now > self.active["triggered_mono"]:
                    self.active["frames"].append((now, jpeg))
                    if now >= self.active["post_until"]:
                        self._finish_active()

        if capture is not None:
            capture.release()
        hands.close()

    def _process_gestures(self, open_palm: bool, observations: list[HandObservation], now: float) -> None:
        """Run both detectors on fresh observations; share one alert pipeline."""
        self._update_release(open_palm, now)
        if self.active is not None or self.needs_release:
            self.gesture_progress = 0.0
            self.signal_stage = "waiting"
            return
        self.signal_stage, dynamic_trigger = self.signal_detector.update(observations, now)
        self.gesture_progress, static_trigger = self.timer.update(open_palm, now)
        if dynamic_trigger:
            self._begin_incident(now, "signal_for_help")
        elif static_trigger:
            self._begin_incident(now, "open_palm")

    def _update_release(self, open_palm: bool, now: float) -> None:
        if not self.needs_release:
            return
        if open_palm:
            self.release_started = None
        elif self.release_started is None:
            self.release_started = now
        elif now - self.release_started >= 2:
            self.needs_release = False
            self.release_started = None
            self.timer.reset()
            self.signal_detector.reset()
            self.signal_stage = "waiting"

    def _begin_incident(self, now: float, trigger_type: str = "open_palm") -> None:
        incident_id = uuid.uuid4().hex[:10]
        incident = {
            "id": incident_id,
            "trigger_type": trigger_type,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "status": "RECORDING",
            "report": None,
            "dispatched_at": None,
            "dispatch_choice": None,
            "clip_path": None,
            "incomplete": False,
            "error": None,
        }
        self.incidents.insert(0, incident)
        self.active = {
            "id": incident_id,
            "trigger_type": trigger_type,
            "triggered_mono": now,
            "post_until": now + 15,
            "frames": list(self.frames),
            "trigger_idx": len(self.frames) - 1,
        }
        self.needs_release = True
        self.release_started = None
        self.timer.reset()
        self.signal_detector.reset()
        self.signal_stage = "waiting"
        self.gesture_progress = 0.0

    def _finish_active(self) -> None:
        if self.active is None:
            return
        incident_id = self.active["id"]
        frames = self.active["frames"]
        trigger_idx = self.active["trigger_idx"]
        incident = self._incident(incident_id)
        incident["status"] = "ENCODING"
        self.active = None
        self.encode_jobs.put((incident_id, frames, trigger_idx))

    def _camera_interrupted(self) -> None:
        with self.lock:
            self.camera_status = "OFFLINE"
            self.latest_frame = None
            self.timer.reset()
            self.signal_detector.reset()
            self.signal_stage = "waiting"
            self.gesture_progress = 0.0
            if self.active is not None:
                self._incident(self.active["id"])["incomplete"] = True
                self._finish_active()

    def _encode_worker(self) -> None:
        while not self.stop.is_set():
            job = self.encode_jobs.get()
            if job is None:
                return
            incident_id, frames, trigger_idx = job
            try:
                path = self.incidents_dir / f"{incident_id}.mp4"
                self._encode_clip(frames, path)
                with self.lock:
                    incident = self._incident(incident_id)
                    incident["clip_path"] = str(path)
                    incident["status"] = "ANALYZING"
                self.analysis_jobs.put((incident_id, frames, trigger_idx))
            except Exception as exc:
                with self.lock:
                    incident = self._incident(incident_id)
                    incident["status"] = "REVIEW REQUIRED"
                    incident["error"] = str(exc)

    def _analysis_worker(self) -> None:
        while not self.stop.is_set():
            job = self.analysis_jobs.get()
            if job is None:
                return
            incident_id, frames, trigger_idx = job
            try:
                report = self._analyze(frames, trigger_idx)
                with self.lock:
                    incident = self._incident(incident_id)
                    incident["report"] = report
                    incident["status"] = "READY"
            except Exception as exc:
                with self.lock:
                    incident = self._incident(incident_id)
                    incident["status"] = "REVIEW REQUIRED"
                    incident["error"] = str(exc)

    def _encode_clip(self, frames: list[tuple[float, bytes]], path: Path) -> None:
        if len(frames) < 2:
            raise RuntimeError("At least two footage frames are required to encode a clip")
        duration = frames[-1][0] - frames[0][0]
        if duration <= 0:
            raise RuntimeError("Footage frame timestamps must increase")
        fps = min(30, max(5, (len(frames) - 1) / duration))
        command = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "image2pipe", "-vcodec", "mjpeg", "-framerate", f"{fps:.2f}", "-i", "pipe:0",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path),
        ]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        _, error = process.communicate(b"".join(jpeg for _, jpeg in frames))
        if process.returncode:
            raise RuntimeError(f"Video encoding failed: {error.decode().strip()}")

    def _analyze(self, frames: list[tuple[float, bytes]], trigger_idx: int) -> dict:
        if not 0 <= trigger_idx < len(frames):
            raise RuntimeError("Alert frame is missing from the footage")
        t0 = frames[trigger_idx][0]
        picked = [min(frames, key=lambda frame: abs(frame[0] - (t0 + offset))) for offset in (-14, -9, 0, 8, 14)]
        images = []
        for _, jpeg in picked:
            image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise RuntimeError("A footage frame could not be decoded")
            image = cv2.resize(image, (640, 360))
            ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if not ok:
                raise RuntimeError("A footage frame could not be prepared for analysis")
            images.append(base64.b64encode(encoded.tobytes()).decode())
        schema = {
            "type": "object",
            "properties": {
                "what_happened": {"type": "string"},
                "type": {"type": "string", "enum": ["threat", "medical", "fall", "fire", "none_visible", "unclear"]},
                "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            },
            "required": ["what_happened", "type", "confidence"],
        }
        prompt = """Five frames from a security camera, in time order: 14s before, 9s before, the moment of alert, 8s after, 14s after.
Frame 3 contains a known silent help signal. Do not mention or describe the signal, the raised hand, or the open palm.

Write ONE plain sentence, max 30 words, describing the visible situation around the person and what may have caused them to ask for help. Look at the early frames first.
Then pick the type: threat, medical, fall, fire, none_visible, unclear.
If no cause is visible, say that no emergency is visible and choose unclear. Never guess.
Style example: "A man stands over a seated woman and blocks the doorway.""" 
        response = requests.post(
            f"{OLLAMA_URL}/api/chat",
            json={
                "model": MODEL_NAME,
                "messages": [{"role": "user", "content": prompt, "images": images}],
                "format": schema,
                "stream": False,
                "keep_alive": "30m",
                "options": {"temperature": 0.1, "num_ctx": 8192, "num_predict": 120},
            },
            timeout=60,
        )
        if not response.ok:
            raise RuntimeError(f"Local AI failed ({response.status_code}): {response.text[:300]}")
        content = response.json()["message"]["content"]
        return parse_model_report(content)

    def _incident(self, incident_id: str) -> dict:
        for incident in self.incidents:
            if incident["id"] == incident_id:
                return incident
        raise KeyError(incident_id)

    def state(self) -> dict:
        with self.lock:
            return {
                "camera_status": self.camera_status,
                "model_status": self.model_status,
                "gesture_progress": round(self.gesture_progress, 3),
                "signal_stage": self.signal_stage,
                "recording": self.active is not None,
                "recording_trigger": self.active["trigger_type"] if self.active else None,
                "incidents": [
                    {
                        key: incident[key]
                        for key in ("id", "created_at", "status", "report", "dispatched_at", "dispatch_choice", "incomplete", "error")
                    } | {"clip_ready": incident["clip_path"] is not None,
                         "trigger_type": incident.get("trigger_type", "open_palm")}
                    for incident in self.incidents
                ],
            }

    def frame_stream(self):
        last_frame = None
        while not self.stop.is_set():
            with self.lock:
                frame = self.latest_frame
            if frame is not None and frame is not last_frame:
                last_frame = frame
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
            time.sleep(1 / FPS)

    def dispatch(self, incident_id: str, choice: str) -> dict:
        if choice not in DISPATCH_CHOICES:
            raise HTTPException(422, "Invalid response choice")
        with self.lock:
            try:
                incident = self._incident(incident_id)
            except KeyError as exc:
                raise HTTPException(404, "Incident not found") from exc
            incident["dispatched_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            incident["dispatch_choice"] = choice
            return {
                "id": incident_id,
                "dispatched_at": incident["dispatched_at"],
                "dispatch_choice": incident["dispatch_choice"],
            }

    def debug_trigger(self) -> dict:
        with self.lock:
            if self.active is not None or self.needs_release:
                raise HTTPException(409, "An incident is already active")
            if not self.frames:
                raise HTTPException(409, "No camera footage is available")
            self._begin_incident(time.monotonic(), "debug")
            return {"id": self.active["id"], "status": "RECORDING"}


service = SilentSOS()


@asynccontextmanager
async def lifespan(_: FastAPI):
    service.start()
    yield
    service.close()


app = FastAPI(title="SilentSOS", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
def dashboard():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/video-feed")
def video_feed():
    return StreamingResponse(service.frame_stream(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.get("/api/state")
def state():
    return service.state()


@app.get("/api/incidents/{incident_id}/clip")
def clip(request: Request, incident_id: str):
    with service.lock:
        try:
            incident = service._incident(incident_id)
        except KeyError as exc:
            raise HTTPException(404, "Incident not found") from exc
        clip_path = incident["clip_path"]
    if not clip_path:
        raise HTTPException(409, "Clip is not ready")
    path = Path(clip_path)
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(path, media_type="video/mp4", headers={"Accept-Ranges": "bytes"})
    size = path.stat().st_size
    try:
        start, end = _parse_range(range_header, size)
    except ValueError:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})

    def stream_range():
        with path.open("rb") as video:
            video.seek(start)
            remaining = end - start + 1
            while remaining:
                chunk = video.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(
        stream_range(),
        status_code=206,
        media_type="video/mp4",
        headers={
            "Accept-Ranges": "bytes",
            "Content-Range": f"bytes {start}-{end}/{size}",
            "Content-Length": str(end - start + 1),
        },
    )


@app.post("/api/incidents/{incident_id}/dispatch")
def dispatch(
    incident_id: str,
    choice: Literal["police", "medical", "fire", "other", "ignore"] = Body(embed=True),
):
    return service.dispatch(incident_id, choice)


@app.post("/api/debug/trigger")
def debug_trigger():
    return service.debug_trigger()
