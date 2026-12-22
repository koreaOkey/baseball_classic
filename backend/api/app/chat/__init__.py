"""담타존: 경기 중 실시간 채팅. openspec/changes/add-live-game-chat 참고.

기존 경기 스트림·DB 연결 풀과 분리되어 있다. 채팅 상태가 off 이면 방 목록이
enabled=false 만 돌려주고 연결·DB 조회가 생기지 않는다.
"""
