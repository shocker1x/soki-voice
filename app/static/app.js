const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
let room = null;

// ---- Voice call over LiveKit ----
async function startCall() {
  $('callBtn').disabled = true;
  $('status').textContent = 'Connecting...';
  const resp = await fetch('/api/token', { method: 'POST' });
  if (!resp.ok) {
    $('status').textContent = (await resp.json()).detail || 'Could not get a token';
    $('callBtn').disabled = false;
    return;
  }
  const { url, token, room: roomName } = await resp.json();
  const { Room, RoomEvent, Track } = LivekitClient;
  room = new Room({ adaptiveStream: true, dynacast: true });

  // Play the agent's audio as soon as its track arrives.
  room.on(RoomEvent.TrackSubscribed, (track) => {
    if (track.kind === Track.Kind.Audio) document.body.appendChild(track.attach());
  });
  // Live transcripts. The agent streams partial text for each speech segment,
  // so keep one line per segment id and update it in place instead of appending.
  const segments = new Map();
  room.registerTextStreamHandler?.('lk.transcription', async (reader, info) => {
    const text = await reader.readAll();
    if (!text.trim()) return;
    const segId = info.attributes?.['lk.segment_id'] || info.id;
    const who = info.identity === room.localParticipant.identity ? 'You' : 'Soki';
    let el = segments.get(segId);
    if (!el) {
      el = document.createElement('div');
      el.className = 'msg' + (who === 'Soki' ? ' agent' : '');
      $('transcript').appendChild(el);
      segments.set(segId, el);
    }
    el.innerHTML = `<b>${who}:</b> ${esc(text)}`;
  });
  room.on(RoomEvent.Disconnected, endCallUi);

  await room.connect(url, token);
  await room.localParticipant.setMicrophoneEnabled(true);
  $('status').textContent = `In call (${roomName})`;
  $('callBtn').textContent = 'End call';
  $('callBtn').className = 'stop';
  $('callBtn').disabled = false;
}

function endCallUi() {
  room = null;
  $('status').textContent = 'Call ended';
  $('callBtn').textContent = 'Start call';
  $('callBtn').className = '';
  $('callBtn').disabled = false;
  setTimeout(loadCalls, 1500);
}

$('callBtn').onclick = async () => {
  if (room) { await room.disconnect(); return; }
  try { await startCall(); } catch (e) { $('status').textContent = 'Error: ' + e.message; $('callBtn').disabled = false; }
};

// ---- Text mode ----
let sessionId = null;
async function sendText() {
  const text = $('textIn').value.trim();
  if (!text) return;
  $('textIn').value = '';
  $('chatLog').insertAdjacentHTML('beforeend', `<div class="msg"><b>You:</b> ${esc(text)}</div>`);
  const resp = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, session_id: sessionId }) });
  const data = await resp.json();
  if (!resp.ok) { $('chatLog').insertAdjacentHTML('beforeend', `<div class="msg">${esc(data.detail)}</div>`); return; }
  sessionId = data.session_id;
  const tools = data.tools.length ? ` <span class="muted">[${data.tools.join(', ')} · ${data.llm_ms} ms]</span>` : ` <span class="muted">[${data.llm_ms} ms]</span>`;
  $('chatLog').insertAdjacentHTML('beforeend', `<div class="msg agent"><b>Soki:</b> ${esc(data.reply)}${tools}</div>`);
  loadCalls();
}
$('sendBtn').onclick = sendText;
$('textIn').addEventListener('keydown', (e) => e.key === 'Enter' && sendText());

// ---- Calls and per-turn timings (full dashboard comes in Phase 7) ----
const fmt = (v) => (v == null ? '' : Math.round(v));
async function loadCalls() {
  const calls = await (await fetch('/api/calls')).json();
  $('calls').innerHTML = `<table><tr><th>Call</th><th>Source</th><th>Turns</th><th>Avg e2e ms</th></tr>${calls
    .map((c) => `<tr><td><a href="#" data-id="${esc(c.id)}">${esc(c.id)}</a></td><td>${esc(c.source)}</td><td>${c.turns}</td><td>${fmt(c.avg_e2e_ms)}</td></tr>`)
    .join('')}</table>`;
  document.querySelectorAll('#calls a').forEach((a) => (a.onclick = (e) => { e.preventDefault(); showCall(a.dataset.id); }));
}
async function showCall(id) {
  const d = await (await fetch(`/api/calls/${encodeURIComponent(id)}`)).json();
  $('callDetail').innerHTML = `<h3>${esc(id)}</h3><table><tr><th>#</th><th>User</th><th>Agent</th><th>EOT</th><th>STT</th><th>LLM ttft</th><th>TTS ttfb</th><th>Tools</th><th>E2E</th></tr>${d.turns
    .map((t) => `<tr><td>${t.turn_index}</td><td>${esc(t.user_text)}</td><td>${esc(t.agent_text)}</td><td>${fmt(t.end_of_turn_ms)}</td><td>${fmt(t.stt_ms)}</td><td>${fmt(t.llm_ttft_ms)}</td><td>${fmt(t.tts_ttfb_ms)}</td><td>${fmt(t.tool_ms)}</td><td>${fmt(t.e2e_ms)}</td></tr>`)
    .join('')}</table>`;
}
loadCalls();
