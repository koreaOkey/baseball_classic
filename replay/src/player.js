(function () {
'use strict';
const E = window.ReplayEngine, { BASES, PARK, fenceDist, standHeight } = E, DEG = Math.PI / 180;
const $ = (id) => document.getElementById(id);
const v3 = (gx, gy, h = 0) => new THREE.Vector3(gx, h, -gy);
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const ease = (u) => u < 0 ? 0 : u > 1 ? 1 : u * u * (3 - 2 * u);
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
let cur = null;                                        // { input, play }
/*__SCENE__*/
/* ---------- 선수·공 ---------- */
const fielders = {}; for (let n = 1; n <= 9; n++) fielders[n] = figure('def');
fielders[2].scale.setScalar(0.85);
const batter = figure('off'), runners = [batter, figure('off'), figure('off'), figure('off')];
const batPivot = new THREE.Group(); batPivot.position.set(0, 0.8, 0.5); batter.userData.body.add(batPivot);
const bat = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.024, 1.0, 10), lambert(0xc9a46a)); bat.position.y = 0.4; batPivot.add(bat);
const ball = new THREE.Mesh(new THREE.SphereGeometry(0.2, 16, 12), new THREE.MeshBasicMaterial({ color: 0xffffff })); scene.add(ball);
const holdPoint = (F) => wingTip(F, 'wingR', new THREE.Vector3()) || new THREE.Vector3(F.position.x, 0.95, F.position.z);
const batFrom = new THREE.Quaternion(), batTo = new THREE.Quaternion(), batDir = new THREE.Vector3();
function swing(u) {
  const e = ease(u);
  batFrom.setFromUnitVectors(AY, batDir.set(-0.5, 1, -0.35).normalize()); batTo.setFromUnitVectors(AY, batDir.set(0.75, 0.12, 0.65).normalize());
  batPivot.quaternion.copy(batFrom).slerp(batTo, e);
  batter.userData.batPose = [0.1, 0.5 - 0.15 * e, 0.9 - 0.5 * e, 0.3 + 1.1 * e]; batter.userData.twist = 1.5 * e;
}

/* ---------- 기록 구역(면) · 추정 궤적(점선) ---------- */
const zoneMat = new THREE.MeshBasicMaterial({ color: 0xff9d2e, transparent: true, opacity: 0.55, depthWrite: false, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
const zoneMesh = new THREE.Mesh(new THREE.BufferGeometry(), zoneMat); zoneMesh.frustumCulled = false; zoneMesh.renderOrder = 2; scene.add(zoneMesh);
function drawZone(z) {
  const N = 32, pos = [], idx = [];
  for (let i = 0; i <= N; i++) {
    const a = z.a0 + (z.a1 - z.a0) * i / N;
    for (const d of [z.d0, z.d1]) { const h = Math.abs(a) <= 45 ? standHeight(d, a) : 0, p = v3(d * Math.sin(a * DEG), d * Math.cos(a * DEG), h ? h + 0.6 : 0.1); pos.push(p.x, p.y, p.z); }
    if (i < N) idx.push(2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 1, 2 * i + 3, 2 * i + 2);
  }
  zoneMesh.geometry.dispose(); zoneMesh.geometry = new THREE.BufferGeometry();
  zoneMesh.geometry.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); zoneMesh.geometry.setIndex(idx);
}
const DASH_MAX = 160, dashes = new THREE.InstancedMesh(new THREE.CylinderGeometry(1, 1, 1, 6), new THREE.MeshBasicMaterial({ color: 0xfff0c9 }), DASH_MAX);
dashes.frustumCulled = false; scene.add(dashes); let dashT = [];
function drawPath(B) {                                 // WebGL 선은 1px이라 짧은 막대로 점선을 만든다
  const pts = B.map((q) => ({ t: q[0], p: v3(q[1], q[2], Math.max(q[3], 0.12)) })), M = new THREE.Matrix4(), q = new THREE.Quaternion(), mid = new THREE.Vector3(), dir = new THREE.Vector3();
  dashT = []; let from = pts[0].p, acc = 0, on = true; const total = pts.reduce((s, x, i) => i ? s + x.p.distanceTo(pts[i - 1].p) : 0, 0), L = Math.max(0.9, total / DASH_MAX / 1.7);
  const r = clamp(total / 900, 0.04, 0.13);
  for (let i = 1; i < pts.length && dashT.length < DASH_MAX; i++) {
    acc += pts[i].p.distanceTo(pts[i - 1].p);
    if (acc < (on ? L * 1.9 : L)) continue;
    if (on) { dir.subVectors(pts[i].p, from); const len = dir.length(); q.setFromUnitVectors(AY, dir.normalize()); mid.addVectors(pts[i].p, from).multiplyScalar(0.5); dashes.setMatrixAt(dashT.length, M.compose(mid, q, new THREE.Vector3(r, len, r))); dashT.push(pts[i].t); }
    from = pts[i].p; on = !on; acc = 0;
  }
  dashes.instanceMatrix.needsUpdate = true; dashes.count = 0;
}

/* ---------- 이름표 ---------- */
const labels = $('labels');
[...Object.values(fielders), ...runners].forEach((f) => { const el = document.createElement('div'); el.className = 'lbl'; labels.append(el); f.userData.label = el; });
const tv = new THREE.Vector3();
function updateLabels() {
  const w = view.clientWidth, h = view.clientHeight, used = [];
  figures.forEach((f) => {
    const u = f.userData, el = u.label; el.style.display = 'none';
    if (!f.visible || !u.text || !u.show) return;
    tv.set(f.position.x, f.position.y + 1.85 * f.scale.y, f.position.z).project(camera);
    if (tv.z > 1 || Math.abs(tv.x) > 0.98 || Math.abs(tv.y) > 0.98) return;
    const x = (tv.x + 1) / 2 * w, y = (1 - tv.y) / 2 * h;
    if (y < 40 && x < 170) return;                     // '위에서 다시 보기' 자리
    if (used.some((q) => Math.abs(q[0] - x) < 58 && Math.abs(q[1] - y) < 20)) return;
    used.push([x, y]); el.textContent = u.text; el.classList.toggle('off', u.team === 'off'); el.style.display = '';
    el.style.transform = 'translate(-50%,-100%) translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px)';
  });
}

/* ---------- 카메라 ---------- */
const look = new THREE.Vector3(), pGoal = new THREE.Vector3(), lGoal = new THREE.Vector3(); let fovGoal = 40, shot = 'bat', snap = true;
const vfov = (hf) => clamp(2 * Math.atan(Math.tan(hf * DEG / 2) / Math.max(camera.aspect, 0.3)) / DEG, 12, 88);
function updateCamera(dt) {
  const P = cur.play, L = P.pickup || P.landing, tall = camera.aspect < 1;
  if (shot === 'bat') { pGoal.copy(v3(1.6, -10, 4.4)); lGoal.copy(v3(-0.4, 9, 0.4)); fovGoal = tall ? 32 : 46; }
  else if (shot === 'follow') { pGoal.copy(v3(L[0] * -0.12, -20, 17)); lGoal.copy(ball.position).lerp(v3(0, 30, 0), 0.22); fovGoal = tall ? 40 : 54; }
  else {                                              // 위에서: 홈과 구역이 함께 들어오게
    const far = Math.max(P.zone.d1, 46), a = clamp((P.zone.a0 + P.zone.a1) / 2, -60, 60) * DEG, m = P.zone.a1 > 90 ? 12 : far * 0.52;
    const c = P.zone.a1 > 90 ? [0, 12] : [Math.sin(a) * m, Math.cos(a) * m], H = (tall ? 1.15 : 1.5) * Math.max(far, 58);
    pGoal.copy(v3(c[0], c[1] - H * 0.28, H)); lGoal.copy(v3(c[0], c[1], 0)); fovGoal = tall ? 44 : 60;
  }
  if (snap) { camera.position.copy(pGoal); look.copy(lGoal); camera.fov = vfov(fovGoal); snap = false; }
  else { const k = 1 - Math.exp(-dt * 3); camera.position.lerp(pGoal, k); look.lerp(lGoal, 1 - Math.exp(-dt * 5)); camera.fov += (vfov(fovGoal) - camera.fov) * k; }
  camera.lookAt(look); camera.updateProjectionMatrix();
}
function cut(name) { if (shot === name) return; shot = name; snap = true; }

/* ---------- 한 순간 그리기: t = 타격 기준 시각 ---------- */
const PITCH_T = 0.5, WIND = 0.9;
function ballPath(B, t) { let i = 1; while (i < B.length - 1 && B[i][0] < t) i++; const a = B[i - 1], b = B[i], u = clamp((t - a[0]) / (b[0] - a[0] || 1), 0, 1); return v3(a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u, a[3] + (b[3] - a[3]) * u); }
function stand(f, x, y, tx, ty, moving, dt, now) { face(f, tx, ty, now); place(f, x, y); pose(f, moving, dt, 7); }
let called = 0;
function draw(t, dt, first) {
  const P = cur.play, T = P.throws;
  // 투수·타자
  if (t < 0) {
    const w = clamp((t + WIND + PITCH_T) / WIND, 0, 1), back = ease(w / 0.72), whip = ease((w - 0.72) / 0.28);
    fielders[1].userData.lean = w < 1 ? -0.34 * back + 0.86 * whip : 0.2; wings(fielders[1], 0.45 * back, 0.6 * back * (1 - whip), 0.7 * back, -1.5 * back + 3.3 * whip);
    ball.visible = t > -PITCH_T; const u = 1 + t / PITCH_T; ball.position.copy(v3(-0.4 * (1 - u), 16.8 + (0.5 - 16.8) * u, 1.7 + (0.85 - 1.7) * u + 0.35 * Math.sin(Math.PI * u)));
    batter.visible = true; if (first) { place(batter, -1.15, 0.15); setYaw(batter, Math.PI / 2); batter.userData.ready = true; } batPivot.visible = true; swing(clamp(1 + t / 0.16, 0, 1));
  } else { fielders[1].userData.lean = 0; batPivot.visible = t < 0.25; if (t > 0.25) { batter.userData.twist = 0; batter.userData.ready = false; } else swing(1); }
  // 수비
  let holder = null;
  if (P.tPick != null && t >= P.tPick) { holder = P.fielder; T.forEach((x) => { if (t >= x.t1) holder = x.target; }); }
  const flying = T.find((x) => t >= x.t0 && t < x.t1);
  for (let n = 1; n <= 9; n++) {
    const f = fielders[n], K = P.moves[n], h = E.home(n); let p = h, mv = false, to = null;
    if (K) { p = E.lerpKeys(K, t); const q = E.lerpKeys(K, t + 0.12); mv = t >= 0 && Math.hypot(q[0] - p[0], q[1] - p[1]) > 0.15; if (mv) to = q; }
    if (n === 1 && !K) p = [0, 18.1];
    const bp = ball.position; if (!to) to = t < 0 ? [0, n === 2 ? 30 : 0] : [bp.x, -bp.z];
    stand(f, p[0], p[1], to[0], to[1], mv, dt, first); f.userData.ready = n === 2 && t < 0;
    f.userData.show = shot !== 'bat' && (n === P.fielder || T.some((x) => x.target === n && t > x.t0 - 0.5) || shot === 'sky' && Math.hypot(h[0] - P.landing[0], h[1] - P.landing[1]) < 52);
    if (n === P.fielder && P.tPick != null && Math.abs(t - P.tPick + 0.2) < 0.45) wings(f, 0.4, 0.4, 1.25, 1.25);
  }
  T.forEach((x) => { const k = t - x.t0, F = fielders[x.by]; if (k > -0.3 && k < 0) wings(F, 0.3, 0.5, 0.5, -1.5 * ease((k + 0.3) / 0.3)); else if (k >= 0 && k < 0.35) wings(F, 0.2, 0.1, 0.3, 1.8 * (1 - k / 0.35)); if (t > x.t1 - 0.35 && t < x.t1 + 0.2) wings(fielders[x.target], 0.3, 0.3, 1.1, 1.1); });
  // 주자
  runners.forEach((f, i) => {
    const r = P.runs[i]; if (!r) { f.visible = false; return; }
    f.userData.show = shot !== 'bat';
    if (i === 0 && t < r.start) return;
    const q = E.runnerAt(r, t); f.visible = !(r.out && t > r.outAt + 0.9) && !(r.to === 4 && t > r.arrive + 0.8);
    stand(f, q.x, q.y, q.next[0], q.next[1], q.moving, dt, first); if (P.parsed.homer && q.moving && t > 2) { const fl = 0.72 + 0.2 * Math.sin(t * 9 + i); wings(f, fl, fl, 0.15, 0.15); }
  });
  // 공
  if (t >= 0) {
    ball.visible = true;
    if (flying) { const T0 = flying.t1 - flying.t0, u = (t - flying.t0) / T0; ball.position.copy(v3(flying.from[0] + (flying.to[0] - flying.from[0]) * u, flying.from[1] + (flying.to[1] - flying.from[1]) * u, 1 + Math.sin(u * Math.PI) * T0 * 1.6)); }
    else if (holder) ball.position.copy(holdPoint(fielders[holder]));
    else { ball.position.copy(ballPath(P.ball, t)); if (P.parsed.homer && t > P.tLand + 0.5) ball.visible = false; }
  }
  // 화면에서 지름 6px쯤으로 유지하되 실제 공(반지름 3.7cm)보다 작아지지는 않는다
  const perPx = 2 * camera.position.distanceTo(ball.position) * Math.tan(camera.fov * DEG / 2) / Math.max(view.clientHeight, 1);
  ball.scale.setScalar(Math.max(perPx * 3, 0.037) / 0.2);
  const size = shot === 'sky' ? 2.3 : shot === 'follow' ? 1.4 : 1; figures.forEach((f) => f.scale.setScalar(size * (f === fielders[2] ? 0.85 : 1)));   // 멀리서도 보이게
  dashes.count = shot === 'sky' || t >= 0 ? dashT.filter((x) => x <= t).length : 0;
  zoneMesh.visible = shot === 'sky' || t > P.tLand * 0.55 && !P.parsed.homer || P.parsed.homer && t > 1;
}

/* ---------- 진행 ---------- */
let clock = 0, phase = 'idle', running = false, raf = 0, last = 0, manual = null;
function post(type, data) {
  const m = Object.assign({ type }, data);
  try { if (window.webkit && webkit.messageHandlers && webkit.messageHandlers.replay) webkit.messageHandlers.replay.postMessage(m); else if (window.ReplayHost) window.ReplayHost.postMessage(JSON.stringify(m)); } catch (e) { /* 앱 밖에서 열었을 때 */ }
}
const call = (s) => { const c = $('call'); c.textContent = s; c.classList.remove('show'); void c.offsetWidth; c.classList.add('show'); };
function begin(ph) {
  phase = ph; called = 0; figures.forEach(rest); figures.forEach((f) => { f.userData.twist = 0; });
  clock = ph === 'live' ? -WIND - PITCH_T : -0.2; cut(manual === 'sky' || ph === 'sky' ? 'sky' : 'bat'); snap = true;
  $('phase').textContent = ph === 'sky' ? '위에서 다시 보기' : ''; draw(clock, 0, true);
}
function step(dt) {
  const P = cur.play, rate = phase === 'sky' ? 1.15 : clock > 0 && clock < Math.min(P.tLand, 1.2) ? 0.7 : 1;
  if (running) clock += dt * rate;
  if (phase === 'live' && clock > 0.12 && manual !== 'sky') cut('follow');
  draw(clock, running ? dt : 0, false);
  if (phase === 'live' && running) {
    const ev = [...P.outs.map((o) => [o.t, '아웃']), ...P.scores.map((s) => [s.t, '홈인'])]; if (P.parsed.homer) ev.push([P.tLand, '홈런']); ev.sort((a, b) => a[0] - b[0]);
    while (called < ev.length && clock >= ev[called][0]) call(ev[called++][1]);
  }
  animateFigures(running ? dt * rate : 0); updateCamera(dt);
  if (running && phase === 'live' && clock > P.end) begin('sky');
  else if (running && phase === 'sky' && clock > Math.max(P.tPick || P.tLand, ...P.throws.map((x) => x.t1)) + 0.8) { running = false; $('again').hidden = false; post('ended'); }
}
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000); last = now; step(dt); renderer.render(scene, camera); updateLabels();
  raf = running && !document.hidden ? requestAnimationFrame(frame) : 0;
}
function wake() { if (!raf && cur) { last = performance.now(); raf = requestAnimationFrame(frame); } }
document.addEventListener('visibilitychange', () => { if (!document.hidden) wake(); });
let pending = null;
function start() { if (pending) { const p = pending; pending = null; load(p); return; } $('again').hidden = true; running = true; begin(reduceMotion ? 'sky' : 'live'); wake(); }
$('again').addEventListener('click', start);
$('cam').addEventListener('click', () => { manual = manual === 'sky' ? null : 'sky'; $('cam').setAttribute('aria-pressed', String(manual === 'sky')); if (phase === 'live') cut(manual === 'sky' ? 'sky' : clock > 0.12 ? 'follow' : 'bat'); wake(); });

function hsl(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || ''); if (!m) return null; const c = new THREE.Color('#' + m[1]).getHSL({});
  return [c.h * 360, c.s, clamp(c.l, 0.14, 0.5)];
}
/* 앱이 부르는 입구. 그릴 수 없는 문장이면 false */
function load(input) {
  const play = E.buildPlay(input); if (!play) { post('unsupported', { eventId: input.eventId }); return false; }
  cur = { input, play }; const top = /초/.test(input.inning || ''), P = play.parsed;
  TEAM_HSL.off = hsl(top ? input.awayColor : input.homeColor) || TEAM_HSL.off; TEAM_HSL.def = hsl(top ? input.homeColor : input.awayColor) || TEAM_HSL.def;
  const dh = Math.abs(TEAM_HSL.off[0] - TEAM_HSL.def[0]) % 360;
  if (Math.min(dh, 360 - dh) < 32 || TEAM_HSL.off[1] < 0.2 && TEAM_HSL.def[1] < 0.2) TEAM_HSL.def = [TEAM_HSL.def[0], 0.06, TEAM_HSL.off[2] > 0.3 ? 0.17 : 0.45];   // 색이 비슷한 두 팀은 수비를 무채색으로
  Object.keys(teamMats).forEach((k) => { teamMats[k].map.dispose(); teamMats[k].dispose(); delete teamMats[k]; }); if (penguinProto) figures.forEach(dressFigure);
  for (let n = 1; n <= 9; n++) { const nm = input.defense && input.defense[n]; fielders[n].userData.text = E.POS[n - 1] + (nm ? ' ' + nm : ''); }
  runners.forEach((f, i) => { f.userData.text = play.runs[i] ? play.runs[i].name : ''; });
  drawZone(play.zone); drawPath(play.ball); drawBoard();
  $('who').textContent = [input.inning, P.name].filter(Boolean).join(' · '); $('what').textContent = P.desc.replace(/\s*\(.*\)/, '');
  $('pitch').textContent = input.pitch && input.pitch.stuff ? input.pitch.stuff + (input.pitch.kmh ? ' ' + input.pitch.kmh + 'km/h' : '') : '';
  $('zoneName').textContent = play.zone.name; start(); post('started', { eventId: input.eventId }); return true;
}
function resize() { const w = view.clientWidth, h = view.clientHeight; if (!w || !h) return; renderer.setSize(w, h, false); camera.aspect = w / h; snap = true; wake(); }
new ResizeObserver(resize).observe(view); resize();
const same = (a, b) => JSON.stringify([a.text, a.runners]) === JSON.stringify([b.text, b.runners]);
/* 실시간으로 문장이 늘거나 고쳐졌을 때. 재생을 끊지 않고 다음 '다시 보기'부터 반영한다 */
function update(input) { if (cur && !same(cur.input, input) && E.buildPlay(input)) pending = input; }
window.YagubomReplay = { load, update,
  loadAtBat(events, meta) { const i = E.fromAtBat(events, meta); if (!i) { post('unsupported'); return false; } return load(i); },
  updateAtBat(events, meta) { const i = E.fromAtBat(events, meta); if (i) update(i); }, pause() { running = false; }, resume() { if ($('again').hidden) { running = true; wake(); } },
  _ready: () => !!penguinProto, _seek(ph, t) { cancelAnimationFrame(raf); running = true; begin(ph); while (clock < t && phase === ph && running) step(1 / 60); running = false; cancelAnimationFrame(raf); raf = 0; renderer.render(scene, camera); updateLabels(); }, _state: () => ({ phase, clock, running }) };
(function wait() { if (penguinProto) post('ready'); else setTimeout(wait, 30); })();
})();
