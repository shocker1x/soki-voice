const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const fmt = (v) => (v == null ? '–' : Math.round(v));
let room = null;
let timerId = null;
let agentTimeout = null;

// Page state drives the phone animation via CSS: idle | ringing | on-call
function setState(state, text) {
  if (state === 'idle') stopTimer();
  document.body.classList.toggle('ringing', state === 'ringing');
  document.body.classList.toggle('on-call', state === 'on-call');
  $('status').textContent = text;
}

function startTimer() {
  // Only one timer: the agent publishes several audio tracks (voice + background audio),
  // and each used to start its own interval, so hang-up left one running.
  // Also never start once the call has ended (a late track event could restart it).
  if (timerId || !room) return;
  const t0 = Date.now();
  timerId = setInterval(() => {
    const s = Math.floor((Date.now() - t0) / 1000);
    $('timer').textContent = `· ${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  }, 500);
}
function stopTimer() { clearInterval(timerId); timerId = null; $('timer').textContent = ''; }

function bubble(container, who, html) {
  const el = document.createElement('div');
  el.className = `msg ${who}`;
  el.innerHTML = html;
  container.appendChild(el);
  container.scrollTop = container.scrollHeight;
  return el;
}

// ---- Voice call over LiveKit ----
async function startCall() {
  $('callBtn').disabled = true;
  $('transcript').innerHTML = '';
  setState('ringing', 'Connecting…');

  const resp = await fetch('/api/token', { method: 'POST' });
  if (!resp.ok) {
    if (resp.status === 401) { location.href = '/login'; return; }
    setState('idle', (await resp.json()).detail || 'Could not start the call');
    $('callBtn').disabled = false;
    return;
  }
  const { url, token } = await resp.json();
  const { Room, RoomEvent, Track } = LivekitClient;
  room = new Room({ adaptiveStream: true, dynacast: true });

  // The handset lifts when the agent's voice arrives, i.e. when the call is really answered.
  room.on(RoomEvent.TrackSubscribed, (track) => {
    if (track.kind !== Track.Kind.Audio) return;
    const el = track.attach();
    el.dataset.agentAudio = '1';
    document.body.appendChild(el);
    setState('on-call', 'Connected');
    startTimer();
  });

  // Live transcripts: one bubble per speech segment, updated in place as words arrive.
  const segments = new Map();
  room.registerTextStreamHandler?.('lk.transcription', async (reader, info) => {
    const text = await reader.readAll();
    if (!text.trim()) return;
    const segId = info.attributes?.['lk.segment_id'] || info.id;
    const who = info.identity === room.localParticipant.identity ? 'you' : 'agent';
    let el = segments.get(segId);
    if (!el) { el = bubble($('transcript'), who, ''); segments.set(segId, el); }
    el.textContent = text;
    $('transcript').scrollTop = $('transcript').scrollHeight;
  });

  room.on(RoomEvent.Disconnected, endCallUi);
  await room.connect(url, token);
  await room.localParticipant.setMicrophoneEnabled(true);

  // The room is up; now we wait for the agent worker to join and speak.
  // If it never does, the worker is almost always not running or crashed.
  setState('ringing', 'Ringing… waiting for Soki to pick up');
  agentTimeout = setTimeout(() => {
    if (!document.body.classList.contains('on-call')) {
      setState('ringing', 'No answer. Is the voice worker running? (python -m app.livekit_worker dev)');
    }
  }, 12000);
  $('callBtn').textContent = 'Hang up';
  $('callBtn').disabled = false;
}

function endCallUi() {
  if (!room && !timerId) return; // already cleaned up (hang-up and Disconnected both call this)
  room = null;
  document.querySelectorAll('audio[data-agent-audio]').forEach((a) => a.remove());
  clearTimeout(agentTimeout);
  stopTimer();
  setState('idle', 'Call ended');
  $('callBtn').textContent = 'Start call';
  $('callBtn').disabled = false;
  setTimeout(loadCalls, 1500);
}

$('callBtn').onclick = async () => {
  if (room) {
    const r = room;
    endCallUi(); // update the UI right away instead of waiting for the Disconnected event
    await r.disconnect();
    return;
  }
  try { await startCall(); } catch (e) { setState('idle', 'Error: ' + e.message); $('callBtn').disabled = false; room = null; }
};

// ---- Text mode ----
let sessionId = null;
async function sendText() {
  const text = $('textIn').value.trim();
  if (!text) return;
  $('textIn').value = '';
  bubble($('chatLog'), 'you', esc(text));
  const pending = bubble($('chatLog'), 'agent', '…');
  const resp = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, session_id: sessionId }) });
  if (resp.status === 401) { location.href = '/login'; return; }
  const data = await resp.json();
  if (!resp.ok) { pending.textContent = data.detail; return; }
  sessionId = data.session_id;
  const tools = data.tools.length ? `${data.tools.join(', ')} · ` : '';
  pending.innerHTML = `${esc(data.reply)}<span class="meta">${esc(tools)}${data.llm_ms} ms</span>`;
  loadCalls();
loadDemoData();
}
$('sendBtn').onclick = sendText;
$('textIn').addEventListener('keydown', (e) => e.key === 'Enter' && sendText());

// ---- Recent calls and per-turn timings ----
async function loadCalls() {
  const resp = await fetch('/api/calls');
  if (!resp.ok) return;
  const calls = await resp.json();
  if (!calls.length) { $('calls').innerHTML = '<div class="empty">No calls yet.</div>'; return; }
  $('calls').innerHTML = `<table><tr><th>Call</th><th>Type</th><th>Started</th><th class="num">Turns</th><th class="num">Avg e2e</th></tr>${calls
    .map((c) => `<tr class="call-row" data-id="${esc(c.id)}"><td>${esc(c.id)}</td><td><span class="pill">${esc(c.source)}</span></td><td>${new Date(c.started_at).toLocaleString()}</td><td class="num">${c.turns}</td><td class="num">${fmt(c.avg_e2e_ms)}</td></tr>`)
    .join('')}</table>`;
  document.querySelectorAll('.call-row').forEach((r) => (r.onclick = () => showCall(r.dataset.id)));
}

async function showCall(id) {
  const d = await (await fetch(`/api/calls/${encodeURIComponent(id)}`)).json();
  $('callDetail').innerHTML = `<h3>${esc(id)}</h3><table><tr><th>#</th><th>Caller</th><th>Soki</th><th class="num">End of turn</th><th class="num">STT</th><th class="num">LLM ttft</th><th class="num">TTS ttfb</th><th class="num">Tools</th><th class="num">E2E</th></tr>${d.turns
    .map((t) => `<tr><td>${t.turn_index}</td><td>${esc(t.user_text)}</td><td>${esc(t.agent_text)}</td><td class="num">${fmt(t.end_of_turn_ms)}</td><td class="num">${fmt(t.stt_ms)}</td><td class="num">${fmt(t.llm_ttft_ms)}</td><td class="num">${fmt(t.tts_ttfb_ms)}</td><td class="num">${fmt(t.tool_ms)}</td><td class="num">${fmt(t.e2e_ms)}</td></tr>`)
    .join('')}</table>`;
  $('callDetail').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

// ---- Test data panel ----
const money = (n) => `$${Number(n).toLocaleString()}`;
function sayLine(text) { return `<span class="say" data-say="${esc(text)}">${esc(text)}</span>`; }
async function loadDemoData() {
  const resp = await fetch('/api/demo-data');
  if (!resp.ok) { $('demoOrders').innerHTML = `<div class="empty">Couldn't load test data (HTTP ${resp.status}).</div>`; return; }
  const d = await resp.json();
  $('demoOrders').innerHTML = `<div style="overflow-x:auto"><table><tr><th>Order</th><th>Customer</th><th>Phone last 4</th><th>Status</th><th>Item</th><th>What it tests</th><th>Try saying</th></tr>${d.orders
    .map((o) => `<tr><td class="mono">${esc(o.order_id)}</td><td>${esc(o.customer)}</td><td class="mono">${esc(o.phone_last4)}</td><td><span class="pill">${esc(o.status)}</span></td><td>${esc(o.items.join(', '))}<br><span class="sub">${money(o.total)}</span></td><td>${esc(o.tests)}</td><td>${sayLine(o.try_saying)}</td></tr>`)
    .join('')}</table></div>`;
  $('demoExtra').innerHTML = d.other_scenarios
    .map((x) => `<div class="tip"><span class="label">${esc(x.tests)}</span>${sayLine(x.try_saying)}</div>`).join('');
  $('demoProducts').innerHTML = d.products
    .map((p) => `<div class="tip"><span class="label">${esc(p.category)} · ${esc(p.sizes.join(', '))}</span>${esc(p.name)}, from ${money(p.price_from)}${p.in_stock ? '' : ' <span class="stock-no">(out of stock)</span>'}</div>`).join('');
  // Click a line to copy it, or drop it into the text-mode box.
  document.querySelectorAll('.say').forEach((el) => (el.onclick = async () => {
    $('textIn').value = el.dataset.say;
    try { await navigator.clipboard.writeText(el.dataset.say); } catch (e) { /* clipboard may be blocked; text box still filled */ }
    el.classList.add('copied');
    setTimeout(() => el.classList.remove('copied'), 1200);
  }));
}

$('logoutBtn').onclick = async () => { await fetch('/api/logout', { method: 'POST' }); location.href = '/login'; };
loadCalls();
loadDemoData();
