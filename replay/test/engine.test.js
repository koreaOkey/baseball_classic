const test = require('node:test'), assert = require('node:assert');
const E = require('../src/engine.js'), plays = require('./plays.js');
const built = plays.map((i) => [i, E.buildPlay(i)]);
const extra = ['김도영 : 좌중간 홈런 (홈런거리:125M)', '최지훈 : 우익수 뒤 홈런 (홈런거리:115M)', '가 : 중견수 희생플라이 아웃', '가 : 투수 희생번트 아웃 (투수->1루수 송구아웃)', '가 : 우중간 3루타', '가 : 3루수 번트안타']
  .map((text, k) => { const i = { gameId: 'x', eventId: 'e' + k, text, runners: k === 2 ? ['3루주자 나 : 홈인'] : [] }; return [i, E.buildPlay(i)]; });
const all = built.concat(extra);

test('타구맞음·낫아웃만 빼고 모두 해석한다', () => assert.deepEqual(built.filter(([, p]) => !p).map(([i]) => i.text), ['김건희 : 포수 스트라이크 낫 아웃 (포수 태그아웃)', '정준재 : 타구맞음 아웃']));
test('타구가 아닌 문장은 거절한다', () => ['가 : 삼진 아웃', '가 : 볼넷', '김건희 : 포수 스트라이크 낫 아웃 (포수 태그아웃)', '3번타자 최정', ''].forEach((t) => assert.equal(E.buildPlay({ text: t }), null, t)));
for (const [i, p] of all) if (p) test(i.eventId + ' ' + i.text, () => {
  assert.deepEqual(E.buildPlay(i), p, '같은 입력 = 같은 결과');
  assert.ok(E.inZone(p.zone, p.landing), '낙구 지점이 기록 구역 안');
  for (const b of p.ball) assert.ok(b.every(Number.isFinite) && b[3] > -0.05, '공 높이 ' + b);
  for (let k = 1; k < p.ball.length; k++) { const a = p.ball[k - 1], b = p.ball[k]; assert.ok(b[0] >= a[0]); assert.ok(Math.hypot(b[1] - a[1], b[2] - a[2]) / Math.max(b[0] - a[0], 1e-3) < 62, '공이 너무 빠름'); }
  for (const [n, K] of Object.entries(p.moves)) for (let k = 1; k < K.length; k++) {
    const dt = K[k][0] - K[k - 1][0], d = Math.hypot(K[k][1] - K[k - 1][1], K[k][2] - K[k - 1][2]);
    assert.ok(dt >= 0, n + '번 시간 역행'); if (d > 0.3) assert.ok(d / dt < 9.5, n + '번 수비수 ' + (d / dt).toFixed(1) + 'm/s');
  }
  p.throws.forEach((t, k) => { assert.ok(t.t0 >= p.tPick, '잡기 전 송구'); if (k) assert.ok(t.t0 >= p.throws[k - 1].t1); });
  assert.equal(p.outs.length, p.runs.filter((r) => r.out).length, '아웃 수');
  p.runs.filter((r) => r.out && !(r.batter && p.caught)).forEach((r) => { assert.ok(r.outAt <= r.arrive, '아웃 주자가 먼저 도착'); assert.ok(r.arrive - r.start < 9, r.name + ' 아웃까지 ' + (r.arrive - r.start).toFixed(1)); });
  p.runs.filter((r) => !r.out).forEach((r) => p.throws.filter((t) => { const b = E.BASES[r.to]; return b[0] === t.to[0] && b[1] === t.to[1] && t === p.throws[p.throws.length - 1] && !p.outs.length; }).forEach((t) => assert.ok(t.t1 > r.arrive, '세이프 주자보다 공이 빠름')));
  assert.ok(p.end < 16, '길이 ' + p.end);
});
test('기록에 적힌 송구 순서를 그대로 따른다', () => {
  const p = built.find(([i]) => /추재현 : 유격수 병살타/.test(i.text))[1];
  assert.deepEqual(p.throws.map((t) => [t.by, t.target]), [[6, 4], [4, 3]]); assert.equal(p.outs.length, 2);
});
test('득점 수가 기록과 같다', () => { const p = built.find(([i]) => /이주형 : 좌중간 2루타/.test(i.text))[1]; assert.equal(p.scores.length, 2); });
