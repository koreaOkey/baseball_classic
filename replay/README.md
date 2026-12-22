# 타구 리플레이

중계 문장 하나로 타구를 3D로 재생한다. 명세는 `openspec/changes/add-hit-replay/`.

- `src/engine.js`: 문장 해석과 시간표(화면 없음) · `src/player.js`, `src/scene.js`, `src/page.html`: 재생 화면
- 시험 `node --test test/engine.test.js` · 빌드 `python3 build.py` → `dist/replay.html`
- 미리보기 `python3 tools/preview.py 출력.html` · 정지 화면 `python3 tools/shots.py`
- `vendor/`는 three.js r128(MIT), `assets/`는 야구봄 마스코트 모델
