let token = localStorage.getItem('wg_token'), last = null, saved = [], unit = localStorage.getItem('wg_unit') || 'C', cur = null;
const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const T = v => v == null ? '–' : Math.round(unit === 'F' ? v * 9 / 5 + 32 : v);
const icon = c => c == 0 ? '☀️' : c <= 2 ? '⛅' : c == 3 ? '☁️' : c <= 48 ? '🌫️' : c <= 57 ? '🌦️' : c <= 67 ? '🌧️' : c <= 77 ? '❄️' : c <= 82 ? '🌧️' : '⛈️';
const sky = (c, day) => document.body.dataset.sky = !day ? 'night' : c >= 95 ? 'storm' : c >= 51 ? 'rain' : c >= 3 ? 'cloud' : 'clear';
const wd = d => new Date(d + 'T00:00').toLocaleDateString('en', { weekday: 'short' });

async function api(path, method = 'GET', body) {
  const r = await fetch('/api/' + path, { method, body: body && JSON.stringify(body),
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token } });
  if (r.status === 401) { logout(); throw new Error('Please log in again'); }
  return r.json();
}
async function auth(kind) {
  const r = await fetch('/api/' + kind, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: $('#u').value, password: $('#p').value }) });
  const j = await r.json();
  if (!r.ok) { $('#err').textContent = j.error; return; }
  token = j.token; localStorage.setItem('wg_token', token); localStorage.setItem('wg_user', j.username); start();
}
function logout() { localStorage.removeItem('wg_token'); token = null; $('#app').style.display = 'none'; $('#auth').style.display = 'grid'; }
function toggleUnit() { unit = unit === 'C' ? 'F' : 'C'; localStorage.setItem('wg_unit', unit); $('#unit').textContent = '°' + unit; cur && render(cur); loadSide(); }

function render(w) {
  cur = w; sky(w.code, w.is_day);
  const isSaved = saved.some(l => l.name === w.name);
  const lo = Math.min(...w.days.map(d => d.lo)), hi = Math.max(...w.days.map(d => d.hi));
  $('#main').innerHTML = `
  <div class="glass hero"><div><div class="place">${esc(w.name)}</div><div class="t">${T(w.temp)}°</div>
    <div class="d">${esc(w.desc)}, feels like ${T(w.feels)}°</div><div class="meta">High ${T(w.days[0].hi)}° · Low ${T(w.days[0].lo)}°</div></div>
    <div style="text-align:right"><div class="big">${icon(w.code)}</div>
    <button class="btn" style="margin-top:12px" onclick="${isSaved ? '' : 'saveCity()'}" ${isSaved ? 'disabled style="margin-top:12px;opacity:.6"' : ''}>${isSaved ? 'Saved' : 'Save city'}</button></div></div>
  ${w.alerts.length ? `<div class="banner"><b>Heads-up (derived from forecast, not an official warning)</b><br>${w.alerts.slice(0, 4).map(a => `${esc(wd(a.day))}: ${esc(a.kind)}. ${esc(a.detail)}`).join('<br>')}</div>` : ''}
  <div class="tiles">
    <div class="glass tile"><small>Humidity</small><div>${w.humidity}%</div></div>
    <div class="glass tile"><small>Wind</small><div>${Math.round(w.wind)} <span>km/h</span></div></div>
    <div class="glass tile"><small>UV index</small><div>${Math.round(w.uv)}</div></div>
    <div class="glass tile"><small>Air quality</small><div>${w.aqi ?? '–'}</div><span>${esc(w.aqi_label || 'unavailable')}</span></div>
    <div class="glass tile"><small>Sunrise</small><div>${w.sunrise || '–'}</div></div>
    <div class="glass tile"><small>Sunset</small><div>${w.sunset || '–'}</div></div></div>
  <div class="glass card"><h3>Next 24 hours</h3><div class="hours">${w.hours.map(h => `<div class="hr"><small>${h.t}</small><div>${icon(h.code)}</div><b>${T(h.temp)}°</b><small>${h.rain ?? 0}%</small></div>`).join('')}</div></div>
  <div class="glass card"><h3>7-day forecast</h3>${w.days.map(d => `<div class="day"><span>${wd(d.date)}</span><span>${icon(d.code)}</span><span style="color:var(--mut)">${T(d.lo)}°</span>
    <div class="bar"><i style="left:${(d.lo - lo) / (hi - lo || 1) * 100}%;width:${Math.max(6, (d.hi - d.lo) / (hi - lo || 1) * 100)}%"></i></div><span>${T(d.hi)}°</span><span class="mm" style="color:var(--mut)">${d.rain ?? 0}%</span></div>`).join('')}</div>
  <div class="glass card"><h3>What to do today</h3>${w.tips.map(t => `<div class="tip">${esc(t)}</div>`).join('')}</div>`;
}
async function show(params) {
  $('#main').insertAdjacentHTML('afterbegin', '<div class="glass card" id="ld">Loading weather…</div>');
  try { const w = await api('weather?' + new URLSearchParams(params)); if (w.error) throw new Error(w.error); last = w.name.split(',')[0]; render(w); loadSide(); }
  catch (e) { $('#ld')?.remove(); $('#main').insertAdjacentHTML('afterbegin', `<div class="banner">${esc(e.message)}. Check the city name or your internet connection.</div>`); }
}
function search() { const n = $('#s').value.trim(); $('#sug').innerHTML = ''; if (n) show({ name: n }); }
async function saveCity() { await api('locations', 'POST', { name: cur.name.split(',')[0] }); loadSide(); render(cur); }
async function delLoc(id, e) { e.stopPropagation(); await api('locations/' + id, 'DELETE'); loadSide(); }

async function loadSide() {
  saved = await api('locations');
  $('#locs').innerHTML = saved.map(l => `<div class="city ${cur && cur.name === l.name ? 'on' : ''}" onclick='show({lat:${l.lat},lon:${l.lon},name:${JSON.stringify(l.name).replace(/'/g, "&#39;")}})'>
    <div>${esc(l.name.split(',')[0])}<br><small>${esc(l.desc ?? '')}</small></div><div><b>${l.temp != null ? T(l.temp) + '°' : ''}</b><button class="x" aria-label="Remove" onclick="delLoc(${l.id},event)">✕</button></div></div>`).join('') || '<small style="color:var(--mut)">Search a city, then choose Save city.</small>';
  const al = await api('alerts');
  $('#alerts').innerHTML = al.map(a => `<div class="al"><b>${esc(a.kind)}</b>, ${esc(a.location.split(',')[0])}<br>${esc(wd(a.day))}: ${esc(a.detail)}</div>`).join('') || '<small style="color:var(--mut)">No alerts right now.</small>';
}
function add(t, c) { const d = document.createElement('div'); d.className = 'm ' + c; d.textContent = t; $('#log').appendChild(d); $('#log').scrollTop = 1e9; return d; }
async function send(t) {
  t = (t || $('#q').value).trim(); if (!t) return; $('#q').value = ''; add(t, 'u'); const w = add('Checking the data…', 'b');
  try { const j = await api('chat', 'POST', { message: t, location: last }); w.textContent = j.reply || j.error;
    if (j.place && j.place.name !== (cur && cur.name)) show(j.place); }
  catch (e) { w.textContent = 'Error: ' + e.message; }
}
async function start() {
  $('#auth').style.display = 'none'; $('#app').style.display = 'grid'; $('#who').textContent = localStorage.getItem('wg_user') || ''; $('#unit').textContent = '°' + unit;
  $('#log').innerHTML = ''; add('Hi! Ask about forecasts, alerts, climate, what to wear, or say "Compare Chennai and Delhi".', 'b');
  try { (await api('history')).forEach(m => add(m.content, m.role === 'user' ? 'u' : 'b')); await loadSide(); if (saved[0]) show({ lat: saved[0].lat, lon: saved[0].lon, name: saved[0].name }); } catch (e) {}
}
$('#go').onclick = () => send(); $('#q').onkeydown = e => e.key === 'Enter' && send(); $('#s').onkeydown = e => e.key === 'Enter' && search();
document.querySelectorAll('.chips button').forEach(b => b.onclick = () => send(b.textContent));
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SR) { $('#mic').onclick = () => { const r = new SR(); r.lang = 'en-IN'; r.onresult = e => send(e.results[0][0].transcript); r.start(); }; } else $('#mic').style.display = 'none';
if (token) start();

let sugTimer;
$('#s').addEventListener('input', () => {
  clearTimeout(sugTimer); const v = $('#s').value.trim();
  if (v.length < 2) { $('#sug').innerHTML = ''; return; }
  sugTimer = setTimeout(async () => {
    try {
      const r = await api('suggest?name=' + encodeURIComponent(v));
      $('#sug').innerHTML = r.map((p, i) => `<button data-i="${i}">${esc(p.name)}</button>`).join('');
      $('#sug').querySelectorAll('button').forEach(b => b.onclick = () => { const p = r[b.dataset.i]; $('#sug').innerHTML = ''; $('#s').value = ''; show(p); });
    } catch (e) {}
  }, 300);
});
