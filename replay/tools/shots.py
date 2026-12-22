#!/usr/bin/env python3
"""폰 크기 정지 화면을 찍어 한 장으로 모은다: shots.py <출력폴더> "<문장 일부>|<live/sky>|<초>" ..."""
import json, pathlib, subprocess, sys, concurrent.futures as cf
R = pathlib.Path(__file__).resolve().parent.parent; out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
plays = json.loads(subprocess.check_output(['node', '-e', 'console.log(JSON.stringify(require("./test/plays.js")))'], cwd=R))
plays.append(dict(gameId='x', eventId='hr', inning='3회말', text='최지훈 : 우익수 뒤 홈런 (홈런거리:115M)', runners=['2루주자 가나다 : 홈인'], pitch=dict(stuff='스위퍼', kmh=127), homeScoreAfter=3, awayScoreAfter=4))
def shot(k, spec):
    q, ph, t = spec.split('|'); p = next(x for x in plays if q in x['text'])
    p = dict(p, homeName='SSG', awayName='키움', homeColor='#CE0E2D', awayColor='#820024')
    h = '<script>(function go(){const R=window.YagubomReplay;if(!R||!R._ready())return setTimeout(go,40);document.title="ok:"+R.load(%s);R._seek("%s",%s);})();addEventListener("error",e=>document.body.append("ERR "+e.message))</script>' % (json.dumps(p, ensure_ascii=False), ph, t)
    f = out / f'{k}.html'; f.write_text((R / 'dist/replay.html').read_text().replace('</html>', h + '</html>'))
    subprocess.run(['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '--headless=new', '--enable-unsafe-swiftshader', '--hide-scrollbars', f'--user-data-dir={out}/prof{k}', '--window-size=500,860', '--virtual-time-budget=20000', f'--screenshot={out}/{k:02d}.png', f'file://{f}'], capture_output=True, timeout=150)
with cf.ThreadPoolExecutor(4) as ex: list(ex.map(lambda a: shot(*a), enumerate(sys.argv[2:])))
n = len(sys.argv) - 2
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-start_number', '0', '-i', f'{out}/%02d.png', '-vf', f'scale=430:-1,tile=4x{(n + 3) // 4}', '-frames:v', '1', f'{out}/sheet.jpg'], check=True)
print(out / 'sheet.jpg')
