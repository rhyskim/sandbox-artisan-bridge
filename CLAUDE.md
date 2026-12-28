# RoastLink (Sandbox Smart R1 ↔ Artisan 브리지)

BLE 커피 로스터기 'Sandbox Smart R1'과 Artisan을 잇는 Windows GUI 브리지.
Python 3.10+ · customtkinter · bleak · websockets · PyInstaller. v1.1.0-beta 배포 중.
**실제 로스터기 히터를 제어한다. 안전 로직(`core/`)은 약화 금지.**

## 명령어 (Windows는 `py`)
- 실행(소스): `py main.py` — `dist/RoastLink.exe`는 재빌드 전엔 소스 변경이 반영 안 되는 별개 바이너리
- 테스트: `py -m pytest -q` (pytest-xdist, 파일별 프로세스). 린트/타입검사는 없음
- 빌드: `pyinstaller build.spec --distpath build/x/dist --workpath build/x/work` (`dist/` 직접 출력 금지)
- 로그: `~/.sandbox_bridge/logs/sandbox_bridge.log`, 상세는 `SANDBOX_BRIDGE_DEBUG=1`

## 구조
`src/sandbox_bridge/` — `core/`(ble_controller, bridge, protocol, ws_server, models) ·
`ui/` · `i18n/` · `config/` · `utils/` · `async_worker.py`(BLE/WS asyncio 루프 스레드, UI와는
`queue.Queue`+`after()`로만 통신). 웹사이트는 별도 저장소(경로는 site-ops 스킬 참고).

## 규칙 (코드만으로 알 수 없는 것)
- 경로는 `pathlib.Path`만. 내부 식별자 `sandbox_bridge`, `~/.sandbox_bridge/`는 이름 바꾸지 말 것(기존 사용자 설정 끊김)
- Artisan에는 와이어 명령이 아닌 안전 토큰(PREHEAT/HSTART/DROP/OFF/COOLING_STOP)만 노출
- 새 위젯의 `CTkFont`에 한글 없는 family 지정 금지
- 문서는 한국어, 명령어·식별자는 영어

## 금지
- 실기 미검증 변경을 "검증됨"으로 쓰기 — 확인 못 한 것은 "확인 필요"로 표시
- 로스팅 중 GUI 테스트 실행, 실제 홈 디렉터리 대상 테스트(임시 `USERPROFILE` 사용)
- 릴리스 에셋 재업로드 전 offset 갱신 누락, `git push`/릴리스를 승인 없이 실행
- `docs/archive/` 전체 읽기(대용량 과거 기록). 필요할 때 해당 부분만 검색

## 완료 기준
`py -m pytest -q` 통과 + 안전 로직 변경 시 회귀 테스트 추가 + 실기 검증 필요 여부 보고.
세션 종료 시 `/handoff`로 `docs/STATUS.md` 갱신. 커밋·푸시는 사용자 확인 후.

## 언제 무엇을 읽나
- 지금 상태/열린 이슈 → `docs/STATUS.md` (세션 시작 시)
- BLE 프로토콜, 세션 상태머신, 냉각 트리거, 안전 규약 → `docs/PROTOCOL.md` (core/ 수정 전 필수)
- 운영 함정, 릴리스 절차, 롤백 → `HANDOFF.md` · 버전 내역 → `CHANGELOG.md`(릴리스마다 갱신)
- 확정된 결정과 보류 사유 → `docs/DECISIONS.md`
- Artisan 설정 → `docs/ARTISAN_SETUP.md` · 하드웨어 조사 원본 → `docs/HARDWARE_PROTOCOL_NOTES.md`
- 버그 사례 → `docs/bugs/`
- 작업 절차 → `/feature`, `/bugfix`, `/site-ops`, `/handoff` 스킬
