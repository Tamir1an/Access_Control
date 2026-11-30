const $ = (id) => document.getElementById(id);
let mediaStream = null;
let scanning = false;
let passagePending = false;
let armed = true;
let lastKey = null;
let stableFrames = 0;
let emptyFrames = 0;
let gateLatchUntil = 0;
let selectedPhoto = null;
let scanTimer = null;
function peopleCountText(count) {
  const lastTwo = count % 100;
  const last = count % 10;
  const noun = lastTwo >= 11 && lastTwo <= 14 ? 'записей'
    : last === 1 ? 'запись' : last >= 2 && last <= 4 ? 'записи' : 'записей';
  return `${count} ${noun}`;
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, options);
  let data;
  try { data = await response.json(); } catch { data = {}; }
  if (!response.ok) {
    let message = data.detail || `HTTP ${response.status}`;
    if (typeof message === 'object') message = message.reason || JSON.stringify(message);
    throw new Error(message);
  }
  return data;
}

function activeTab(name) {
  document.querySelectorAll('.nav').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.toggle('active', p.id === `tab-${name}`));
  if (name === 'people') loadPeople();
  if (name === 'events') loadEvents();
  if (name === 'topology') loadStatus();
}
document.querySelectorAll('.nav').forEach(b => b.addEventListener('click', () => activeTab(b.dataset.tab)));

function setGate(mode, message) {
  const scene = $('gateScene');
  scene.classList.remove('open', 'denied');
  if (mode === 'open' || mode === 'denied') scene.classList.add(mode);
  $('gateMessage').textContent = message;
  const badge = $('decisionBadge');
  badge.className = `badge ${mode === 'open' ? 'good' : mode === 'denied' ? 'bad' : 'neutral'}`;
  badge.textContent = mode === 'open' ? 'Проход разрешён' : mode === 'denied' ? 'Доступ запрещён' : 'Ожидание';
}

function drawFace(bbox, allowed) {
  const canvas = $('faceOverlay');
  const video = $('cameraVideo');
  if (!video.videoWidth) return;
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!bbox) return;
  const [x, y, w, h] = bbox;
  ctx.strokeStyle = allowed ? '#24e6a7' : '#ff665e';
  ctx.lineWidth = 4;
  ctx.strokeRect(x * canvas.width, y * canvas.height, w * canvas.width, h * canvas.height);
}

function renderScan(result, preview = false) {
  const score = Number(result.similarity_percent || 0);
  $('similarityValue').textContent = result.face_count ? `${score.toFixed(1)}%` : '—';
  $('similarityBar').style.width = `${Math.max(0, Math.min(100, score))}%`;
  const threshold = Number(result.threshold_percent || 50);
  $('thresholdMark').style.left = `${threshold}%`;
  $('thresholdText').textContent = `Порог распознавания: ${threshold.toFixed(0)}%`;
  $('personName').textContent = result.full_name || (result.recognition_result === 'no_face' ? 'Лицо не найдено' : 'Неизвестный человек');
  $('accessText').textContent = result.access === 'allowed' ? 'Разрешён' : 'Запрещён';
  const reasons = {success: 'Лицо распознано', unknown: 'Совпадений нет', no_face: 'Поместите лицо в кадр', multiple_faces: 'В кадре несколько лиц', service_unavailable: 'Сервис недоступен'};
  $('resultText').textContent = reasons[result.recognition_result] || result.reason || 'Ожидание';
  drawFace(result.bbox, result.access === 'allowed');
  if (preview && Date.now() >= gateLatchUntil) {
    if (result.face_count === 1 && result.access !== 'allowed') setGate('denied', 'Доступ запрещён');
    else setGate('idle', 'Ожидание прохода');
  }
}

function commitResult(result) {
  renderScan(result);
  const allowed = result.access === 'allowed' && result.turnstile_state === 'open';
  setGate(allowed ? 'open' : 'denied', allowed ? `Проход открыт: ${result.full_name || result.person_id}` : 'Доступ запрещён');
  gateLatchUntil = Date.now() + 3200;
  window.setTimeout(() => { if (Date.now() >= gateLatchUntil) setGate('idle', 'Турникет закрыт'); }, 3300);
  loadSummary();
}

function captureFrame(video) {
  return new Promise((resolve, reject) => {
    if (!video.videoWidth) { reject(new Error('Камера ещё не готова')); return; }
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d').drawImage(video, 0, 0);
    canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('Не удалось получить кадр')), 'image/jpeg', .82);
  });
}

async function startCamera() {
  if (mediaStream) return;
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({video: {width: {ideal: 640}, height: {ideal: 480}, facingMode: 'user'}, audio: false});
    for (const id of ['cameraVideo', 'enrollVideo']) { $(id).srcObject = mediaStream; await $(id).play(); }
    $('cameraVideo').classList.add('visible');
    $('cameraPlaceholder').style.display = 'none';
    $('enrollCameraWrap').classList.add('visible');
    $('cameraBadge').className = 'badge good';
    $('cameraBadge').textContent = 'Камера работает';
    $('startCamera').disabled = true;
    $('stopCamera').disabled = false;
    scanTimer = window.setInterval(scanTick, 800);
  } catch (error) {
    $('cameraBadge').className = 'badge bad';
    $('cameraBadge').textContent = 'Нет доступа к камере';
    $('resultText').textContent = error.message || 'Проверьте разрешение браузера';
  }
}

function stopCamera() {
  if (scanTimer) clearInterval(scanTimer);
  scanTimer = null;
  mediaStream?.getTracks().forEach(track => track.stop());
  mediaStream = null;
  for (const id of ['cameraVideo', 'enrollVideo']) $(id).srcObject = null;
  $('cameraVideo').classList.remove('visible');
  $('cameraPlaceholder').style.display = 'flex';
  $('enrollCameraWrap').classList.remove('visible');
  $('cameraBadge').className = 'badge neutral';
  $('cameraBadge').textContent = 'Камера выключена';
  $('startCamera').disabled = false;
  $('stopCamera').disabled = true;
  drawFace(null, false);
}

async function scanTick() {
  if (!mediaStream || scanning || passagePending || document.hidden || !$('tab-pass').classList.contains('active')) return;
  scanning = true;
  try {
    const blob = await captureFrame($('cameraVideo'));
    const result = await requestJson('/api/scan', {method: 'POST', body: blob, headers: {'Content-Type': 'image/jpeg'}});
    renderScan(result, true);
    if (result.face_count !== 1) {
      emptyFrames++;
      stableFrames = 0;
      lastKey = null;
      if (emptyFrames >= 2) armed = true;
      return;
    }
    emptyFrames = 0;
    const key = result.person_id || 'unknown';
    stableFrames = key === lastKey ? stableFrames + 1 : 1;
    lastKey = key;
    if (stableFrames >= 2 && armed) {
      armed = false;
      passagePending = true;
      try {
        const final = await requestJson('/api/passage', {method: 'POST', body: blob, headers: {'Content-Type': 'image/jpeg'}});
        commitResult(final);
      } finally { passagePending = false; }
    }
  } catch (error) {
    $('resultText').textContent = `Ошибка: ${error.message}`;
  } finally { scanning = false; }
}

async function passFile(file) {
  if (!file) return;
  try {
    const result = await requestJson('/api/passage', {method: 'POST', body: file,
      headers: {'Content-Type': file.type || 'image/jpeg'}});
    commitResult(result);
  } catch (error) { $('resultText').textContent = `Ошибка: ${error.message}`; }
}

async function loadSummary() {
  try {
    const [stats, people, events] = await Promise.all([
      requestJson('/api/stats'), requestJson('/api/people'), requestJson('/api/events')]);
    $('allowedCount').textContent = stats.allowed;
    $('deniedCount').textContent = stats.denied;
    $('peopleCount').textContent = people.length;
    renderRecent(events.slice(0, 4));
  } catch { /* A node status is shown separately. */ }
}

function renderRecent(events) {
  const root = $('recentEvents');
  root.replaceChildren();
  if (!events.length) { root.innerHTML = '<div class="empty">Событий пока нет</div>'; return; }
  for (const event of events) {
    const item = document.createElement('div'); item.className = 'event-item';
    const dot = document.createElement('span'); dot.className = `event-dot ${event.access === 'allowed' ? 'good' : ''}`;
    const info = document.createElement('div');
    const name = document.createElement('div'); name.className = 'event-person'; name.textContent = event.full_name || 'Неизвестный человек';
    const meta = document.createElement('div'); meta.className = 'event-meta'; meta.textContent = `${new Date(event.timestamp).toLocaleString('ru-RU')} · ${event.camera_id} · ${event.similarity_percent.toFixed(1)}%`;
    info.append(name, meta);
    const status = document.createElement('div'); status.className = `event-state ${event.access === 'allowed' ? 'good' : ''}`; status.textContent = event.access === 'allowed' ? 'Проход' : 'Отказ';
    item.append(dot, info, status); root.append(item);
  }
}

async function loadPeople() {
  try {
    const people = await requestJson('/api/people');
    $('registryCount').textContent = peopleCountText(people.length);
    $('peopleCount').textContent = people.length;
    const root = $('peopleList'); root.replaceChildren();
    for (const person of people) {
      const card = document.createElement('div'); card.className = 'person-card';
      const img = document.createElement('img'); img.src = `/api/people/${encodeURIComponent(person.id)}/photo`; img.alt = '';
      const info = document.createElement('div'); info.className = 'info';
      const title = document.createElement('strong'); title.textContent = person.full_name;
      const sub = document.createElement('small'); sub.textContent = `${person.id} · ${person.role} · ${person.templates} шаблон`;
      info.append(title, sub);
      const pill = document.createElement('span'); pill.className = `access-pill ${person.allowed ? '' : 'no'}`; pill.textContent = person.allowed ? 'Разрешён' : 'Запрещён';
      const toggle = document.createElement('button'); toggle.className = 'access-toggle'; toggle.textContent = 'Изменить доступ';
      toggle.addEventListener('click', async () => {
        try { await requestJson(`/api/people/${encodeURIComponent(person.id)}/access`, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({allowed: !person.allowed})}); loadPeople(); }
        catch (e) { $('enrollMessage').textContent = e.message; }
      });
      const remove = document.createElement('button'); remove.className = 'delete-person'; remove.textContent = 'Удалить';
      remove.setAttribute('aria-label', `Удалить ${person.full_name} из реестра`);
      remove.addEventListener('click', async () => {
        if (!window.confirm(`Удалить ${person.full_name} (${person.id})? Фото и шаблон лица будут удалены. События прохода останутся в журнале без имени.`)) return;
        remove.disabled = true;
        try {
          await requestJson(`/api/people/${encodeURIComponent(person.id)}`, {method: 'DELETE'});
          await loadPeople();
          await loadSummary();
          if ($('tab-events').classList.contains('active')) await loadEvents();
        } catch (e) {
          remove.disabled = false;
          $('enrollMessage').className = 'form-message error';
          $('enrollMessage').textContent = `Не удалось удалить: ${e.message}`;
        }
      });
      const actions = document.createElement('div'); actions.className = 'person-actions';
      actions.append(toggle, remove);
      card.append(img, info, pill, actions); root.append(card);
    }
    if (!people.length) root.innerHTML = '<div class="empty">Людей пока нет</div>';
  } catch (error) { $('peopleList').textContent = `Ошибка: ${error.message}`; }
}

async function loadEvents() {
  try {
    const events = await requestJson('/api/events');
    const body = $('eventsBody'); body.replaceChildren();
    for (const e of events) {
      const tr = document.createElement('tr');
      const values = [new Date(e.timestamp).toLocaleString('ru-RU'), e.camera_id, e.full_name || 'Неизвестный',
        `${e.similarity_percent.toFixed(1)}%`, e.access === 'allowed' ? 'Разрешено' : 'Отказ', e.reason, e.turnstile_state];
      values.forEach((value, i) => { const td = document.createElement('td'); td.textContent = value; if (i === 4) td.className = e.access === 'allowed' ? 'status-allowed' : 'status-denied'; tr.append(td); });
      body.append(tr);
    }
    if (!events.length) body.innerHTML = '<tr><td colspan="7" class="empty">Событий пока нет</td></tr>';
  } catch (error) { $('eventsBody').innerHTML = `<tr><td colspan="7" class="empty">Сервис журнала недоступен</td></tr>`; }
}

async function loadStatus() {
  try {
    const status = await requestJson('/api/status');
    const online = Object.values(status).filter(Boolean).length;
    const total = Object.keys(status).length;
    $('connection').className = `connection ${online === total ? '' : 'bad'}`;
    $('connection').textContent = `${online}/${total} узлов в сети`;
    const labels = {camera: 'Камера', recognition: 'Распознавание 1', recognition2: 'Распознавание 2', authorization: 'Авторизация', turnstile: 'Турникет', events: 'Журнал'};
    const root = $('nodeStatuses'); root.replaceChildren();
    for (const [key, ok] of Object.entries(status)) {
      const span = document.createElement('span'); span.className = ok ? '' : 'down'; span.textContent = `${labels[key] || key}: ${ok ? 'в сети' : 'недоступен'}`; root.append(span);
    }
  } catch { $('connection').className = 'connection bad'; $('connection').textContent = 'Нет связи'; }
}

$('startCamera').addEventListener('click', startCamera);
$('stopCamera').addEventListener('click', stopCamera);
$('passFile').addEventListener('change', e => { passFile(e.target.files[0]); e.target.value = ''; });
$('refreshPass').addEventListener('click', loadSummary);
$('refreshEvents').addEventListener('click', loadEvents);
document.querySelectorAll('[data-demo]').forEach(b => b.addEventListener('click', async () => {
  try { commitResult(await requestJson(`/demo/${b.dataset.demo}`, {method: 'POST'})); }
  catch (error) { $('resultText').textContent = error.message; }
}));

$('enrollFile').addEventListener('change', event => {
  selectedPhoto = event.target.files[0] || null;
  if (selectedPhoto) {
    $('enrollPreview').src = URL.createObjectURL(selectedPhoto);
    $('enrollPreview').style.display = 'block';
    $('photoPlaceholder').style.display = 'none';
  }
});
$('capturePhoto').addEventListener('click', async () => {
  if (!mediaStream) await startCamera();
  if (!mediaStream) { $('enrollMessage').textContent = 'Разрешите доступ к веб-камере'; return; }
  try {
    const blob = await captureFrame($('enrollVideo'));
    selectedPhoto = new File([blob], 'webcam.jpg', {type: 'image/jpeg'});
    $('enrollPreview').src = URL.createObjectURL(blob);
    $('enrollPreview').style.display = 'block';
    $('photoPlaceholder').style.display = 'none';
    $('enrollMessage').textContent = 'Снимок готов';
  } catch (error) { $('enrollMessage').textContent = error.message; }
});
$('enrollForm').addEventListener('submit', async event => {
  event.preventDefault();
  const message = $('enrollMessage'); message.className = 'form-message';
  if (!selectedPhoto) { message.className = 'form-message error'; message.textContent = 'Добавьте фото из файла или веб-камеры'; return; }
  const form = new FormData(event.target);
  form.set('file', selectedPhoto);
  try {
    const person = await requestJson('/api/people', {method: 'POST', body: form});
    message.textContent = `${person.full_name} добавлен в базу`;
    event.target.reset(); selectedPhoto = null;
    $('enrollPreview').style.display = 'none'; $('photoPlaceholder').style.display = 'block';
    await loadPeople(); await loadSummary();
  } catch (error) { message.className = 'form-message error'; message.textContent = `Не удалось добавить: ${error.message}`; }
});

loadSummary(); loadStatus();
window.setInterval(() => { loadSummary(); loadStatus(); if ($('tab-events').classList.contains('active')) loadEvents(); }, 5000);
