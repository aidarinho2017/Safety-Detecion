Build SilentSOS, a working hackathon MVP based on PRD.md. It is a hackathon project, so be minimal and focus on the best DEMO, try to make code as simple as possible but it must be working and demoable
SilentSOS turns an ordinary webcam into an intelligent emergency surveillance system.
Core functionality:
Real-time webcam monitoring.
Detect an open palm with five fingers held up for 6 consecutive seconds.
Immediately trigger an emergency alert.
Capture footage from 15 seconds before the gesture until 15 seconds after confirmation.
Use local AI to analyze the footage and generate a structured incident report describing observable events and the possible emergency type.
Allow the operator to review the footage and simulate emergency dispatch.
Frontend:
Beautiful, extremely minimal surveillance dashboard.
Black background, white typography, red emergency indicators.
Large live camera feed as the main element.
Gesture detection progress, system status and AI incident report.
No unnecessary pages, animations or visual clutter.
Technical requirements:
Everything must run locally on my laptop.
Consider MediaPipe, OpenCV, FFmpeg and lightweight vision-language models, but choose the most practical architecture yourself.
AI inference must not block the camera or delay emergency alerts.
Handle false triggers, duplicate alerts, camera failures and uncertain AI results.
No real emergency service calls.
We are a team with 3–4 hours available. Prioritize a reliable end-to-end demo, fast implementation and clean UI over production-level complexity.
Read PRD.md, inspect the repository and available hardware, and propose the simplest implementation plan. Ask questions if u don't understand anything, even something small and u might think it is obvious. The focus of hackathon is build with local LLMS, so let's discuss and build with the lightest one but good for project (this is a local project and will be hosted on my laptop), main priority is the local demo

## Addendum: Signal for Help (gesture-only extension)
Support the dynamic three-stage sequence open palm -> thumb across palm -> four fingers closed over thumb using existing MediaPipe landmarks, alongside the original six-second gesture. Validate sequence order and temporal continuity for a single tracked hand, reject incomplete sequences, share existing incident creation and duplicate suppression, label the source gesture in the dashboard, and keep the dynamic notification visual only. No new model, dependency, emergency dispatch behavior or change to the recording/VLM pipeline is required. Validate on a live camera before demo use; operator review remains necessary.
