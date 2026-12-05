const template = document.querySelector('#incidentTemplate');
const incidentsRoot = document.querySelector('#incidents');
const rendered = new Map();
let wasRecording = false;
let audioContext;

function unlockAudio() {
  audioContext ||= new (window.AudioContext || window.webkitAudioContext)();
  return audioContext.resume();
}

function playRecordingAlert() {
  unlockAudio().then(() => {
    const start = audioContext.currentTime;
    for (let index = 0; index < 6; index++) {
      const oscillator = audioContext.createOscillator();
      const gain = audioContext.createGain();
      const begins = start + index * 0.45;
      oscillator.frequency.value = index % 2 ? 660 : 880;
      gain.gain.setValueAtTime(0.06, begins);
      gain.gain.exponentialRampToValueAtTime(0.001, begins + 0.25);
      oscillator.connect(gain).connect(audioContext.destination);
      oscillator.start(begins);
      oscillator.stop(begins + 0.25);
    }
  }).catch(() => {});
}

function setStatus(element, value) {
  element.textContent = value;
  element.classList.toggle('offline', !['ONLINE', 'READY'].includes(value));
}

function reportNode(incident) {
  const root = document.createElement('div');
  if (['RECORDING', 'ENCODING', 'ANALYZING'].includes(incident.status)) {
    const text = document.createElement('p');
    text.className = 'status-line';
    text.textContent = incident.status;
    root.append(text);
    return root;
  }
  if (incident.status === 'REVIEW REQUIRED' || !incident.report) {
    const text = document.createElement('p');
    text.className = 'review-required';
    text.textContent = 'ANALYSIS UNAVAILABLE — MANUAL REVIEW REQUIRED';
    root.append(text);
    return root;
  }
  const report = incident.report;
  const urgent = ['threat', 'medical', 'fall', 'fire'].includes(report.type) && report.confidence !== 'low';
  root.className = urgent ? 'urgent' : 'muted';
  const sentence = document.createElement('p');
  sentence.className = 'what-happened';
  sentence.textContent = report.what_happened;
  const aiLabel = document.createElement('div');
  aiLabel.className = 'ai-label';
  aiLabel.textContent = 'AI SCENE ASSESSMENT';
  const labels = document.createElement('div');
  labels.className = 'report-labels';
  const tag = document.createElement('span');
  tag.textContent = report.type.replace('_', ' ').toUpperCase();
  const confidence = document.createElement('span');
  confidence.textContent = `${report.confidence.toUpperCase()} CONFIDENCE`;
  labels.append(tag, confidence);
  root.append(aiLabel, sentence, labels);
  if (!urgent) {
    const review = document.createElement('div');
    review.className = 'unclear-label';
    review.textContent = 'UNCLEAR — REVIEW FOOTAGE';
    root.append(review);
  }
  return root;
}

function updateIncident(incident) {
  let card = rendered.get(incident.id);
  if (!card) {
    card = template.content.firstElementChild.cloneNode(true);
    rendered.set(incident.id, card);
  }
  card.querySelector('.incident-title').textContent = incident.trigger_type === 'signal_for_help'
    ? 'SIGNAL FOR HELP CONFIRMED'
    : incident.trigger_type === 'debug' ? 'DEMO SIGNAL CONFIRMED' : 'DISTRESS SIGNAL CONFIRMED';
  card.querySelector('.incident-time').textContent = new Date(incident.created_at).toLocaleTimeString();
  const video = card.querySelector('video');
  if (incident.clip_ready && !video.src) video.src = `/api/incidents/${incident.id}/clip`;
  video.hidden = !incident.clip_ready;
  const report = card.querySelector('.report');
  report.replaceChildren(reportNode(incident));
  const toggle = card.querySelector('.dispatch-toggle');
  const options = card.querySelector('.dispatch-options');
  const choiceButtons = [...options.querySelectorAll('button')];
  const suggested = {
    'Dispatch police': 'police',
    'Dispatch ambulance': 'medical',
    'Dispatch fire service': 'fire',
  }[incident.report?.action];
  for (const option of choiceButtons) {
    option.classList.toggle('recommended', option.dataset.choice === suggested);
    option.classList.toggle('selected', option.dataset.choice === incident.dispatch_choice);
    option.disabled = false;
  }
  toggle.disabled = false;
  toggle.textContent = incident.dispatched_at
    ? incident.dispatch_choice === 'ignore' ? 'CHANGE RESPONSE · IGNORED' : `CHANGE DISPATCH · ${incident.dispatch_choice.toUpperCase()}`
    : 'DISPATCH';
  toggle.onclick = () => {
    options.hidden = !options.hidden;
  };
  const dispatch = async choice => {
    toggle.disabled = true;
    choiceButtons.forEach(option => { option.disabled = true; });
    try {
      const response = await fetch(`/api/incidents/${incident.id}/dispatch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ choice }),
      });
      if (!response.ok) throw new Error('Dispatch simulation failed');
      options.hidden = true;
      await refresh();
    } catch {
      toggle.disabled = false;
      choiceButtons.forEach(option => { option.disabled = false; });
    }
  };
  for (const option of choiceButtons) option.onclick = () => dispatch(option.dataset.choice);
  card.querySelector('.dispatch-note').textContent = incident.dispatched_at
    ? `${incident.dispatch_choice === 'ignore' ? 'Ignored' : 'Dispatched'} at ${new Date(incident.dispatched_at).toLocaleTimeString()} · No real call placed`
    : 'Demo only · No real emergency service call';
  return card;
}

let refreshing = false;
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const response = await fetch('/api/state', { cache: 'no-store' });
    const state = await response.json();
    setStatus(document.querySelector('#cameraStatus'), state.camera_status);
    setStatus(document.querySelector('#modelStatus'), state.model_status);
    document.querySelector('#cameraOffline').classList.toggle('visible', state.camera_status === 'OFFLINE');
    const percent = state.gesture_progress * 100;
    document.querySelector('#progress').style.width = `${percent}%`;
    document.querySelector('#seconds').textContent = `${(state.gesture_progress * 6).toFixed(1)} / 6.0 SEC`;
    document.querySelector('#gestureText').textContent = state.recording
      ? (state.recording_trigger === 'signal_for_help' ? 'Signal for Help · evidence recording' : 'Emergency footage recording')
      : state.signal_stage === 'thumb_tucked' ? 'Signal for Help · close fingers over thumb'
      : state.signal_stage === 'open_palm' ? 'Hold palm steady or tuck thumb for Signal for Help'
      : state.gesture_progress > 0 ? 'Hold open palm steady' : 'Waiting for signal';
    document.querySelector('#alert').classList.toggle('visible', state.recording);
    // Keep the dynamic help signal discreet: visual alert, no local siren.
    if (state.recording && !wasRecording && state.recording_trigger !== 'signal_for_help') playRecordingAlert();
    wasRecording = state.recording;
    document.querySelector('#incidentCount').textContent = state.incidents.length;
    document.querySelector('#empty').hidden = state.incidents.length > 0;
    for (const incident of [...state.incidents].reverse()) {
      const card = updateIncident(incident);
      if (!card.isConnected) incidentsRoot.prepend(card);
    }
  } catch {
    setStatus(document.querySelector('#cameraStatus'), 'CONNECTION LOST');
  } finally {
    refreshing = false;
  }
}

document.addEventListener('keydown', event => {
  if (event.key.toLowerCase() === 't' && !event.repeat) {
    fetch('/api/debug/trigger', { method: 'POST' }).then(refresh);
  }
});
document.addEventListener('pointerdown', unlockAudio, { once: true });
document.addEventListener('keydown', unlockAudio, { once: true });
unlockAudio().catch(() => {});

refresh();
setInterval(refresh, 100);
