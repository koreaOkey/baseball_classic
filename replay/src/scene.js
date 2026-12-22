// 구장·펭귄. prototypes/3d-replay에서 옮겨 온 부분이라 player.js 안에 끼워 넣어 빌드한다.
/* ---------- renderer & scene ---------- */
const view = $('view'), canvas = $('field');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xa9cbe6);
scene.fog = new THREE.Fog(0xa9cbe6, 220, 520);
const camera = new THREE.PerspectiveCamera(40, 1, 0.5, 1200);
scene.add(new THREE.HemisphereLight(0xe4f1ff, 0x48663a, 0.62));
const sun = new THREE.DirectionalLight(0xfff1d8, 0.74);
sun.position.set(-70, 110, 30);
sun.target.position.set(0, 0, -50);
sun.castShadow = true;
sun.shadow.mapSize.set(1024, 1024);
Object.assign(sun.shadow.camera, { left: -110, right: 110, top: 110, bottom: -110, near: 10, far: 400 });
scene.add(sun, sun.target);

const lambert = (c, extra) => new THREE.MeshLambertMaterial(Object.assign({ color: c }, extra || {}));
function canvasTex(w, h, draw, rx, ry) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(rx || 1, ry || 1);
  t.anisotropy = 4;
  return t;
}
function flat(shape, mat, layer) {
  const m = new THREE.Mesh(new THREE.ShapeGeometry(shape, 64), mat);
  m.rotation.x = -Math.PI / 2;
  m.position.y = 0.02 * layer;
  m.receiveShadow = true;
  scene.add(m);
  return m;
}
function shapeFrom(pts) { const s = new THREE.Shape(); pts.forEach(([x, y], i) => i ? s.lineTo(x, y) : s.moveTo(x, y)); s.closePath(); return s; }
function circleShape(cx, cy, r) { const s = new THREE.Shape(); s.absarc(cx, cy, r, 0, Math.PI * 2, false); return s; }

// grass with mowing stripes
const grassTex = canvasTex(512, 512, (g, w, h) => {
  for (let i = 0; i < 16; i++) { g.fillStyle = i % 2 ? '#3f7f3b' : '#478c42'; g.fillRect(0, i * 32, w, 32); }
}, 7, 7);
grassTex.rotation = Math.PI / 4;
const ground = new THREE.Mesh(new THREE.CircleGeometry(300, 96), lambert(0xffffff, { map: grassTex }));
ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; scene.add(ground);

const dirt = lambert(0xb0784c), dirtDark = lambert(0x9c6a43), infieldGrass = lambert(0x4a9145), chalk = lambert(0xf4f4ef);
// infield skin: arc of radius 29 m around the rubber, closed along the foul lines
(function () {
  let phi0 = 0;
  for (let p = 0; p < Math.PI; p += 0.0005) { if (18.44 + 29 * Math.cos(p) <= 29 * Math.sin(p)) { phi0 = p; break; } }
  const pts = [[0, 0]];
  for (let k = 0; k <= 80; k++) { const p = phi0 - (2 * phi0) * k / 80; pts.push([29 * Math.sin(p), 18.44 + 29 * Math.cos(p)]); }
  flat(shapeFrom(pts), dirt, 1);
})();
flat(shapeFrom([[0, 4.1], [16.9, 19.4], [0, 35.9], [-16.9, 19.4]]), infieldGrass, 2);
flat(circleShape(0, 18.44, 2.74), dirt, 3);
flat(circleShape(0, 0, 4.0), dirt, 3);
// warning track
(function () {
  const outer = [], inner = [];
  for (let th = -45; th <= 45; th += 1) { const d = fenceDist(th); outer.push([d * Math.sin(th * DEG), d * Math.cos(th * DEG)]); inner.push([(d - 4.5) * Math.sin(th * DEG), (d - 4.5) * Math.cos(th * DEG)]); }
  flat(shapeFrom(outer.concat(inner.reverse())), dirtDark, 2);
})();
// foul lines and batter's boxes
function stripe(a, b, w) {
  const dx = b[0] - a[0], dy = b[1] - a[1], L = Math.hypot(dx, dy), nx = -dy / L * w / 2, ny = dx / L * w / 2;
  flat(shapeFrom([[a[0] + nx, a[1] + ny], [b[0] + nx, b[1] + ny], [b[0] - nx, b[1] - ny], [a[0] - nx, a[1] - ny]]), chalk, 4);
}
[[1, 1], [-1, 1]].forEach(([sx]) => { const d = fenceDist(sx * 45); stripe([0, 0], [sx * d * Math.SQRT1_2, d * Math.SQRT1_2], 0.1); });
[[-1], [1]].forEach(([s]) => {
  const x0 = s * 0.45, x1 = s * 1.67, y0 = -0.9, y1 = 0.9 + 0.3;
  stripe([x0, y0], [x0, y1], 0.08); stripe([x1, y0], [x1, y1], 0.08); stripe([x0, y0], [x1, y0], 0.08); stripe([x0, y1], [x1, y1], 0.08);
});
// bases, rubber, plate
[1, 2, 3].forEach((b) => { const m = new THREE.Mesh(new THREE.BoxGeometry(0.38, 0.08, 0.38), chalk); m.position.copy(v3(BASES[b][0], BASES[b][1], 0.04)); m.rotation.y = Math.PI / 4; m.castShadow = true; scene.add(m); });
(function () {
  const plate = new THREE.Mesh(new THREE.ShapeGeometry(shapeFrom([[-0.216, 0.432], [0.216, 0.432], [0.216, 0.216], [0, 0], [-0.216, 0.216]])), chalk);
  plate.rotation.x = -Math.PI / 2; plate.position.y = 0.03; scene.add(plate);
  const rubber = new THREE.Mesh(new THREE.BoxGeometry(0.61, 0.05, 0.15), chalk); rubber.position.copy(v3(0, 18.44, 0.25)); scene.add(rubber);
  const mound = new THREE.Mesh(new THREE.CylinderGeometry(0.6, 2.74, 0.25, 32), dirt); mound.position.copy(v3(0, 18.44, 0.12)); mound.receiveShadow = true; scene.add(mound);
})();

// outfield wall, poles and stands
const wallMat = lambert(0x1f4e5e, { side: THREE.DoubleSide });
const crowdTex = canvasTex(1024, 512, (g, w, h) => {
  g.fillStyle = '#596067'; g.fillRect(0, 0, w, h);
  for (let r = 0; r < 64; r++) {
    g.fillStyle = r % 2 ? '#646b72' : '#5d646b'; g.fillRect(0, r * 8, w, 5);
    for (let x = 0; x < w; x += 5) {
      if (Math.random() < 0.55) {
        const pick = Math.random();
        g.fillStyle = pick < 0.34 ? '#b8414f' : pick < 0.56 ? '#d9d9d6' : pick < 0.7 ? '#33383d' : pick < 0.8 ? '#c9ad7d' : '#7d8894';
        g.fillRect(x, r * 8 + 1, 3, 4);
      }
    }
  }
}, 8, 1);
function strip(pts, normals, h0, depth, slope, mat, uRepeat) {
  const pos = [], uv = [], idx = [];
  let acc = 0;
  pts.forEach((p, i) => {
    if (i) acc += Math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]);
    const n = normals[i];
    const a = v3(p[0], p[1], h0), b = v3(p[0] + n[0] * depth, p[1] + n[1] * depth, h0 + depth * slope);
    pos.push(a.x, a.y, a.z, b.x, b.y, b.z);
    uv.push(acc / uRepeat, 0, acc / uRepeat, 1);
    if (i) { const k = i * 2; idx.push(k - 2, k - 1, k, k - 1, k + 1, k); }
  });
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx); g.computeVertexNormals();
  const m = new THREE.Mesh(g, mat); m.receiveShadow = true; scene.add(m); return m;
}
(function () {
  const pts = [], nrm = [];
  for (let th = -45; th <= 45; th += 1) { const d = fenceDist(th); pts.push([d * Math.sin(th * DEG), d * Math.cos(th * DEG)]); nrm.push([Math.sin(th * DEG), Math.cos(th * DEG)]); }
  strip(pts, nrm, 0, 0.0001, PARK.fenceH / 0.0001, wallMat, 10);           // the wall itself (vertical)
  strip(pts, nrm, PARK.fenceH, 0.6, 0, lambert(0xf2c14e), 10);               // yellow home-run line on top
  strip(pts, nrm, PARK.fenceH, 38, 0.45, lambert(0xffffff, { map: crowdTex, side: THREE.DoubleSide }), 120);
  [-45, 45].forEach((th) => {
    const d = fenceDist(th);
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.15, 0.15, 16, 8), lambert(0xf2d23c));
    pole.position.copy(v3(d * Math.sin(th * DEG), d * Math.cos(th * DEG), 8)); pole.castShadow = true; scene.add(pole);
  });
  // foul-side boundary: from each pole back along the line (offset 15 m) and around behind home
  const side = [];
  const off = 15;
  for (let s = 95; s >= 12; s -= 4) side.push([(s + off) * Math.SQRT1_2, (s - off) * Math.SQRT1_2]);
  const arc = [];
  const r0 = Math.hypot(side[side.length - 1][0], side[side.length - 1][1]);
  const a0 = Math.atan2(side[side.length - 1][0], side[side.length - 1][1]);
  for (let a = a0; a <= 2 * Math.PI - a0 + 1e-6; a += (2 * Math.PI - 2 * a0) / 24) arc.push([r0 * Math.sin(a), r0 * Math.cos(a)]);
  const left = side.slice().reverse().map(([x, y]) => [-x, y]);
  const all = side.concat(arc.slice(1, -1), left);
  const nrm2 = all.map(([x, y], i) => {                // 옆은 파울선에 수직, 홈 뒤는 부채꼴. 모서리에서 겹치지 않는다
    if (i < side.length) return [Math.SQRT1_2, -Math.SQRT1_2];
    if (i >= all.length - left.length) return [-Math.SQRT1_2, -Math.SQRT1_2];
    const L = Math.hypot(x, y - 20); return [x / L, (y - 20) / L];
  });
  strip(all, nrm2, 0, 0.0001, 1.4 / 0.0001, wallMat, 10);
  strip(all, nrm2, 1.4, 34, 0.5, lambert(0xffffff, { map: crowdTex, side: THREE.DoubleSide }), 120);
})();

// center-field scoreboard
const boardCanvas = document.createElement('canvas'); boardCanvas.width = 512; boardCanvas.height = 192;
const boardTex = new THREE.CanvasTexture(boardCanvas);
(function () {
  const board = new THREE.Mesh(new THREE.PlaneGeometry(30, 11.25), new THREE.MeshBasicMaterial({ map: boardTex }));
  board.position.copy(v3(0, 150, 30)); board.rotation.y = 0; scene.add(board);
  const frame = new THREE.Mesh(new THREE.BoxGeometry(31.5, 12.6, 1), lambert(0x1a1f22)); frame.position.copy(v3(0, 150.6, 30)); scene.add(frame);
  const leg = new THREE.Mesh(new THREE.BoxGeometry(3, 24, 2), lambert(0x2b3136)); leg.position.copy(v3(0, 151, 12)); scene.add(leg);
})();
function drawBoard() {
  const g = boardCanvas.getContext('2d');
  g.fillStyle = '#0b0f0d'; g.fillRect(0, 0, 512, 192);
  if (!cur) { boardTex.needsUpdate = true; return; }
  g.fillStyle = '#ffb547'; g.font = '700 40px "Apple SD Gothic Neo", "Noto Sans KR", sans-serif'; g.textAlign = 'left';
  g.fillText(cur.input.awayName || '', 40, 80); g.fillText(cur.input.homeName || '', 40, 152);
  g.textAlign = 'right'; g.font = '800 54px "Apple SD Gothic Neo", "Noto Sans KR", sans-serif';
  if (cur.input.awayScoreAfter != null) g.fillText(String(cur.input.awayScoreAfter), 470, 84);
  if (cur.input.homeScoreAfter != null) g.fillText(String(cur.input.homeScoreAfter), 470, 156);
  boardTex.needsUpdate = true;
}

/* ---------- players: the 야구봄 penguin ----------
   Each figure is a heading group (position + yaw) holding a body group that waddles, leans, twists and breathes.
   The model has four bones (two wings, two feet) with no parent bone, so their rotations are in model axes:
   x = the penguin's left, y = up, z = front. Team colour is painted into a copy of the texture. */
const PENGUIN_H = 1.45;
const TEAM_HSL = { def: [215, 0.5, 0.3], off: [354, 0.8, 0.45] };   // replaced by the app's team colours on load
const figures = [];
let penguinProto = null, penguinImg = null, penguinMask = null;
const teamMats = {};
function teamMaterial(team) {
  if (teamMats[team]) return teamMats[team];
  const c = document.createElement('canvas'); c.width = c.height = 1024;
  const g = c.getContext('2d'); g.drawImage(penguinImg, 0, 0, 1024, 1024);
  const [th, ts, tl] = TEAM_HSL[team];
  const id = g.getImageData(0, 0, 1024, 1024), d = id.data;
  let M = null;
  if (penguinMask) { const mc = document.createElement('canvas'); mc.width = mc.height = 1024; const mg = mc.getContext('2d'); mg.drawImage(penguinMask, 0, 0, 1024, 1024); M = mg.getImageData(0, 0, 1024, 1024).data; }
  const hue = (p, q, t) => { t = (t + 1) % 1; return t < 1 / 6 ? p + (q - p) * 6 * t : t < 0.5 ? q : t < 2 / 3 ? p + (q - p) * (2 / 3 - t) * 6 : p; };
  for (let i = 0; i < d.length; i += 4) {
    const r = d[i] / 255, gg = d[i + 1] / 255, b = d[i + 2] / 255, mx = Math.max(r, gg, b), mn = Math.min(r, gg, b), l = (mx + mn) / 2, dl = mx - mn;
    const dome = M && M[i] > 128;                              // on the helmet dome even grey glints belong to the kit
    if (!dome && (dl < 0.03 || b !== mx)) continue;            // elsewhere only the navy kit is blue-dominant
    const sat = dl / (1 - Math.abs(2 * l - 1) || 1);
    const h = dome ? 220 : 60 * (((r - gg) / dl) + 4);
    if (!dome && (h < 190 || h > 285 || sat < 0.1 || l > 0.82 || (l > 0.5 && dl < 0.06))) continue;
    const mixK = dome ? 1 : l > 0.5 ? clamp((sat - 0.1) / 0.15, 0, 1) : 1;   // pale glints on the helmet shade toward the kit colour; near-whites stay white
    const L = clamp(l * (tl / 0.27), 0, 0.92), q = L < 0.5 ? L * (1 + ts) : L + ts - L * ts, pp = 2 * L - q;
    d[i] += (hue(pp, q, th / 360 + 1 / 3) * 255 - d[i]) * mixK; d[i + 1] += (hue(pp, q, th / 360) * 255 - d[i + 1]) * mixK; d[i + 2] += (hue(pp, q, th / 360 - 1 / 3) * 255 - d[i + 2]) * mixK;
  }
  g.putImageData(id, 0, 0);
  const tex = new THREE.CanvasTexture(c); tex.flipY = false; tex.anisotropy = 4;
  return (teamMats[team] = new THREE.MeshLambertMaterial({ map: tex, skinning: true }));
}
function dressFigure(f) {
  const u = f.userData;
  if (u.stand) { u.body.remove(u.stand); u.stand = null; }
  const m = THREE.SkeletonUtils.clone(penguinProto); m.scale.setScalar(PENGUIN_H); u.body.add(m);
  u.bones = {};
  m.traverse((o) => {
    if (o.isSkinnedMesh) { o.material = teamMaterial(u.team); o.castShadow = true; o.frustumCulled = false; }
    if (o.isBone && /^(wing|foot)[LR]$/.test(o.name)) u.bones[o.name] = { bone: o, rest: o.quaternion.clone() };
  });
}
function figure(team) {
  const g = new THREE.Group(), body = new THREE.Group(); g.add(body);
  const stand = new THREE.Mesh(new THREE.SphereGeometry(0.42, 14, 10), lambert(0x55606a));
  stand.scale.set(1, 1.6, 1); stand.position.y = 0.68; stand.castShadow = true; body.add(stand);   // shown until the model is ready
  g.userData = { body, stand, team, phase: Math.random() * 6, idle: Math.random() * 6, run: 0, runReq: false, spd: 7, yawGoal: null, lean: 0, leanNow: 0, twist: 0, twistNow: 0, label: null,
    bones: null, wing: [0, 0, 0, 0], wingReq: null, ready: false };
  scene.add(g); figures.push(g);
  if (penguinProto) dressFigure(g);
  return g;
}
(function loadPenguin() {
  if (!PENGUIN_GLB || !PENGUIN_TEX || !THREE.GLTFLoader) return;
  const bin = atob(PENGUIN_GLB), buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  const img = new Image(), mask = new Image();
  let waiting = PENGUIN_MASK ? 2 : 1;
  const go = () => { if (--waiting) return; new THREE.GLTFLoader().parse(buf.buffer, '', (gltf) => {
    penguinProto = gltf.scene; penguinImg = img; penguinMask = PENGUIN_MASK && mask.naturalWidth ? mask : null; figures.forEach(dressFigure);
  }, (e) => console.error('penguin model failed', e)); };
  img.onload = go; mask.onload = mask.onerror = go;
  img.src = PENGUIN_TEX; if (PENGUIN_MASK) mask.src = PENGUIN_MASK;
})();
// pose() only asks; animateFigures() eases every figure toward what was asked, once per frame.
function pose(f, running, dt, speedHint) { const u = f.userData; if (running) { u.runReq = true; u.spd = speedHint || 7; } }
// Wing pose for this frame: how far each wing lifts out to the side, and how far it swings forward (negative = back).
function wings(f, liftL, liftR, fwdL, fwdR) { f.userData.wingReq = [liftL, liftR, fwdL, fwdR]; }
const AX = new THREE.Vector3(1, 0, 0), AY = new THREE.Vector3(0, 1, 0), AZ = new THREE.Vector3(0, 0, 1), qA = new THREE.Quaternion(), qB = new THREE.Quaternion();
// The end of a wing in world space (bones run along their own +y; 0.22 is just short of the tip so things sit in the flipper).
const WING_TIP = new THREE.Vector3(0, 0.22, 0);
function wingTip(f, name, out) { const b = f.userData.bones && f.userData.bones[name]; return b ? b.bone.localToWorld(out.copy(WING_TIP)) : null; }
function rest(f) { const u = f.userData; u.run = 0; u.runReq = false; u.lean = u.leanNow = 0; u.twist = u.twistNow = 0; u.wingReq = null; u.ready = false; }
function animateFigures(dt) {
  if (dt <= 0) return;
  for (const f of figures) {
    const u = f.userData, b = u.body;
    u.run += ((u.runReq ? 1 : 0) - u.run) * (1 - Math.exp(-dt * 8));
    u.phase += dt * (5 + u.spd * 0.95) * u.run; u.idle += dt * 1.7;
    if (u.yawGoal != null) { const d = u.yawGoal - f.rotation.y; f.rotation.y += Math.atan2(Math.sin(d), Math.cos(d)) * (1 - Math.exp(-dt * 11)); }
    u.leanNow += (u.lean - u.leanNow) * (1 - Math.exp(-dt * 18));
    u.twistNow += (u.twist - u.twistNow) * (1 - Math.exp(-dt * 28));
    const w = Math.sin(u.phase);
    b.rotation.set(0.2 * u.run + u.leanNow, u.twistNow + w * 0.1 * u.run, w * 0.17 * u.run);
    b.position.y = Math.abs(w) * 0.07 * u.run;
    const br = Math.sin(u.idle) * 0.012 * (1 - u.run);
    b.scale.set(1 - br * 0.6, 1 + br, 1 - br * 0.6);
    // wings: an explicit pose if a step asked for one this frame, otherwise swing with the stride (or hold ready)
    const want = u.wingReq || (u.ready && u.run < 0.3 ? (u.batPose || [0.12, 0.12, 0.95, 0.95])
      : [0.05 + 0.3 * u.run + 0.03 * Math.sin(u.idle), 0.05 + 0.3 * u.run + 0.03 * Math.sin(u.idle), 0.8 * w * u.run, -0.8 * w * u.run]);
    const kw = 1 - Math.exp(-dt * 16);
    for (let i = 0; i < 4; i++) u.wing[i] += (want[i] - u.wing[i]) * kw;
    if (u.bones) {
      const B = u.bones, lift = (v) => clamp(v, -0.2, 0.95);       // lifting further stretches the side of the body
      B.wingL.bone.quaternion.copy(qA.setFromAxisAngle(AZ, lift(u.wing[0]))).multiply(qB.setFromAxisAngle(AX, -u.wing[2])).multiply(B.wingL.rest);
      B.wingR.bone.quaternion.copy(qA.setFromAxisAngle(AZ, -lift(u.wing[1]))).multiply(qB.setFromAxisAngle(AX, -u.wing[3])).multiply(B.wingR.rest);
      B.footL.bone.quaternion.copy(qA.setFromAxisAngle(AX, -0.55 * Math.max(0, w) * u.run)).multiply(B.footL.rest);
      B.footR.bone.quaternion.copy(qA.setFromAxisAngle(AX, -0.55 * Math.max(0, -w) * u.run)).multiply(B.footR.rest);
    }
    if (f === batter && batPivot.visible && u.bones) {           // the bat rides in the rear wing
      f.updateMatrixWorld(true);
      b.worldToLocal(wingTip(f, u.stance === 'L' ? 'wingL' : 'wingR', batPivot.position));
    }
    u.runReq = false; u.wingReq = null;
  }
}
function face(f, gx, gy, snap) {
  const dx = gx - f.position.x, dz = -gy - f.position.z; if (Math.hypot(dx, dz) <= 0.01) return;
  const u = f.userData, a = Math.atan2(dx, dz);
  if (snap || u.yawGoal == null) f.rotation.y = a;
  u.yawGoal = a;
}
function setYaw(f, a) { f.rotation.y = a; f.userData.yawGoal = a; }
function place(f, gx, gy) {
  const dm = Math.hypot(gx, gy - 18.44);
  f.position.set(gx, dm < 0.6 ? 0.25 : dm < 2.74 ? 0.25 * (2.74 - dm) / 2.14 : 0, -gy);
}

