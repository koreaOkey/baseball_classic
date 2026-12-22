#!/usr/bin/env python3
"""앱에 넣을 단일 파일 dist/replay.html을 만든다. 바깥 네트워크를 쓰지 않는다."""
import base64, pathlib
R = pathlib.Path(__file__).resolve().parent
t = lambda p: (R / p).read_text()
b = lambda p: base64.b64encode((R / p).read_bytes()).decode()
libs = '\n;'.join(t(p) for p in ('vendor/three.min.js', 'vendor/GLTFLoader.js', 'vendor/SkeletonUtils.js', 'src/engine.js'))
html = t('src/page.html')
for k, v in {'/*__LIBS__*/': libs, '/*__GLB__*/': b('assets/penguin_rigged.glb'), '/*__TEX__*/': 'data:image/jpeg;base64,' + b('assets/penguin.jpg'),
             '/*__MASK__*/': 'data:image/jpeg;base64,' + b('assets/penguin_mask.jpg'), '/*__PLAYER__*/': t('src/player.js').replace('/*__SCENE__*/', t('src/scene.js'))}.items():
    assert html.count(k) == 1, k
    assert '</script' not in v, k
    html = html.replace(k, v)
(R / 'dist').mkdir(exist_ok=True)
(R / 'dist/replay.html').write_text(html)
print('dist/replay.html', len(html.encode()) // 1024, 'KB')
