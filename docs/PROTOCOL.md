# RoastLink — 프로토콜·안전 규약 명세 (구 CLAUDE.md 원문 보존)

> 2026-12 문서 정비로 CLAUDE.md에서 이동. 간결한 규칙은 루트 `CLAUDE.md`, 이 파일은
> `core/` 수정 전 읽는 상세 명세. §번호는 다른 문서(docs/bugs 등)가 참조하므로 유지.

# Project: RoastLink (formerly "Sandbox Smart R1 - Artisan Bridge Client")

**v1.0.0-beta는 배포 완료 상태다** (2026-09-01~). 이 문서는 v1 개발 중 확정된
"현재 사실"만 담은 참고 문서로 정리했다 — 그 사실에 도달하기까지의 디버깅 과정
(정정에 정정을 거듭한 실기 조사 서사)은 git 히스토리와 `docs/archive/plan.md`에 남아있으므로
여기서는 뺐다. 새 세션은 이 문서 → `HANDOFF.md`(현재 상태/운영 팁) 순으로 읽으면
된다.

- 다운로드/사이트: https://roastlink.rhyskim.workers.dev
- 다음 계획(RoastLink Console, 별도 C# 프로젝트) 기술 검토: `docs/archive/ROASTLINK_CONSOLE_BRIEF_ANSWERS.md`

## 1. 개요

'Sandbox Smart R1'(BLE) 커피 로스터기와 'Artisan'(로스팅 프로파일 소프트웨어)을
비개발자도 쉽게 설치·연결할 수 있게 해주는 크로스 플랫폼 GUI 브리지 프로그램.

**제품명(2026-09-01 확정): RoastLink.** 앱 창 제목·`RoastLink.exe`·버전 메타데이터가
전부 이 이름이다. 코드 내부 식별자(패키지명 `sandbox_bridge`, 앱데이터 폴더
`~/.sandbox_bridge/`)는 의도적으로 그대로 뒀다 — 사용자에게 안 보이는 내부 경로이고,
바꾸면 기존 사용자의 설정/로그가 끊긴다. 아이콘은 처음엔 기본 PyInstaller 아이콘 유지로
정했으나 **2026-12-23에 번복**: `assets/icons/roastlink.ico`를 exe(`build.spec`)·창·작업
표시줄에 적용(`ui/theme.py::apply_window_icon`). 이전에는 작업 표시줄에 customtkinter
기본 로고가 보였다.

## 2. 핵심 개발 원칙

- **크로스 플랫폼**: 타깃은 Windows이지만 macOS 등 확장 가능하게 설계.
- **경로 추상화**: 모든 경로는 `pathlib.Path`만 사용, 하드코딩 구분자·`os.system` 금지.
- **사용자 친화성**: 터미널 없이 GUI로 완결, 단일 실행 파일 배포.

## 3. 기술 스택

Python 3.10+ · customtkinter(GUI) · bleak(BLE) · asyncio/threading/queue ·
websockets(Artisan 연동) · PyInstaller(배포).
설치 버전: `bleak==3.0.2`, `websockets==16.0`, `customtkinter==6.0.0`.

**UI 글꼴**: Windows에서는 `ui/theme.py::apply_ui_font()`가 기본 글꼴을 맑은 고딕으로
바꾼다. customtkinter 기본값(Roboto)은 한글이 없어 PC마다 다른 대체 글꼴이 쓰이고,
실사용자 PC에서 판독이 어려운 초고중량 글꼴로 표시됐다(`images/bug_1.png`). 위젯
생성 전에 호출해야 하며, 새 위젯의 `CTkFont`에 한글 없는 `family`를 지정하지 말 것.

## 4. 아키텍처 — 비동기 루프 디커플링

`bleak`/`websockets`는 asyncio, `customtkinter.mainloop()`는 블로킹 — 한 스레드에
같이 두면 UI 프리징/BLE 유실이 생긴다. **해결**: BLE+웹소켓 asyncio 루프는
`async_worker.py`의 전용 백그라운드 스레드에서 구동하고, UI와의 상호작용은
`queue.Queue` + `root.after()` 폴링으로만 한다(`core/bridge.py`가 이 큐에
`ControllerEvent`를 넣고, `ui/main_window.py`가 드레인).

참고 오픈소스: https://github.com/jzarca01/artisan-sandboxsmart (CLI 전용, 이 프로젝트가
GUI+안전장치+i18n으로 리팩토링/래핑한 원본).

## 5. 확정된 R1 BLE 프로토콜

BLE UUID: NOTIFY `0000ffa1-...34fb`, CONTROL `0000ffa0-...34fb` (`core/protocol.py`).

### 5.1 명령 어휘

| 명령 | 의미 |
|---|---|
| `HEAT`/`DRAW`/`DRUM` `0-100` | 화력/팬(**`FAN` 아님 — `DRAW`가 실제 와이어 명령**)/드럼, 1바이트 |
| `LIGHT ON`/`OFF` | 조명 |
| `HPTEMP` | 온도 폴링 (응답: `HT` 프레임) |
| `HPSTART <time_s> <temp>` | 예열 세션 시작, 값 2개는 2바이트 big-endian |
| `HSTART` | 로스팅 세션 시작 (Artisan CHARGE 시점) |
| `HSTOP` | 정지 — **활성 세션(preheating/roasting) 중 보내면 로스터기가 스스로 냉각에 들어간다** (실기로 확정된 진짜 트리거, §5.3) |
| `COTIME <seconds>` | 냉각 지속시간(초) 파라미터 — 하드웨어 레벨 보조 안전장치, 실제 트리거는 아님(§5.3). 브리지는 항상 `COTIME 3600`을 HSTOP과 함께 보냄 |
| `PREHEAT <temp> [soak] [tol] [timeout]` / `PREHEAT_STOP` | (가상 명령, 장치로 직접 안 감) 서버가 HPSTART+소크 루프로 변환 |

`COOLING`은 **존재하지 않는 명령**이다(정품 앱 BLE 캡처로 확인, 트래픽에 전혀
등장 안 함) — 구버전 Artisan 설정에 남아있을 걸 대비해 방어적으로만 인식한다.

### 5.2 세션 상태 머신

R1 펌웨어는 **활성 세션 안에서만** 액추에이터 명령을 실제로 반영한다(실기 확인):

1. **idle**: HEAT/DRAW/DRUM은 ACK(XAOK/XBOK/XDOK)는 오지만 물리적 반응 없음(버그 아님, 펌웨어 사양).
2. **preheating**(`HPSTART`로 진입): `PT` 프레임 스트리밍, 히터 실제 동작.
3. **roasting**(`HSTART`로 진입 = Artisan CHARGE): `CT` 프레임(BT) 스트리밍, **이 상태에서만 슬라이더 제어가 유효**.
4. **cooling**: `CL` 프레임. 진입/해제 조건은 5.3 참고.

`HPTEMP` 응답 프레임은 `HT`(값 위치가 다른 프레임과 다름, hex[4:8]). 프레임 파싱
전체 매핑은 `core/protocol.py::_PHASE_ASCII/_PHASE_CHANNEL/_PHASE_VALUE_SLICE`.

**`HSTART`는 예열 유지(소크) 루프를 취소해야 한다**(`process_command`). 로스팅 중 `CT`
프레임은 BT만 갱신하므로 ET는 투입 순간 값에 멈추고, 루프가 살아 있으면 `HPSTART`를
반복 전송해 예열 상태로 되돌린다(`docs/bugs/2026-12-04-charge-during-preheat-hold.md`).

### 5.3 냉각 트리거 — 실기로 확정된 최종 사실

- **진짜 트리거는 "활성 세션 중 `HSTOP`"이다** — `COOLING`도 `COTIME`도 아니다(대조 실험
  8회로 확정: 활성 세션 중 HSTOP 6/6 성공, idle 중 HSTOP 0/2). `COTIME`은 함께 보내지만
  실제로는 "최대 냉각 지속시간" 하드웨어 안전 상한으로 추정되는 보조 장치(값 불확실,
  안전에는 무관 — HSTOP이 언제든 즉시 정지시킴).
- **이미 냉각 중일 때 `HSTOP`을 다시 보내면 냉각이 멈춘다**(재시작 아님, 실기 확인).
- **이미 냉각 중일 때 `COTIME`을 다시 보내면 냉각이 처음부터 재시작된다** — 그래서
  "냉각을 멈추려면" 반드시 HSTOP만, COTIME 재전송 금지.
- **알려진 특이 동작(코드 수정 안 함, 의도적 보류)**: 예열/로스팅 중(활성 세션)에
  "쿨링 정지" 버튼(`COOLING_STOP`, 항상 HSTOP-only)을 누르면 위 첫 번째 사실 때문에
  오히려 냉각이 시작된다. 정상 사용 흐름(배출→냉각 중→필요시 쿨링정지)에서는 발생하지
  않아 실사용 영향 없음 — roastlink 사이트 FAQ에 문서화, 코드는 그대로 유지.

### 5.4 ACK 프레임 (좀비 링크 감지용, 실기로 확정)

BLE 쓰기가 로컬에서 성공해도 로스터기가 실제로 명령을 받았다는 보장이 없다("좀비
링크"). `HEAT`/`DRAW`/`DRUM`에만 확인된 ACK가 있다:

| 전송 | 응답 |
|---|---|
| `HEAT` | `XAOK` |
| `DRAW` | `XBOK` |
| `DRUM` | `XDOK` |

정품 앱 정상 세션(64분, 45건)에서 ACK 누락 0건 — 신뢰 가능한 신호. `core/ble_controller.py`
의 ACK 워치독(`ack_watchdog_loop`)이 디바운스(연속 3회 미수신)로 감지해
`code="ble_command_unacknowledged"` 경고를 띄운다. **실기 검증 완료**(2026-09-01,
정상 세션에서 경고가 한 번도 안 뜨는 것으로 확인).

그 외 확인됐지만 브리지가 쓰지 않는 정품 앱 전용 프레임(참고용, 액션 불필요):
`CRACK`/`CROK`(크랙 이벤트 마커), `F0-F4`/`R0-R4`/`D0`(프로파일 사전 업로드 청크),
`H1OK-H6OK2`(HSTART 전후 핸드셰이크).

## 6. Artisan 연동 — 필수 원칙

**Artisan 설정(이벤트 버튼/슬라이더)에는 로스터기 와이어 명령이 아니라 브리지가
이해하는 안전 토큰만 노출한다** (`PREHEAT`/`HSTART`/`DROP`/`OFF`/`COOLING_STOP` —
`HSTOP`/`COTIME` 같은 와이어 명령을 직접 노출하면 브리지의 안전 시퀀스를 우회하게
된다 — 실제로 이 원칙을 어겨서 난 실기 사고가 있었음). `ui/setup_guide.py`(앱 내
설정 가이드, [복사] 버튼 제공)와 `docs/아티산 설정.aset`(불러오기용 프리셋 파일,
배포 zip에 포함)이 이 원칙을 지키도록 만들어져 있다.

`handle_artisan_command`(`core/bridge.py`)의 안전 분기 규칙: `DROP`은 세션 무관 항상
`HSTOP→COTIME`. `OFF`/`COOLING`(레거시)은 세션이 preheating/roasting이면 `DROP`과 동일,
cooling/idle이면 `HSTOP`만. `COOLING_STOP`은 세션 무관 항상 `HSTOP`만. `FAN`은 `DRAW`로
자동 치환(`apply_fan_alias`). 기본 포트 **8080**(`config/settings.py`, 사용자가 변경 시
`settings.json`에 저장).

## 7. 하드웨어 안전 규약 (Fail-Safe) — 전부 구현 및 실기 검증 완료

1. **정상 종료 시 안전 정지**: 종료/연결해제 시 `HSTOP` 선전송.
2. **Artisan 이탈 시 안전 냉각**: 로스팅 세션 중 Artisan 클라이언트가 30초 이상
   전부 끊기면 자동 `HSTOP→COTIME` + 경고.
3. **BLE 돌발 단절 시 자동 재연결**: 30초 창, 3초 간격 재시도(`ble_controller.py`의
   `_reconnect_loop`). 재연결 성공 시 세션/안전 래치 보존, GUI에 팝업+소리로 확인.
   재연결 실패 시에만 안전 정리 트리거. **실기 검증 완료**(2026-09-01, 자동 재연결
   전체 사이클 정상 동작 확인).
4. **과열 가드레일**: ET/BT 250°C 이상이면 즉시 `HSTOP→COTIME` + 비상 정지 표시.
5. **긴급 정지 버튼**: 예열 취소 + `HSTOP→COTIME` 즉시 전송, GUI 항상 노출. **실기
   검증 완료**(2026-09-01, §8 안전기능 중 마지막 미검증 항목이었음).
6. **예열 타임아웃 가드**: 소크 루프 타임아웃 기본 1200초, 도달 시 GUI에 실패 명시.
7. **쿨링 자동정지**: 냉각 중 온도가 임계값(기본 50°C) 이하로 10초 그레이스 + 연속
   3회 디바운스 조건을 만족하면 자동 `HSTOP`(COTIME 재전송 아님). **실기 검증 완료.**

## 8. 알려진 이슈 — 의도적으로 보류(수정 안 함)

- ~~예열 도달 알림이 이전 배치 잔열로 즉시 발동~~ — **현재 코드에는 가드가 있다**
  (`_preheat_below_target_seen`: ET가 목표 아래인 것을 한 번 본 뒤에만 "도달" 이벤트를
  냄. 2026-12-23 조사로 확인, 미리 알림도 같은 방식). 이 항목은 더 이상 유효하지 않음.
- **§5.3의 "쿨링 정지 중 활성 세션에서 오히려 냉각 시작" 특이 동작** — 위 참고, FAQ로 처리.

## 9. 남은 참고 문서

- `HANDOFF.md` — 새 세션이 프로젝트를 다시 붙잡을 때 필요한 실무 팁(로그 위치,
  exe vs 소스 실행 구분 등).
- `docs/archive/plan.md` — v1 개발 전체 마일스톤(M1~M14)의 상세 역사적 기록. 지금은 거의 참고용.
- `docs/archive/ROASTLINK_CONSOLE_BRIEF_ANSWERS.md` — 다음 프로젝트(RoastLink Console, C#/WPF)를
  위해 이 코드베이스의 실시간 데이터 흐름·다중클라이언트 지원 여부 등을 조사해 답한
  기술 검토 문서.
- `docs/ARTISAN_SETUP.md`, `docs/HARDWARE_PROTOCOL_NOTES.md` — Artisan 설정 스크린샷
  판독本, 하드웨어 프로토콜 원본 조사 노트(§5의 근거 자료).
