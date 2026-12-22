/* 야구봄 타구 리플레이 엔진.
   중계 문장("좌익수 앞 1루타") → 기록 구역 + 추정 타구 + 송구·주루 시간표.
   화면과 무관한 순수 함수이고, 같은 입력은 언제나 같은 결과를 낸다.
   좌표(m): x = 1루·우익수 쪽, y = 중견수 쪽, h = 높이, 홈 = (0,0). 시간(s): 0 = 타격 순간. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.ReplayEngine = factory();
})(typeof self !== 'undefined' ? self : this, function () {
'use strict';
const DEG = Math.PI / 180, G = 9.81, BASE_LEN = 27.43;
const POS = ['투수', '포수', '1루수', '2루수', '3루수', '유격수', '좌익수', '중견수', '우익수'];
const NUM = Object.fromEntries(POS.map((p, i) => [p, i + 1]));
const POLAR = { 1: [18.4, 0], 2: [1.3, 180], 3: [31, 39], 4: [46, 16], 5: [32, -38], 6: [46, -16], 7: [82, -27], 8: [93, 0], 9: [82, 27] };
const GAP = { '좌중간': [88, -13.5], '우중간': [88, 13.5] };
const BASES = { 0: [0, 0], 1: [19.4, 19.4], 2: [0, 38.8], 3: [-19.4, 19.4], 4: [0, 0] };
const NATURAL_BASE = { 1: 1, 2: 4, 3: 1, 4: 2, 5: 3, 6: 2, 7: 2, 8: 2, 9: 2 };
const PARK = { fence: [[-45, 97], [-22.5, 113], [0, 121], [22.5, 113], [45, 97]], fenceH: 2.8, standSlope: 0.45 };

const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const xy = (d, a) => [d * Math.sin(a * DEG), d * Math.cos(a * DEG)];
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const polar = (p) => [Math.hypot(p[0], p[1]), Math.atan2(p[0], p[1]) / DEG];

function fenceDist(a) {
  a = clamp(a, -45, 45);
  const P = PARK.fence;
  for (let i = 0; i < P.length - 1; i++) if (a <= P[i + 1][0]) {
    let u = (a - P[i][0]) / (P[i + 1][0] - P[i][0]); u = u * u * (3 - 2 * u);
    return P[i][1] + (P[i + 1][1] - P[i][1]) * u;
  }
  return P[P.length - 1][1];
}
const standHeight = (d, a) => { const f = fenceDist(a); return d > f ? PARK.fenceH + (d - f) * PARK.standSlope : 0; };

function rng(key) {                                   // FNV-1a → mulberry32
  let h = 2166136261;
  for (const c of String(key)) { h ^= c.codePointAt(0); h = Math.imul(h, 16777619); }
  return () => { h = (h + 0x6d2b79f5) | 0; let t = Math.imul(h ^ (h >>> 15), 1 | h); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

/* ---------- 문장 해석 ---------- */
const PLAY = new RegExp('^(' + POS.concat(Object.keys(GAP)).join('|') + ')(?: ((?:왼쪽|오른쪽)(?: 앞| 뒤)?|앞|뒤))? ' +
  '(땅볼|희생플라이|파울플라이|플라이|라인드라이브|병살타|희생번트|번트안타|번트|내야안타|1루타|2루타|3루타|홈런)(.*)$');
const chainOf = (s) => { const m = /\(([^()]*?)(?:아웃)\)/.exec(s); return m ? m[1].split('->').map((p) => NUM[p.trim().split(' ')[0]]).filter(Boolean) : []; };
const baseOf = (s) => { const m = /(\d)루 터치/.exec(s); return m ? +m[1] : /홈 터치/.test(s) ? 4 : null; };

function parsePlay(text) {
  const i = text.indexOf(' : ');
  const name = i < 0 ? '' : text.slice(0, i).trim(), desc = (i < 0 ? text : text.slice(i + 3)).trim();
  const m = PLAY.exec(desc);
  if (!m) return null;
  const [, where, mod = '', kind, rest] = m;
  const hr = /홈런거리:\s*(\d+)/.exec(rest);
  const hit = { '1루타': 1, '2루타': 2, '3루타': 3, '내야안타': 1, '번트안타': 1 }[kind] || 0;
  const flight = kind === '홈런' ? 'homer' : /플라이/.test(kind) ? 'fly' : kind === '라인드라이브' ? 'line'
    : hit && !/안타/.test(kind) ? 'hit' : /번트/.test(kind) ? 'bunt' : 'ground';
  const error = /실책/.test(rest);
  return { name, desc, where, mod, kind, flight, hit, foul: kind === '파울플라이', error,
    homer: kind === '홈런', out: !hit && kind !== '홈런' && !/출루/.test(rest), hrM: hr ? +hr[1] : null,
    pos: NUM[where] || null, chain: error ? [] : chainOf(rest), chainBase: baseOf(rest) };
}
function parseRunner(text) {
  const m = /^(\d)루주자 (.+?) : (.*)$/.exec(text.trim());
  if (!m) return null;
  const rest = m[3], out = /아웃/.test(rest), to = /홈인/.test(rest) ? 4 : +(/(\d)루까지/.exec(rest) || [])[1] || null;
  const base = baseOf(rest);
  return { from: +m[1], name: m[2].trim(), out, to: out ? base || Math.min(+m[1] + 1, 4) : to, chain: out ? chainOf(rest) : [], chainBase: base };
}

/* ---------- 기록이 말하는 범위 ---------- */
function zoneOf(p) {
  const name = p.where + (p.mod ? ' ' + p.mod : '');
  const half = p.pos ? (p.pos >= 7 ? 13.5 : 10) : 7;
  const [d, a] = p.pos ? POLAR[p.pos] : GAP[p.where];
  const sect = (d0, d1, c = a, h = half) => ({ d0, d1, a0: c - h, a1: c + h, name });
  if (p.homer) { const f = fenceDist(a); const m = p.hrM || Math.round(f + 8); return Object.assign(sect(m - 1.2, m + 1.2, a, 13.5), { name: name + (p.hrM ? ' ' + p.hrM + 'm' : '') }); }
  if (p.foul) {
    if (p.pos === 2 || p.pos === 1) return { d0: 3, d1: 14, a0: 125, a1: 235, name: '포수 뒤 파울지역' };
    const s = a < 0 ? -1 : 1, near = p.pos >= 7 ? 62 : 20, far = p.pos >= 7 ? 86 : 40, w = p.pos >= 7 ? 9 : 20;
    return { d0: near, d1: far, a0: s < 0 ? -45.5 - w : 45.5, a1: s < 0 ? -45.5 : 45.5 + w, name: p.where + ' 쪽 파울지역' };
  }
  if (p.pos === 2) return sect(0.8, 9, 0, 40);
  if (p.pos === 1) return sect(8, p.flight === 'fly' ? 26 : 19, 0, 14);
  if (p.pos && p.pos < 7) {
    if (/뒤/.test(p.mod)) return sect(d + 3, d + 20);
    if (p.hit && p.flight === 'hit') return sect(d - 4, d + 22);
    if (/앞/.test(p.mod)) return sect(d - 16, d + 2);
    return sect(d - 10, d + (p.flight === 'fly' ? 16 : 7));
  }
  if (/앞/.test(p.mod)) return sect(50, d - 4);
  if (/뒤/.test(p.mod)) return sect(d + 3, fenceDist(a) - 1);
  return sect(p.hit ? 54 : d - 18, fenceDist(a) - 1);
}
const inZone = (z, p) => { let [d, a] = polar(p); if (z.a1 > 180 && a < 0) a += 360; return d >= z.d0 - 0.01 && d <= z.d1 + 0.01 && a >= z.a0 - 0.01 && a <= z.a1 + 0.01; };

/* ---------- 공 경로 ---------- */
function arc(from, to, t0, T, h0, h1) {               // 도착점과 시간을 먼저 정하고 그 사이를 잇는다
  const out = [], n = Math.max(2, Math.ceil(T * 60)), vz = (h1 - h0) / T + G * T / 2;
  for (let k = 0; k <= n; k++) { const t = T * k / n, u = k / n, e = u * (1.18 - 0.18 * u); out.push([t0 + t, from[0] + (to[0] - from[0]) * e, from[1] + (to[1] - from[1]) * e, h0 + vz * t - G * t * t / 2]); }
  return out;
}
function roll(from, to, t0, T, hop) {                 // 바운드가 잦아들며 굴러간다
  const out = [], n = Math.max(2, Math.ceil(T * 60)), hops = [0.34, 0.6, 0.78, 0.9, 1];
  for (let k = 0; k <= n; k++) {
    const u = k / n, e = u * (1.35 - 0.35 * u); let a = 0, i = 0;
    while (i < hops.length - 1 && u > hops[i]) { a = hops[i]; i++; }
    const w = (u - a) / (hops[i] - a), h = 0.06 + 4 * hop * Math.pow(0.42, i) * w * (1 - w);
    out.push([t0 + T * u, from[0] + (to[0] - from[0]) * e, from[1] + (to[1] - from[1]) * e, h]);
  }
  return out;
}
const home = (n) => xy(...POLAR[n]);

/* ---------- 한 플레이 ---------- */
function buildPlay(input) {
  const p = parsePlay(input.text || '');
  if (!p) return null;
  const R = rng((input.gameId || '') + '/' + (input.eventId || input.text)), pick = (a, b) => a + (b - a) * R();
  const zone = zoneOf(p), plate = [0, 0.45], H0 = p.flight === 'bunt' ? 0.6 : 0.85;
  const runnersIn = (input.runners || []).map(parseRunner).filter(Boolean);
  // 처리한 야수
  let fielder = p.chain[0] || p.pos;
  if (!p.pos) fielder = R() < 0.5 ? 8 : p.where === '좌중간' ? 7 : 9;
  else if (p.flight === 'hit' && p.pos < 7) fielder = { 1: 8, 2: 8, 3: 9, 4: 9, 5: 7, 6: 7 }[p.pos];
  const start = home(fielder);

  // 떨어진 곳(추정)과 잡은 곳
  const spot = (fd0, fd1, spread) => { const mid = (zone.a0 + zone.a1) / 2, h = (zone.a1 - zone.a0) / 2; const d = zone.d0 + (zone.d1 - zone.d0) * pick(fd0, fd1); return xy(d, mid + h * pick(-spread, spread)); };
  let ball, landing, pickup, tPick, tLand;
  const reach = (from, to, v) => 0.35 + dist(from, to) / v;
  if (p.homer) {
    landing = spot(0.5, 0.5, 0.8); const [d, a] = polar(landing);
    tLand = pick(4.6, 5.2); ball = arc(plate, landing, 0, tLand, H0, standHeight(d, a) + 0.3); pickup = null; tPick = null;
  } else if (p.flight === 'fly') {
    const deep = polar(start)[0] > 60;
    landing = p.foul ? spot(0.3, 0.7, 0.5) : (() => { const q = spot(0.25, 0.75, 0.75); const k = Math.min(1, (deep ? 20 : 11) / Math.max(dist(q, start), 0.1)); return [start[0] + (q[0] - start[0]) * k, start[1] + (q[1] - start[1]) * k]; })();
    if (!inZone(zone, landing)) landing = spot(0.45, 0.55, 0.2);
    tLand = Math.max(deep ? pick(4.0, 5.0) : pick(3.4, 4.4), reach(start, landing, 6.8));
    ball = arc(plate, landing, 0, tLand, H0, 1.2); pickup = landing; tPick = tLand;
  } else if (p.flight === 'line') {
    landing = spot(0.45, 0.75, 0.35); tLand = Math.max(dist(plate, landing) / 38, reach(start, landing, 7) - 0.1);
    ball = arc(plate, landing, 0, tLand, H0, 1.1); pickup = landing; tPick = tLand;
  } else if (p.flight === 'hit') {
    const inf = p.pos && p.pos < 7;
    landing = p.hit === 1 ? spot(0.15, inf ? 0.8 : /앞/.test(p.mod) ? 0.75 : 0.4, 0.75) : /앞/.test(p.mod) ? spot(0.55, 0.95, 0.85) : spot(0.4, 0.8, 0.85);
    const [d, a] = polar(landing);
    tLand = p.hit === 1 ? pick(0.024, 0.030) * d + (inf ? 1.1 : 0) : pick(0.034, 0.042) * d;
    const wall = fenceDist(a) - 2, stop = Math.max(d + 0.5, Math.min(wall, d + (p.hit === 1 ? pick(8, 16) : p.hit === 2 ? pick(18, 30) : pick(24, 40))));
    pickup = xy(stop, a);
    tPick = Math.max(tLand + (stop - d) / 11, reach(start, pickup, 7.2));
    ball = arc(plate, landing, 0, tLand, H0, 0.06).concat(roll(landing, pickup, tLand, tPick - tLand, 1.1).slice(1));
  } else {
    landing = pickup = spot(p.flight === 'bunt' ? 0.1 : 0.35, p.flight === 'bunt' ? 0.45 : 0.8, 0.7);
    if (p.pos === 2) landing = pickup = spot(0.3, 0.7, 0.5);
    const d = dist(plate, pickup);
    tPick = Math.max(p.kind === '내야안타' ? d / 9 + 0.9 : d < 24 ? d / 16 + 0.4 : d / 27, reach(start, pickup, 6.5)); tLand = tPick;
    ball = roll([plate[0], plate[1]], pickup, 0, tPick, d < 24 ? 0.5 : 0.9); ball[0][3] = H0;
  }

  // 주자: 타자 + 문장에 나온 주자. 같은 이름의 뒤 이동은 이어 붙인다
  const runs = [{ name: p.name || input.batter || '', batter: true, from: 0, to: p.homer ? 4 : p.hit || 1, out: p.out }];
  runnersIn.forEach((r) => {
    if (r.to == null) return;
    const prev = runs.find((x) => x.name === r.name && !x.out && x.to === r.from);
    if (prev) { prev.to = r.to; prev.out = r.out; } else runs.push({ name: r.name, from: r.from, to: r.to, out: r.out });
  });
  const caught = p.flight === 'fly' && p.out || p.flight === 'line' && p.out;
  runs.forEach((r) => {
    r.start = r.batter ? 0.3 : caught && !r.out ? tPick + 0.1 : 0.2;
    r.speed = p.homer ? 6.4 : r.batter ? 7.0 : 7.4;
    r.lead = r.batter ? 0 : caught ? 0 : 3.2;
    r.arrive = r.start + 0.4 + ((r.to - r.from) * BASE_LEN - r.lead) / r.speed;
  });

  // 송구: 기록에 적힌 순서가 있으면 그대로, 안타면 앞선 주자 쪽 베이스로
  const throws = [], moves = {}, outs = [];
  const go = (n, pt, t) => (moves[n] = moves[n] || [[0, ...home(n)]]).push([t, ...pt]);
  let holdAt = pickup;
  if (pickup) { const from = home(fielder); if (dist(from, pickup) > 0.5) { go(fielder, from, 0.3); go(fielder, pickup, tPick); } }
  else { const [, a] = polar(landing); const w = a < -9 ? 7 : a > 9 ? 9 : 8; go(w, home(w), 0.4); const wp = xy(fenceDist(a) - 2.5, a); go(w, wp, Math.max(3.6, 0.4 + dist(home(w), wp) / 7)); }
  const touch = (base, t) => {                        // 공이 베이스에 닿은 순간 거기로 뛰던 아웃 주자
    const r = runs.find((x) => x.out && x.outAt == null && x.to === base && (!x.batter || !caught));
    if (r) { r.outAt = t; outs.push({ t, name: r.name }); }
  };
  if (caught) { runs[0].outAt = tPick; outs.push({ t: tPick, name: runs[0].name }); }
  const runnerOut = runnersIn.filter((r) => r.out).sort((a, b) => b.chain.length - a.chain.length)[0];
  let chain = p.chain, lastBase = p.chainBase, lead = null;
  if (runnerOut && runnerOut.chain.length > chain.length) { if (chain.length === 1) lead = lastBase || 1; chain = runnerOut.chain; lastBase = runnerOut.chainBase; }
  if (pickup && chain.length) {
    let t = tPick, at = pickup, who = fielder;
    const walkTo = (base) => { const b = BASES[base], T = Math.max(dist(at, b) / 6.2, 0.15); go(who, at, t + 0.1); t += 0.1 + T; go(who, b, t); at = b; touch(base, t); };
    if (lead) walkTo(lead);
    if (chain.length === 1) { if (!lead && !caught) walkTo(lastBase || 1); }
    chain.slice(1).forEach((n, i, all) => {
      const last = i === all.length - 1, base = last && lastBase || (last && p.out && !runnerOut ? 1 : NATURAL_BASE[n]);
      const b = BASES[base], from = moves[n] ? moves[n][moves[n].length - 1] : [0.25, ...home(n)];
      const T = Math.max(dist(at, b) / 32, 0.25), t1 = Math.max(t + 0.55 + T, n === who ? 0 : from[0] + dist(from.slice(1), b) / 7), t0 = t1 - T;   // 받을 사람이 베이스에 닿을 때 던진다
      if (n !== who) { if (!moves[n]) go(n, home(n), 0.25); go(n, b, t1); }
      throws.push({ t0, t1, from: at, to: b, by: who, target: n });
      t = t1; at = b; who = n; touch(base, t);
    });
    holdAt = at;
  } else if (pickup && !caught && !p.out) {
    const score = runs.find((r) => !r.batter && r.to === 4), base = p.flight !== 'hit' ? 1 : score && p.hit === 1 ? 4 : Math.max(2, p.hit);
    const n = base === 1 ? (fielder === 3 ? 1 : 3) : base === 4 ? 2 : base === 3 ? 5 : pickup[0] < 0 ? 4 : 6;
    const due = Math.max(...runs.filter((r) => (r.to % 4) === (base % 4)).map((r) => r.arrive), 0);
    const T = dist(pickup, BASES[base]) / 30, t1 = Math.max(tPick + 0.6 + T, due + 0.25), t0 = t1 - T;   // 세이프였으니 공이 늦다
    go(n, home(n), 0.4); go(n, BASES[base], Math.max(2.4, Math.min(t1 - 0.2, 3.4)));
    throws.push({ t0, t1, from: pickup, to: BASES[base], by: fielder, target: n }); holdAt = BASES[base];
  } else if (caught && pickup) {
    const tag = runs.find((r) => !r.batter && !r.out), base = tag ? tag.to : 2, n = base === 4 ? 2 : base === 3 ? 5 : base === 1 ? 3 : pickup[0] < 0 ? 4 : 6;
    if (fielder >= 7 && !p.foul || tag) { const T = dist(pickup, BASES[base]) / 30, t1 = Math.max(tPick + 0.7 + T, tag ? tag.arrive + 0.2 : 0); if (n !== fielder) { go(n, home(n), 0.6); go(n, BASES[base], t1 - 0.2); throws.push({ t0: t1 - T, t1, from: pickup, to: BASES[base], by: fielder, target: n }); holdAt = BASES[base]; } }
  }
  runs.forEach((r) => {
    if (!r.out) return;
    if (r.outAt == null) { r.outAt = Math.max(tPick || 0, r.arrive - 0.3); outs.push({ t: r.outAt, name: r.name }); }
    if (!(r.batter && caught) && r.arrive < r.outAt + 0.12) r.arrive = r.outAt + 0.12;   // 아웃이었으니 공이 빨랐다
  });
  outs.sort((a, b) => a.t - b.t);
  const scores = runs.filter((r) => r.to === 4 && !r.out).map((r) => ({ t: r.arrive, name: r.name })).sort((a, b) => a.t - b.t);
  const end = Math.max(ball[ball.length - 1][0], ...throws.map((x) => x.t1), ...outs.map((x) => x.t), ...(p.homer ? [9] : runs.map((r) => r.out ? 0 : r.arrive)));
  return { parsed: p, zone, fielder, landing, tLand, pickup, tPick, ball, throws, moves, runs, outs, scores, holdAt, caught, end: end + 0.8 };
}

const lerpKeys = (K, t) => {
  if (t <= K[0][0]) return K[0].slice(1);
  for (let i = 1; i < K.length; i++) if (t < K[i][0]) { const u = (t - K[i - 1][0]) / (K[i][0] - K[i - 1][0] || 1); return K[i].slice(1).map((v, j) => K[i - 1][j + 1] + (v - K[i - 1][j + 1]) * u); }
  return K[K.length - 1].slice(1);
};
function runnerAt(r, t) {
  const total = (r.to - r.from) * BASE_LEN, u = clamp((t - r.start) / Math.max(r.arrive - r.start, 0.1), 0, 1);
  let d = r.lead + (total - r.lead) * u; const cut = r.out && r.outAt != null && t > r.outAt; if (cut) d = Math.min(d, r.lead + (total - r.lead) * clamp((r.outAt - r.start) / Math.max(r.arrive - r.start, 0.1), 0, 1));
  const i = Math.min(Math.floor(d / BASE_LEN), r.to - r.from - 1), a = BASES[r.from + i], b = BASES[r.from + i + 1], w = d / BASE_LEN - i;
  return { x: a[0] + (b[0] - a[0]) * w, y: a[1] + (b[1] - a[1]) * w, next: b, moving: u > 0 && u < 1 && !cut };
}
/* 앱이 받은 한 타석의 이벤트(GameEventOut 모양) → 리플레이 입력. 아직 타구가 없으면 null */
function fromAtBat(events, meta) {
  const E = events.slice().sort((a, b) => a.seqno - b.seqno), i = E.findIndex((e) => parsePlay(e.description || ''));
  if (i < 0) return null;
  const hit = E[i], pitch = E.slice(0, i).reverse().find((e) => e.pitchSpeed || e.pitchStuff), last = E[E.length - 1];
  return Object.assign({ eventId: hit.id, inning: hit.inning, text: hit.description,
    runners: E.slice(i + 1).map((e) => e.description).filter((d) => parseRunner(d || '')),   // 타구보다 뒤에 나온 주자 이동만
    pitch: pitch ? { stuff: pitch.pitchStuff, kmh: pitch.pitchSpeed } : null, homeScoreAfter: last.homeScoreAfter, awayScoreAfter: last.awayScoreAfter }, meta);
}
return { fromAtBat, parsePlay, parseRunner, zoneOf, inZone, buildPlay, lerpKeys, runnerAt, fenceDist, standHeight, home, POLAR, BASES, PARK, POS };
});
