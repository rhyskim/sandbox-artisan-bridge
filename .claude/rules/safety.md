---
paths:
  - "src/sandbox_bridge/core/**"
  - "tests/test_bridge.py"
  - "tests/test_ble_controller.py"
  - "tests/test_protocol.py"
---

# 안전 로직 규칙 (실제 히터를 제어하는 코드)

수정 전에 `docs/PROTOCOL.md` §5(프로토콜)·§7(Fail-Safe)을 읽을 것.

- §7의 안전 장치(종료 시 HSTOP, Artisan 이탈 30초, 자동 재연결, 250°C 가드, 긴급 정지,
  예열 타임아웃, 쿨링 자동정지)는 약화·우회·제거 금지. 바꾸면 이유를 `docs/DECISIONS.md`에 기록.
- 활성 세션 중 `HSTOP`은 냉각 시작, 냉각 중 `HSTOP`은 냉각 정지, 냉각 중 `COTIME`은 냉각 재시작.
  이 비대칭을 모르고 명령 순서를 바꾸지 말 것(§5.3).
- `HSTART`는 예열 유지(소크) 루프를 취소해야 한다. 새 명령 경로를 추가하면 소크 루프와의
  상호작용을 테스트로 고정.
- 안전 동작 변경은 반드시 회귀 테스트(BLE는 모킹)를 함께 추가. 단, 모킹 테스트 통과는
  실기 검증이 아니므로 최종 보고에 "실기 검증 필요/완료"를 구분해서 적을 것.
- 새 와이어 명령을 Artisan 설정에 직접 노출 금지(안전 토큰만).
