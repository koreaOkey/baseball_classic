## ADDED Requirements

### Requirement: 타석 카드에서 타구 리플레이 열기
Android 폰 앱은 재생할 수 있는 타석 카드에 리플레이 버튼을 제공해야 한다(SHALL).

#### Scenario: 열고 닫기
- **GIVEN** 라이브 상세에 안타 타석 카드가 있을 때
- **WHEN** 사용자가 리플레이를 열었다가 닫으면
- **THEN** 보던 목록 위치로 돌아오고 재생은 완전히 멈춘다

#### Scenario: 네트워크 없음
- **GIVEN** 이벤트를 이미 받은 뒤 연결이 끊겼을 때
- **WHEN** 리플레이를 열면
- **THEN** 정상 재생된다
