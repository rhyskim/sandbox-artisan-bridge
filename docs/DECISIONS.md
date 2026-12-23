# 주요 결정 기록

중요한 결정과 이유만 기록한다. 새 항목은 위에 추가.

| 결정 | 이유 | 출처 |
|---|---|---|
| 제품명 RoastLink, 내부 식별자(`sandbox_bridge`, `~/.sandbox_bridge/`)는 유지 (2026-09-01) | 사용자에게 안 보이는 경로이고 바꾸면 기존 사용자 설정·로그가 끊김 | PROTOCOL §1 |
| 아이콘은 기본 PyInstaller 아이콘 유지 (`assets/icons/roastlink.ico`는 준비만, 미적용) | 사용자 결정 | PROTOCOL §1 |
| 예열 도달 알림의 잔열 오발동은 수정 안 함 | 배치마다 리셋되는 값이라 실사용 영향 없다는 사용자 판단 | PROTOCOL §8 |
| 활성 세션 중 "쿨링 정지"가 냉각을 시작하는 동작은 코드 유지, 사이트 FAQ로 문서화 | 정상 사용 흐름에서는 발생하지 않음. HSTOP이 세션 중 냉각을 트리거하는 하드웨어 동작 때문 | PROTOCOL §5.3 |
| 냉각 트리거는 "활성 세션 중 HSTOP"으로 확정, `COOLING`은 존재하지 않는 명령 | 대조 실험 8회 + 정품 앱 BLE 캡처 | PROTOCOL §5.3 |
| Artisan에는 안전 토큰만 노출, 와이어 명령(`HSTOP`/`COTIME`) 직접 노출 금지 | 브리지 안전 시퀀스 우회로 실기 사고가 났던 전례 | PROTOCOL §6 |
| 새 릴리스는 새 태그 발행, 에셋 교체는 지양 | 에셋 재업로드 시 `download_count`가 0으로 초기화됨(offset으로 보정) | HANDOFF §2.1 |
| v1은 무료(Beta 표기), 유료화는 v2부터 | 수익화 전략(사용자 결정) | 메모리 |
| 문서 정비(2026-12-23): CLAUDE.md 50줄 이내, 프로토콜 명세는 `docs/PROTOCOL.md`로 이동, `plan.md`·콘솔 브리프는 `docs/archive/` | 세션마다 필요한 context만 로드 | 이 변경 |
