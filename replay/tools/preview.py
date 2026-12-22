#!/usr/bin/env python3
"""시험 경기의 타구를 골라 보는 미리보기: preview.py <출력.html>"""
import json, pathlib, subprocess, sys
R = pathlib.Path(__file__).resolve().parent.parent
js = 'const E=require("./src/engine.js");console.log(JSON.stringify(require("./test/plays.js").filter(p=>E.buildPlay(p))))'
plays = json.loads(subprocess.check_output(['node', '-e', js], cwd=R))
plays.append(dict(gameId='20260920WOSK02026', eventId='hr', inning='3회말', text='최지훈 : 우익수 뒤 홈런 (홈런거리:115M)', runners=[], pitch=dict(stuff='스위퍼', kmh=127), homeScoreAfter=3, awayScoreAfter=4))
for p in plays: p.update(homeName='SSG', awayName='키움', homeColor='#CE0E2D', awayColor='#820024')
ui = '''<style>@media(min-width:760px){body{width:430px;margin:0 auto;height:min(100%,900px)}}#pick{font:inherit;font-size:16px;width:100%;min-height:44px;margin-top:12px;background:#1b241f;color:#f3f5f2;border:1px solid #38453d;border-radius:8px;padding:0 10px}</style>
<script>(function(){const P=PLAYS,s=document.createElement('select');s.id='pick';s.setAttribute('aria-label','타구 고르기');P.forEach((p,i)=>s.add(new Option(p.inning+' '+p.text,i)));document.querySelector('footer').append(s);
const go=()=>YagubomReplay.load(P[s.value]);s.onchange=go;s.value=P.length-1;(function w(){YagubomReplay._ready()?go():setTimeout(w,40)})();window.PREVIEW=P;})();</script>'''.replace('PLAYS', json.dumps(plays, ensure_ascii=False))
pathlib.Path(sys.argv[1]).write_text((R / 'dist/replay.html').read_text().replace('</html>', ui + '</html>'))
