const el = {
  incidentDot: document.getElementById('incidentDot'),
  severityPill: document.getElementById('severityPill'),
  langPill: document.getElementById('langPill'),
  aiPill: document.getElementById('aiPill'),
  hotlinePill: document.getElementById('hotlinePill'),
  scenarioSelect: document.getElementById('scenarioSelect'),
  incidentBanner: document.getElementById('incidentBanner'),
  incTitle: document.getElementById('incTitle'),
  incMeta: document.getElementById('incMeta'),
  kpiErr: document.getElementById('kpiErr'),
  kpiP99: document.getElementById('kpiP99'),
  kpiBurn: document.getElementById('kpiBurn'),
  chartStatusText: document.getElementById('chartStatusText'),
  chartAreaPath: document.getElementById('chartAreaPath'),
  chartLinePath: document.getElementById('chartLinePath'),
  chartDot: document.getElementById('chartDot'),
  serviceGrid: document.getElementById('serviceGrid'),
  logBox: document.getElementById('logBox'),
  postmortemBox: document.getElementById('postmortemBox'),
  pmMttr: document.getElementById('pmMttr'),
  pmBody: document.getElementById('pmBody'),
  pinGateBanner: document.getElementById('pinGateBanner'),
  pinGateText: document.getElementById('pinGateText'),
  transcriptBox: document.getElementById('transcriptBox'),
  btnToggleAudio: document.getElementById('btnToggleAudio'),
  audioLabel: document.getElementById('audioLabel'),
  btnReopenIncident: document.getElementById('btnReopenIncident'),
  btnConnect: document.getElementById('btnConnect'),
  connectLabel: document.getElementById('connectLabel'),
  btnMic: document.getElementById('btnMic'),
  micLabel: document.getElementById('micLabel'),
  btnInterrupt: document.getElementById('btnInterrupt'),
  promptForm: document.getElementById('promptForm'),
  promptInput: document.getElementById('promptInput'),
  btnSend: document.getElementById('btnSend'),
  dtmfScreen: document.getElementById('dtmfScreen'),
  keypadGrid: document.getElementById('keypadGrid'),
  pagerForm: document.getElementById('pagerForm'),
  pagePhone: document.getElementById('pagePhone'),
  pageName: document.getElementById('pageName'),
  pagerMsg: document.getElementById('pagerMsg'),
  stBarge: document.getElementById('stBarge'),
  stPins: document.getElementById('stPins'),
  stTools: document.getElementById('stTools'),
  stLangs: document.getElementById('stLangs'),
  auditList: document.getElementById('auditList'),
  frameLog: document.getElementById('frameLog'),
  btnClearFrames: document.getElementById('btnClearFrames'),
  btnOpenGuide: document.getElementById('btnOpenGuide'),
  btnCloseGuide: document.getElementById('btnCloseGuide'),
  guideModal: document.getElementById('guideModal'),
  twimlBox: document.getElementById('twimlBox'),
};

let audioEnabled = true;
let ws = null;
let currentLang = 'en-US';
let currentSpoken = '';
let spokenIdx = 0;
let isSpeaking = false;
let recognition = null;
let isListening = false;
let audioCtx = null;

const DTMF_FREQS = {
  '1': [697, 1209], '2': [697, 1336], '3': [697, 1477],
  '4': [770, 1209], '5': [770, 1336], '6': [770, 1477],
  '7': [852, 1209], '8': [852, 1336], '9': [852, 1477],
  '*': [941, 1209], '0': [941, 1336], '#': [941, 1477],
};

function esc(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function formatHotline(num) {
  const m = String(num || '').match(/^\+1(\d{3})(\d{3})(\d{4})$/);
  return m ? `+1 (${m[1]}) ${m[2]}-${m[3]}` : num;
}

function playTone(digit) {
  if (!audioEnabled || !DTMF_FREQS[digit]) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const [f1, f2] = DTMF_FREQS[digit];
    const now = audioCtx.currentTime;
    const gain = audioCtx.createGain();
    gain.gain.setValueAtTime(0.07, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.13);
    gain.connect(audioCtx.destination);
    [f1, f2].forEach((f) => {
      const osc = audioCtx.createOscillator();
      osc.frequency.value = f;
      osc.connect(gain);
      osc.start(now);
      osc.stop(now + 0.13);
    });
  } catch {}
}

function speakChunk(text, lang) {
  if (!audioEnabled || !('speechSynthesis' in window) || !text.trim()) return;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang || currentLang;
  u.rate = 1.06;
  u.onstart = () => { isSpeaking = true; };
  u.onboundary = (e) => { if (typeof e.charIndex === 'number') spokenIdx = Math.max(spokenIdx, e.charIndex); };
  u.onend = () => { if (!window.speechSynthesis.speaking) isSpeaking = false; };
  window.speechSynthesis.speak(u);
}

function interruptSpeech() {
  const cut = spokenIdx > 0
    ? currentSpoken.slice(0, Math.min(currentSpoken.length, spokenIdx + 12))
    : currentSpoken.slice(0, Math.ceil(currentSpoken.length * 0.45));
  if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  isSpeaking = false;
  return cut.trim();
}

function renderChart(series, resolved) {
  if (!series || series.length < 2) return;
  const w = 360;
  const h = 108;
  const maxErr = 85;
  const pts = series.map((p, i) => {
    const x = (i / (series.length - 1)) * w;
    const y = h - Math.min(1, Math.max(0.02, p.err / maxErr)) * (h - 14) - 6;
    return [x.toFixed(1), y.toFixed(1)];
  });
  const lineD = pts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p[0]} ${p[1]}`).join(' ');
  const areaD = `${lineD} L ${w} ${h} L 0 ${h} Z`;
  const strokeColor = resolved ? '#12b76a' : '#f04438';
  el.chartLinePath.setAttribute('d', lineD);
  el.chartAreaPath.setAttribute('d', areaD);
  el.chartLinePath.setAttribute('stroke', strokeColor);
  el.chartAreaPath.setAttribute('fill', resolved ? 'url(#okArea)' : 'url(#errArea)');
  if (el.chartDot) {
    const last = pts[pts.length - 1];
    el.chartDot.setAttribute('cx', last[0]);
    el.chartDot.setAttribute('cy', last[1]);
    el.chartDot.setAttribute('fill', strokeColor);
  }
  el.chartStatusText.textContent = resolved ? 'NOMINAL (0.2%)' : 'ELEVATED 5XX';
  el.chartStatusText.className = `chart-legend ${resolved ? 'ok' : ''}`;
}

function renderState(st) {
  if (!st) return;
  const resolved = st.status === 'RESOLVED';

  el.incidentDot.className = `status-dot ${resolved ? '' : 'alert'}`;
  el.severityPill.textContent = `${st.severity} ${st.status} · ${st.incidentId}`;
  el.severityPill.className = `plate ${resolved ? 'plate-ok' : 'plate-danger'}`;
  el.langPill.textContent = `LANG: ${(st.language || 'en-US').toUpperCase()}`;

  el.scenarioSelect.value = st.scenarioKey;
  el.incidentBanner.className = `incident-heading ${resolved ? 'resolved' : ''}`;
  el.incTitle.textContent = st.title;
  el.incMeta.textContent = `${st.service} · ${st.currentVersion} (stable: ${st.stableVersion}) · ${st.region} · ${st.replicas} pods`;

  el.kpiErr.textContent = `${Number(st.errorRatePct).toFixed(1)}%`;
  el.kpiErr.className = `kpi-val ${resolved ? 'ok' : 'danger'}`;
  el.kpiP99.textContent = `${st.p99LatencyMs} ms`;
  el.kpiP99.className = `kpi-val ${resolved ? 'ok' : 'warn'}`;
  el.kpiBurn.textContent = st.revenueBurnPerMin > 0 ? `$${(st.revenueBurnPerMin / 1000).toFixed(1)}k/m` : '$0/m';
  el.kpiBurn.className = `kpi-val ${resolved ? 'ok' : 'danger'}`;

  renderChart(st.metricsSeries, resolved);

  el.serviceGrid.innerHTML = Object.entries(st.services || {})
    .map(([name, status]) => `<span class="svc-pill ${esc(status)}">${esc(name)}: ${esc(status)}</span>`)
    .join('');

  el.logBox.textContent = (st.recentLogs || []).join('\n');

  if (st.pendingAction) {
    el.pinGateBanner.classList.remove('hidden');
    el.pinGateText.textContent = `${st.pendingAction.summary} — punch ${st.safetyPinHint || '7319'}# on keypad to authorize`;
  } else {
    el.pinGateBanner.classList.add('hidden');
  }

  el.dtmfScreen.textContent = st.dtmfBuffer ? '•'.repeat(st.dtmfBuffer.length) + ` (${st.dtmfBuffer})` : 'PIN READY';

  if (st.postmortem) {
    el.postmortemBox.classList.remove('hidden');
    el.pmMttr.textContent = `MTTR ${st.postmortem.mttrSeconds}s`;
    el.pmBody.innerHTML = `<strong>${esc(st.postmortem.title)}</strong><br/>${esc(st.postmortem.summary)}<br/><em>Resolution:</em> ${esc(st.postmortem.resolution)}`;
  } else {
    el.postmortemBox.classList.add('hidden');
  }

  if (st.stats) {
    el.stBarge.textContent = st.stats.bargeIns;
    el.stPins.textContent = st.stats.pinApprovals;
    el.stTools.textContent = st.stats.toolCalls;
    el.stLangs.textContent = st.stats.languageSwitches;
  }
}

function renderAudit(items) {
  if (!items || !items.length) return;
  el.auditList.innerHTML = items
    .slice(0, 12)
    .map(
      (a) =>
        `<div class="audit-item ${esc(a.status)}"><strong>[${esc(a.status)}] ${esc(a.action)}</strong><br/>${esc(a.detail)}</div>`
    )
    .join('');
}

function appendTranscript({ speaker, text, latencyMs, mode, isEvent = false }) {
  const div = document.createElement('div');
  div.className = `msg ${isEvent ? 'EVENT' : speaker || 'RELAYOPS'}`;
  if (isEvent) {
    div.textContent = text;
  } else {
    const right = [latencyMs != null ? `${latencyMs}ms TTFT` : '', mode ? mode.toUpperCase() : '', new Date().toLocaleTimeString()]
      .filter(Boolean)
      .join(' · ');
    div.innerHTML = `<div class="msg-meta"><span>${esc(speaker)}</span><span>${esc(right)}</span></div><div>${esc(text)}</div>`;
  }
  el.transcriptBox.appendChild(div);
  el.transcriptBox.scrollTop = el.transcriptBox.scrollHeight;
}

function appendFrame(kind, title, payload) {
  const empty = el.frameLog.querySelector('.frame-empty');
  if (empty) empty.remove();
  const row = document.createElement('div');
  row.className = `frame-row ${kind}`;
  row.innerHTML = `<div class="frame-row-head"><span>${esc(kind)} · ${esc(title)}</span><span>${new Date().toLocaleTimeString()}</span></div><div class="frame-row-body">${esc(JSON.stringify(payload))}</div>`;
  el.frameLog.prepend(row);
  while (el.frameLog.children.length > 40) el.frameLog.lastElementChild.remove();
}

async function refreshAudit() {
  try {
    const data = await fetch('/api/audit').then((r) => r.json());
    renderAudit(data.audit);
  } catch {}
}

function connectSse() {
  const es = new EventSource('/api/events');
  es.addEventListener('init', (e) => {
    const d = JSON.parse(e.data);
    renderState(d.state);
    renderAudit(d.audit);
  });
  es.addEventListener('incident_state', (e) => {
    const d = JSON.parse(e.data);
    renderState(d.state);
    if (d.source !== 'monitor') void refreshAudit();
  });
  es.addEventListener('audit_refresh', (e) => {
    const d = JSON.parse(e.data);
    renderAudit(d.audit);
  });
  es.addEventListener('transcript', (e) => appendTranscript(JSON.parse(e.data)));
  es.addEventListener('barge_in', (e) => {
    const d = JSON.parse(e.data);
    appendTranscript({ isEvent: true, text: `[BARGE-IN] Context pruned at: "${d.utteranceUntilInterrupt}"` });
  });
  es.addEventListener('dtmf', (e) => {
    const d = JSON.parse(e.data);
    if (d.result?.action !== 'BUFFER_DIGIT') {
      appendTranscript({ isEvent: true, text: `[DTMF ${d.digit}] Action: ${d.result?.action}` });
      void refreshAudit();
    }
  });
  es.addEventListener('tool_call', (e) => {
    const d = JSON.parse(e.data);
    appendFrame('TOOL', d.name, { args: d.args, ok: d.result?.ok ?? true });
    void refreshAudit();
  });
  es.addEventListener('relay_frame', (e) => {
    const d = JSON.parse(e.data);
    appendFrame(d.direction, d.frame?.type || 'frame', d.frame);
  });
}

function setConnectedUi(connected) {
  if (el.connectLabel) {
    el.connectLabel.textContent = connected ? 'Hang Up Call' : 'Answer On-Call Page';
  } else {
    el.btnConnect.textContent = connected ? 'Hang Up Call' : 'Answer On-Call Page';
  }
  el.btnConnect.classList.toggle('connected', connected);
  el.btnMic.disabled = !connected;
  el.btnInterrupt.disabled = !connected;
  el.promptInput.disabled = !connected;
  el.btnSend.disabled = !connected;
}

async function toggleCall() {
  if (ws) {
    ws.close();
    return;
  }
  const status = await fetch('/api/status').then((r) => r.json());
  renderState(status.state);

  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  ws = new WebSocket(`${proto}//${location.host}/ws/relay`);

  ws.onopen = () => {
    setConnectedUi(true);
    currentLang = status.state?.language || 'en-US';
    ws.send(JSON.stringify({
      type: 'setup',
      sessionId: `VX-OPS-${Date.now()}`,
      callSid: `SIM-OPS-${Date.now().toString().slice(-5)}`,
      from: 'oncall-browser-sre',
      to: 'RELAYOPS-HOTLINE',
      customParameters: { callerId: 'oncall-browser-sre', source: 'browser-simulator' },
    }));
    currentSpoken = status.welcomeGreeting;
    spokenIdx = 0;
    appendTranscript({ speaker: 'RELAYOPS', text: status.welcomeGreeting });
    speakChunk(status.welcomeGreeting, currentLang);
  };

  ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.type === 'language') {
      currentLang = msg.ttsLanguage || 'en-US';
    } else if (msg.type === 'text' && msg.token) {
      if (!isSpeaking) { currentSpoken = ''; spokenIdx = 0; }
      currentSpoken += msg.token;
      speakChunk(msg.token, msg.lang || currentLang);
    }
  };

  ws.onclose = () => {
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    ws = null;
    setConnectedUi(false);
  };
}

function sendPrompt(text) {
  const clean = text.trim();
  if (!clean || !ws || ws.readyState !== 1) return;
  if (isSpeaking) {
    const cut = interruptSpeech();
    ws.send(JSON.stringify({ type: 'interrupt', utteranceUntilInterrupt: cut }));
  }
  ws.send(JSON.stringify({ type: 'prompt', voicePrompt: clean, lang: currentLang, last: true }));
}

function sendDtmf(digit) {
  playTone(digit);
  if (!ws || ws.readyState !== 1) {
    appendTranscript({ isEvent: true, text: '[KEYPAD] Select Answer On-Call Page first to transmit DTMF tones over /ws/relay.' });
    return;
  }
  if (isSpeaking) interruptSpeech();
  ws.send(JSON.stringify({ type: 'dtmf', digit }));
}

function initMic() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return;
  recognition = new SR();
  recognition.interimResults = false;
  recognition.continuous = false;
  recognition.onstart = () => {
    isListening = true;
    recognition.lang = currentLang;
    if (el.micLabel) el.micLabel.textContent = 'Listening...';
    el.btnMic.classList.add('listening');
    if (isSpeaking && ws) {
      ws.send(JSON.stringify({ type: 'interrupt', utteranceUntilInterrupt: interruptSpeech() }));
    }
  };
  recognition.onresult = (e) => {
    const t = e.results?.[0]?.[0]?.transcript;
    if (t) sendPrompt(t);
  };
  recognition.onend = () => {
    isListening = false;
    if (el.micLabel) el.micLabel.textContent = 'Push to Speak';
    el.btnMic.classList.remove('listening');
  };
}

el.btnConnect.addEventListener('click', () => void toggleCall());
el.btnMic.addEventListener('click', () => {
  if (!recognition) { el.promptInput.focus(); return; }
  isListening ? recognition.stop() : recognition.start();
});
el.btnInterrupt.addEventListener('click', () => {
  if (!ws || ws.readyState !== 1) return;
  ws.send(JSON.stringify({ type: 'interrupt', utteranceUntilInterrupt: interruptSpeech() || 'Checkout API is throwing...' }));
});
el.promptForm.addEventListener('submit', (e) => {
  e.preventDefault();
  const val = el.promptInput.value.trim();
  if (!val) return;
  el.promptInput.value = '';
  sendPrompt(val);
});
el.keypadGrid.addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-digit]');
  if (btn) sendDtmf(btn.dataset.digit);
});
el.btnToggleAudio.addEventListener('click', () => {
  audioEnabled = !audioEnabled;
  if (el.audioLabel) {
    el.audioLabel.textContent = `Audio: ${audioEnabled ? 'On' : 'Off'}`;
  } else {
    el.btnToggleAudio.textContent = `Audio: ${audioEnabled ? 'On' : 'Off'}`;
  }
  if (!audioEnabled && 'speechSynthesis' in window) window.speechSynthesis.cancel();
});
el.scenarioSelect.addEventListener('change', async () => {
  const res = await fetch('/api/incidents/trigger', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scenario: el.scenarioSelect.value }),
  }).then((r) => r.json());
  renderState(res.state);
  appendTranscript({ isEvent: true, text: `[INCIDENT] Opened ${res.state.incidentId}: ${res.state.title}` });
});
el.btnReopenIncident.addEventListener('click', async () => {
  const res = await fetch('/api/incidents/trigger', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scenario: el.scenarioSelect.value }),
  }).then((r) => r.json());
  renderState(res.state);
  appendTranscript({ isEvent: true, text: `[INCIDENT] Re-triggered ${res.state.incidentId} (${res.state.severity}) for fresh test.` });
});
el.pagerForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  el.pagerMsg.textContent = 'Placing P0 outbound page via Twilio...';
  el.pagerMsg.classList.remove('error');
  try {
    const res = await fetch('/api/page-oncall', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phoneNumber: el.pagePhone.value.trim(), engineerName: el.pageName.value.trim() }),
    });
    const d = await res.json();
    if (!res.ok || !d.ok) throw new Error(d.error || 'Call failed');
    el.pagerMsg.textContent = `Page placed. CallSid: ${d.callSid}`;
  } catch (err) {
    el.pagerMsg.textContent = err.message;
    el.pagerMsg.classList.add('error');
  }
});
el.btnClearFrames.addEventListener('click', () => {
  el.frameLog.innerHTML = '<div class="frame-empty">Frame log cleared.</div>';
});
el.btnOpenGuide.addEventListener('click', async () => {
  el.guideModal.classList.remove('hidden');
  try {
    el.twimlBox.textContent = await fetch('/twiml?caller=%2B14155550199').then((r) => r.text());
  } catch (e) {
    el.twimlBox.textContent = String(e);
  }
});
el.btnCloseGuide.addEventListener('click', () => el.guideModal.classList.add('hidden'));
el.guideModal.addEventListener('click', (e) => { if (e.target === el.guideModal) el.guideModal.classList.add('hidden'); });
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !el.guideModal.classList.contains('hidden')) {
    el.guideModal.classList.add('hidden');
  }
});

async function boot() {
  initMic();
  connectSse();
  const status = await fetch('/api/status').then((r) => r.json());
  el.aiPill.textContent = status.geminiEnabled ? `AI: ${status.geminiModel.toUpperCase()}` : 'AI: SMART FALLBACK';
  el.hotlinePill.textContent = status.twilioPhoneNumber
    ? `HOTLINE: ${formatHotline(status.twilioPhoneNumber)}`
    : 'PAGER: SIMULATOR READY';
  renderState(status.state);
  renderAudit(status.audit);
}
void boot();
