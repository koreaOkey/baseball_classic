#!/usr/bin/env python3
"""실시간 흐름 시험: 경기 원본을 문장 한 줄씩 늘려 가며 실제 크롤러 → 백엔드 → 앱 실시간 방송 → 리플레이 입력까지 돌린다.
usage: live_flow.py <data/mock_baseball/20260401WOSK02026 폴더>   (임시 SQLite만 쓰고 외부로 보내지 않는다)"""
import copy, glob, json, os, pathlib, subprocess, sys, tempfile
R = pathlib.Path(__file__).resolve().parents[2]; SRC = pathlib.Path(sys.argv[1]); tmp = tempfile.mkdtemp()
for k in [k for k in os.environ if k.startswith('BASEHAPTIC_')]: del os.environ[k]
os.environ.update(BASEHAPTIC_DATABASE_URL=f'sqlite+pysqlite:///{tmp}/t.db', BASEHAPTIC_CRAWLER_API_KEY='k', BASEHAPTIC_SUPABASE_JWT_SECRET='x' * 48)
sys.path[:0] = [str(R / 'backend/api'), str(R / 'crawler')]; os.chdir(tmp)
from fastapi.testclient import TestClient
from app import main
import backend_sender as bs
sent = []
async def spy(game_id, message, *a, **k): sent.append(message)
async def nop(*a, **k): return None
main._broadcast_live_message = spy
for n in ('_dispatch_live_activity_update', '_send_push_for_game_events', '_send_game_start_notification'): setattr(main, n, nop)
unwrap = lambda d: d.get('result', d)
game = unwrap(json.loads((SRC / 'game.json').read_text())); game = dict(game.get('game', game), statusCode='STARTED')
app, steps, early = {}, 0, 0
G = '20260401WOSK02026'
with TestClient(main.app) as c:
    def push(inn, relay):
        n = len(sent); r = c.post(f'/internal/crawler/games/{G}/snapshot', headers={'X-API-Key': 'k'}, json=bs.build_snapshot_payload(game, {inn: relay})); assert r.status_code == 200, r.text[:400]
        new = [e for m in sent[n:] if m['type'] == 'events' for e in m['payload']['items']]
        for e in new: app[e['cursor']] = e
        return new
    for f in sorted(glob.glob(str(SRC / 'relay_inning_*.json'))):
        full = unwrap(json.loads(open(f).read())); full = full.get('textRelayData', full); inn = int(f[-6]); grow = dict(full, textRelays=[])
        for rel in sorted(full['textRelays'], key=lambda r: r['no']):
            part = dict(rel, textOptions=[]); grow['textRelays'].append(part)
            for o in sorted(rel['textOptions'], key=lambda o: o['seqno']): part['textOptions'].append(o); push(inn, grow); steps += 1
    live = list(app.values())
    # 네이버가 문장을 고친 경우
    rel = next(r for r in full['textRelays'] if any('1루타' in o['text'] for o in r['textOptions'])); o = next(o for o in rel['textOptions'] if '1루타' in o['text'])
    before = o['text']; o['text'] = before.replace('1루타', '2루타'); got = push(9, full)
    after = c.get(f'/games/{G}/events?inningNumber=9&limit=200').json()['items']
    print('문장 정정: 실시간 방송', any('2루타' in e['description'] and e['description'] == o['text'] for e in got), '· 다시 조회', any(e['description'] == o['text'] for e in after))
js = '''const E=require(process.argv[1]+"/src/engine.js"),want=require(process.argv[1]+"/test/plays.js"),A=require("assert");
const ev=JSON.parse(require("fs").readFileSync(0)),g={};ev.forEach(e=>e.atBatId&&(g[e.atBatId]=g[e.atBatId]||[]).push(e));let ok=0,late=0;
for(const w of want){const es=g[w.eventId.slice(0,6)];const i=es&&E.fromAtBat(es,{gameId:w.gameId});if(!E.buildPlay(w)){A.equal(i,null);continue}
A.ok(i,w.text);for(const k of ["eventId","inning","text","homeScoreAfter","awayScoreAfter"])A.equal(i[k],w[k],w.text+" "+k);A.deepEqual(i.runners,w.runners);A.deepEqual(E.buildPlay(i),E.buildPlay(w));ok++;if(w.runners.length)late++}
console.log("실시간 이벤트로 만든 리플레이 "+ok+"개가 원본과 같음 (그중 주자 문장이 뒤따르는 타구 "+late+"개)")'''
p = subprocess.run(['node', '-e', js, str(R / 'replay')], input=json.dumps(live), capture_output=True, text=True); print(p.stdout or p.stderr[-1500:]); print('수집', steps, '회 · 앱이 받은 이벤트', len(live)); sys.exit(p.returncode)
