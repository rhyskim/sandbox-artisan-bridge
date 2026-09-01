# 개발 플랜: Sandbox Smart R1 ↔ Artisan Bridge GUI (최종 확정안)

> 검수진 검토 완료 — 아키텍처 설계 승인 (2026-07-10).
> 원본 플랜: `C:\Users\user\.claude\plans\delightful-crafting-pebble.md`
> 본 문서는 프로젝트 루트에 기록하는 최종 확정본이며, 검수진 피드백 3건을 반영했다.

## Context (배경)

Sandbox Smart R1 커피 로스터기는 BLE로 통신하고, 로스팅 소프트웨어 Artisan은 Websocket 포트로
외부 장치와 연동한다. 기존 오픈소스(`jzarca01/artisan-sandboxsmart`)는 **CLI 전용**(`artisan-sandbox-server -m <MAC>`)
이라 비개발자가 MAC 주소를 직접 알아내고 터미널 명령을 실행해야 한다.

본 프로젝트는 이 CLI 로직을 **분석·리팩토링하여**, 비개발자도 원클릭으로 기기를 스캔·연결하고
Artisan과 연동할 수 있는 크로스 플랫폼 GUI(customTkinter) 프로그램으로 래핑한다.
최종 산출물은 단일 실행 파일(.exe)이다.

### 확정된 제품 결정 사항
- **GUI 제어 범위: 최소 브리지** — GUI에는 수동 제어 슬라이더가 **없다**. 화력·팬·드럼·조명·예열·냉각
  제어는 전부 Artisan에서 수행한다. 단, **Core 컨트롤러는 전체 BLE 명령 인코딩을 그대로 구현**해야
  Artisan이 Websocket으로 보낸 `pushMessage` 제어 명령이 로스터기까지 전달된다.
  GUI가 담당하는 것: 기기 스캔·연결, 연결/서버 상태 표시등, 실시간 온도(ET/BT) 모니터링.
- **기기 연결: 스캔 후 목록 선택** — `BleakScanner`로 주변 BLE 기기를 찾아 목록에서 선택.
- **UI 언어: 한/영 전환 지원** — 문자열을 코드에서 분리해 설정에서 언어 전환.

### 검수진 피드백 반영 (최종 확정, 3건)
1. **GUI에서 RoR(상승률) 출력 전면 제외** — Artisan 내부 RoR 필터링 알고리즘과 우리 앱의 단순
   계산치 간 불일치로 인한 사용자 혼란을 방지한다. `status_panel`은 **ET/BT 온도와 연결 상태
   표시등에만 집중**하고 RoR 수치는 노출하지 않는다. Artisan Websocket 응답 스키마 호환을
   위해 **데이터 모델·응답 JSON에는 `ET_ror`/`BT_ror` 필드 포맷을 placeholder(`0.0`)로 유지**하되,
   **RoR 계산 로직은 구현하지 않고 UI에도 노출하지 않는다.**
2. **자동 연결(Autoconnect) + UI 토글** — 최초 연결 성공 시 마지막 기기 정보를
   `config/settings.py`에 저장하고, 다음 실행 시 백그라운드에서 자동 재연결을 시도한다.
   GUI 환경설정 섹션에 `[ ] 자동 연결 사용` 토글을 두어 사용자가 제어권을 갖는다(**기본값: 켜짐**).
3. **PyInstaller 자산 누락 방지** — CustomTkinter 테마 파일과 i18n 언어 모듈이 단일 실행 파일에서
   누락되지 않도록 `build.spec`을 고려해 경로/구조를 잡는다(M8).

### 참고 구현에서 파악한 핵심 프로토콜 (리팩토링 대상)
- BLE 특성 UUID: NOTIFY `0000ffa1-0000-1000-8000-00805f9b34fb`, CONTROL `0000ffa0-0000-1000-8000-00805f9b34fb`
- 명령 인코딩: ASCII 접두사 + 값 바이트. 단일값(0–100)은 1바이트, 다중값(예열 `HPSTART` 등)은 2바이트 big-endian.
  예: heat/fan/drum/light 0–100, `HPSTART <time_s> <temp>`(예열), `COOLING`(냉각), `LIGHT`.
- 온도 알림 파싱: prefix `PT`(예열)/`CT`(로스팅)/`CL`(냉각)/`HT` 에 따라 특정 바이트 구간을 `int(hex)` → ℃.
- RoR: 참고 구현은 `(current - last) / dt * 60`을 계산하나, **본 프로젝트에서는 계산·표시하지 않음**
  (피드백 1). 응답 스키마 필드는 placeholder로만 유지.
- Artisan Websocket JSON: 수신 `{id, command, pushMessage}` → 응답 `{data:{ET,BT,ET_ror,BT_ror,status}, last_command, id}`.

---

## 1. 디렉토리 구조

`pathlib` 경로 추상화와 GUI/Core 분리 원칙을 반영한다.

```
Sandbox-Artisan Project/
├── main.py                       # 진입점: App 부트스트랩 후 GUI mainloop 실행
├── plan.md                       # 본 문서
├── pyproject.toml                # 메타데이터·의존성·빌드 설정
├── requirements.txt              # bleak, customtkinter, websockets
├── build.spec                    # PyInstaller onefile 스펙 (M8)
├── README.md
├── claude.md                     # (기존)
├── src/
│   └── sandbox_bridge/
│       ├── __init__.py
│       ├── app.py                # 스레드·큐·UI·Core 배선(조립) 계층
│       ├── async_worker.py       # 백그라운드 스레드 + asyncio 이벤트 루프 소유/생명주기
│       ├── core/
│       │   ├── __init__.py
│       │   ├── protocol.py       # ★순수함수: 명령 바이트 인코딩 + 온도 파싱 (하드웨어 불필요, 단위테스트 대상)
│       │   ├── ble_controller.py # bleak: 스캔/연결/알림 구독/명령 write
│       │   ├── ws_server.py      # websockets: Artisan JSON 프로토콜 서버
│       │   ├── bridge.py         # BLE ↔ WS 조율 (asyncio.Queue로 알림→서버 디커플링)
│       │   └── models.py         # RoasterState, TempReading, DeviceInfo 등 dataclass
│       ├── ui/
│       │   ├── __init__.py
│       │   ├── main_window.py    # customTkinter 루트 창 + after() 스케줄러(Core→UI 큐 드레인)
│       │   ├── device_panel.py   # 스캔 버튼 / 기기 목록 / 연결·해제
│       │   ├── status_panel.py   # ET·BT 온도 + 연결/서버 상태 표시등 (RoR 미노출)
│       │   ├── settings_panel.py # 언어·테마 선택 + [ ] 자동 연결 사용 토글(기본 켜짐)
│       │   └── theme.py          # 라이트/다크 모드
│       ├── i18n/
│       │   ├── __init__.py
│       │   ├── translator.py     # 언어 전환 관리, tr(key) 제공
│       │   ├── ko.py             # 한국어 문자열 dict
│       │   └── en.py             # 영어 문자열 dict
│       ├── config/
│       │   ├── __init__.py
│       │   └── settings.py       # 설정 저장/로드 (마지막 기기, autoconnect(기본 True), 언어, 테마, WS 포트) — JSON
│       └── utils/
│           ├── __init__.py
│           ├── paths.py          # ★pathlib: 설정/로그 디렉토리 (OS별 사용자 데이터 경로 추상화)
│           └── logging_setup.py  # 파일+콘솔 로깅
└── tests/
    ├── __init__.py
    ├── test_protocol.py          # 명령 인코딩/온도 파싱 단위 테스트 (하드웨어 없이)
    └── test_i18n.py              # 모든 키가 ko/en 양쪽에 존재하는지 검증
```

**경로 추상화 핵심**: `utils/paths.py`가 유일하게 OS 경로를 다룬다. 모든 경로는 `pathlib.Path`.
설정·로그 저장 위치는 `Path.home() / ".sandbox_bridge"` 형태로 추상화(윈도우/맥 공통).
`os.system`·문자열 경로·하드코딩 구분자 금지.

### M2/M3 구현 중 확인된 사항 (설계 대비 실제 API 차이)
- **`disconnected_callback` API**: 실제 설치된 `bleak 3.0.2`에는 `BleakClient.set_disconnected_callback()`
  메서드가 더 이상 존재하지 않는다(구버전 API, 최신 bleak에서 제거됨). 동일한 목적(BLE 돌발 끊김 즉시 감지)은
  `BleakClient(device, disconnected_callback=...)` **생성자 인자**로 대체되어 있으며, `core/ble_controller.py`는
  이 방식으로 구현했다(`connect()` 참고). 콜백은 `_disconnect_requested` 플래그로 "의도된 해제"와
  "돌발 끊김"을 구분해 후자만 `error` + `disconnected` 이벤트로 즉시 emit한다.
- **BLE 스캔 이름 필터**: 참고 오픈소스는 항상 `--mac` 인자로 MAC 주소를 직접 받아 연결하므로, 로스터기가
  광고(advertise)하는 실제 BLE 기기명이 문서화되어 있지 않다. `core/ble_controller.py`의
  `DEFAULT_DEVICE_NAME_HINTS`는 합리적 추정치(best-effort)이며, 실기 스캔 테스트(M2 검증 단계) 시 실제
  광고명을 확인해 조정이 필요할 수 있음을 코드 주석에 명시했다.
- **`websockets` v16 API**: 설치된 `websockets 16.0`의 `websockets.serve`는 신형 asyncio 네이티브 구현
  (`websockets.asyncio.server.serve`)이며 핸들러 시그니처가 `(websocket)` 단일 인자다. 참고 구현이 이미
  이 시그니처를 사용하고 있어 그대로 포팅했고, 실제 소켓을 띄운 루프백 통합 스모크 테스트로 동작을 확인했다.

---

## 2. 비동기 스레드 분리 전략

두 개의 경계에서 스레드 안전을 보장한다.

### (A) 스레드 경계: 메인(UI) 스레드 ↔ 백그라운드(asyncio) 스레드
- **메인 스레드**: `customTkinter` `mainloop()` (블로킹). Tk 위젯은 오직 이 스레드에서만 접근.
- **백그라운드 스레드**: `async_worker.py`가 소유하는 전용 `asyncio` 이벤트 루프.
  이 루프에서 `bleak`(BLE)와 `websockets`(Artisan 서버)가 함께 구동된다.
- **UI → Core (명령 전송)**: UI 콜백(스캔/연결/해제 버튼)에서
  `asyncio.run_coroutine_threadsafe(coro, loop)` 로 백그라운드 루프에 코루틴을 제출.
  반환된 `concurrent.futures.Future` 로 필요 시 결과(예: 스캔 결과) 회수. **UI 스레드는 절대 블로킹하지 않음**.
- **Core → UI (이벤트 통지)**: 백그라운드 스레드는 Tk 위젯을 직접 건드리지 않고,
  스레드 안전한 `queue.Queue` 에 이벤트(온도 갱신, 연결 상태, 스캔 결과, 로그, 오류)를 push.
  메인 창이 `root.after(100, drain_queue)` 스케줄러로 주기적으로 큐를 비우며 위젯 갱신.
  → `claude.md`에서 명시한 "안전한 큐 + `after()`" 패턴 그대로.

### (B) asyncio 루프 내부 경계: BLE 알림 ↔ WS 서버
- BLE notify 콜백은 원본 bytearray를 `asyncio.Queue` 에 넣고 즉시 반환(알림 유실 방지).
- 별도 소비 태스크가 `protocol.parse()` 로 온도(ET/BT)를 파싱해 `RoasterState` 갱신 (RoR은 계산 안 함).
- Artisan Websocket 요청(`command`)이 오면 최신 `RoasterState` 를 JSON으로 응답.
- Artisan 제어 요청(`pushMessage`)은 `ble_controller.write()` 로 전달(내부 명령 큐 경유).
- 참고 구현의 큐 기반 디커플링을 유지해 네트워크 I/O가 BLE I/O를 블로킹하지 않게 함.

---

## 3. 단계별 마일스톤 (Milestones)

- **M0 — 스캐폴딩** ✅ 완료: 디렉토리·`pyproject.toml`·의존성·`utils/paths.py`(pathlib)·`logging_setup`·i18n 뼈대.
- **M1 — 프로토콜 순수 로직 (★리팩토링 핵심)** ✅ 완료: `core/protocol.py` 에 명령 바이트 인코딩과 온도
  파싱을 순수 함수로 이식. `tests/test_protocol.py` 로 하드웨어 없이 검증(참고 구현의 PT/CT/CL/HT 케이스).
- **M2 — BLE 컨트롤러** ✅ 완료: `core/ble_controller.py` — `BleakScanner` 기반 스캔(로스터기 기기명
  힌트 필터링), `BleakClient` 연결(`disconnected_callback`으로 돌발 끊김 즉시 감지), notify 구독,
  `write_gatt_char` 명령 전송, 내부 명령 큐.
- **M3 — Artisan Websocket 서버** ✅ 완료: `core/ws_server.py` — `websockets` 서버, JSON 요청/응답,
  `RoasterState` 연동, `pushMessage`→컨트롤러 라우팅.
- **M4 — 브리지 + 백그라운드 스레드** ✅ 완료: `core/bridge.py`(`RoasterBridge`가 `RoasterController`와
  `ArtisanWebSocketServer`를 공유 `RoasterState` 중심으로 연결하고, 모든 이벤트를 `queue.Queue`로 전달) +
  `async_worker.py`(`AsyncWorker`가 전용 스레드·루프 생명주기 소유, `submit(coro)` = `run_coroutine_threadsafe`
  래핑). 자세한 내용은 아래 "M4 구현 노트" 참고.
- **M5 — GUI (최소 브리지)** ✅ 완료: `ui/main_window.py`(after 스케줄러) + `device_panel`(스캔/목록/연결)
  + `status_panel`(ET·BT + 연결/서버 상태 표시등, **RoR 미노출**) + `settings_panel`(언어·테마 + 자동 연결
  토글 + 도움말 툴팁) + `ui/tooltip.py`(비차단 hover 툴팁) + 라이트/다크 + 한/영 전환. **수동 제어 위젯
  없음**(검증됨). 자세한 내용은 아래 "M5 구현 노트" 참고.
- **M6 — 통합 + 자동 연결 + 자동 냉각 안전장치** ✅ 완료: `app.py` 신설(진짜 배선 계층 — `MainWindow`는
  더 이상 `Settings`/`AsyncWorker`/`RoasterBridge`를 직접 생성하지 않고 `app.py`가 만든 것을 주입받음).
  연결 성공 시 마지막 기기 정보를 `settings.py` 에 저장(M5에서 이미 구현). 앱 시작 시
  `autoconnect_enabled==True` 이고 저장된 기기가 있으면 백그라운드에서 실제로 스캔 후 발견 시에만
  연결(미발견 시 조용히 폴백, GUI 개입 없음). 검수진 추가 요청사항 2건도 이번 단계에서 함께 반영:
  (a) 도움말 아이콘을 진짜 원형 `CTkButton`으로 교체, (b) Artisan이 보낸 `DROP`/`OFF` pushMessage를
  `core/bridge.py`에서 가로채 강제로 `COOLING` 명령을 생성·전송하는 안전장치 추가. 자세한 내용은 아래
  "M6 구현 노트" 참고.
- **M7 — 예외 처리·복원력** ✅ 완료: (1) 블루투스 비활성화/권한 없음(`BleakBluetoothNotAvailableError`)을
  스캔·연결 양쪽에서 개별 포착 → 콘솔에 한/영 병기 로그, GUI에는 선택된 언어로 번역된 메시지 표시,
  크래시 없음. (2) 웹소켓 포트 충돌(`OSError`) 포착 → `core/ws_server.py`를 `serve_forever()` 태스크
  방식에서 `start()`/`stop()`/`is_running` 방식으로 리팩토링(바인딩 성공을 실제로 확인한 뒤에만
  "server_started" 이벤트 발행 — 이전에는 낙관적으로 먼저 이벤트를 보냈던 버그를 함께 수정), 충돌 시
  한/영 병기 로그 + GUI 번역 메시지, 기존 서버는 영향 없음. (3) 창 닫기 그레이스풀 종료: `_on_close()`에
  이중 호출 방지 가드 추가, `AsyncWorker.stop()`이 스레드 join 타임아웃 시 경고 로그(데몬 스레드라
  실제 좀비/행은 없지만 가시성 확보). 자세한 내용은 아래 "M7 구현 노트" 참고.
- **M8 — 패키징(피드백 3)** ✅ 완료: PyInstaller `build.spec`로 단일 파일(onefile), 창 전용(`console=False`)
  `.exe`(`dist/SandboxArtisanBridge.exe`, 약 28MB) 생성. `collect_data_files("customtkinter")`로 테마/폰트/
  아이콘 자산을 `datas`에 명시적으로 포함하고, i18n 모듈과(실제 BLE 동작을 위해 꼭 필요한) bleak의 WinRT
  백엔드 서브모듈들을 `hiddenimports`에 명시적으로 나열. `version_info.txt`로 실행 파일 메타데이터
  (ProductName/FileDescription = "Sandbox Smart R1 - Artisan Bridge") 설정. 실제 빌드·실행·화면 캡처·
  실제 마우스 조작으로 콘솔창 없음/자산 정상 로드/설정 토글/툴팁/로그/그레이스풀 종료를 모두 실측
  검증(아래 "M8 구현 노트" 참고). macOS 확장은 `utils/paths.py`의 `bundled_root()`/`app_data_dir()`가
  이미 OS 독립적으로 작성되어 있으나, 실제 macOS 빌드·서명·공증(notarization) 절차는 이번 범위 밖.

### M4 구현 노트

- **책임 분리**: `core/ble_controller.py`와 `core/ws_server.py`는 서로를 전혀 모른다(단위 테스트
  독립성 유지). 둘을 아는 유일한 모듈이 `core/bridge.py`의 `RoasterBridge`이며, 공유 `RoasterState`
  객체 하나로 BLE 알림 → 상태 갱신 → Artisan 응답 조회가 자연스럽게 연결된다. 참고 구현처럼 BLE
  알림을 별도 `asyncio.Queue`로 웹소켓 레이어까지 릴레이할 필요가 없어졌다(같은 이벤트 루프 위에서
  공유 dataclass를 갱신/조회하는 것만으로 충분하며, 코루틴 하나만 동시 실행되는 단일 스레드
  asyncio 특성상 레이스 컨디션도 없다). 대신 `asyncio.Queue`는 원래 목적대로 `RoasterController`
  내부의 "BLE에 보낼 명령"(`add_command`→`command_queue`) 디커플링에 그대로 남아있다.
- **이벤트 흐름**: `RoasterController`(BLE 이벤트) + `RoasterBridge`(스캔/서버 이벤트) 모두
  `ControllerEvent`(models.py, `devices` 필드 추가) 하나를 공용 이벤트 타입으로 사용해
  `queue.Queue`에 `put_nowait` — 큐가 가득 차도 예외를 던지지 않고 로그만 남기고 드롭한다
  (백그라운드 루프가 UI 정체 때문에 멈추면 안 되므로).
- **`AsyncWorker`**: BLE/Artisan을 전혀 모르는 범용 "스레드+루프" 유틸리티로 분리해
  `async_worker.py`에 배치(디렉토리 구조상 `core/` 밖, `app.py`와 동급). `submit(coro)` →
  `asyncio.run_coroutine_threadsafe` 반환값(`concurrent.futures.Future`)을 그대로 넘겨주며,
  UI 스레드에서 `.result()`를 동기 호출하지 말라고 독스트링에 명시(콜백 등록 또는 `after()` 폴링 사용).
  재시작(`stop()` 후 `start()`) 가능하도록 설계.
- **검증**: 단위 테스트(75개, `py -m pytest tests/ -q`) 외에, 실제 `AsyncWorker` 스레드 위에서
  `RoasterBridge`를 구동하고 완전히 별도의 asyncio 루프(= Artisan 프로세스를 흉내)에서 실제
  웹소켓으로 접속해 왕복 통신까지 확인하는 종단 간(end-to-end) 스모크 테스트를 수행함 — 큐로
  전달된 `server_started`/`server_stopped` 이벤트, RoR placeholder(`0.0`) 응답까지 모두 실측 확인.

### M5 구현 노트

- **자동 연결 토글 + 도움말**: `settings_panel.py`에 `[x] 자동 연결 사용` `CTkSwitch`(기본 켜짐,
  `Settings.autoconnect_enabled` 반영) 바로 옆에 `(?)` `CTkLabel` 배치. `ui/tooltip.py`의 `Tooltip`
  클래스가 `<Enter>`/`<Leave>` 바인딩 + 위젯 자체의 `after()` 타이머(400ms 지연)만으로 풍선 도움말을
  붙였다 뗀다 — 실제 대기(sleep/blocking call)는 전혀 없어 메인 루프가 멈추지 않는다. 도움말 문구는
  `i18n/ko.py`·`en.py`의 `settings.autoconnect_help` 키로 관리되며, `Translator.on_change`로 언어
  전환 시 툴팁이 열려 있어도 즉시 새 언어로 재구성된다. **자동 연결의 "시작 시 재연결 시도" 동작 자체는
  계획대로 M6 범위** — M5는 토글 위젯·즉시 영속화까지만 구현했다.
- **수동 제어 위젯 없음 검증**: `device_panel`·`status_panel`·`main_window` 전체를 순회하며
  heat/fan/drum/preheat/cooling 관련 위젯 텍스트나 슬라이더(Scale) 클래스가 전혀 없음을 자동 테스트로
  고정했다. 단, 문자열 검사에서 `"light"`를 그대로 금칙어로 쓰면 안 된다 — 테마 선택지의 정상적인
  `"Light"`(라이트 테마) 레이블과 충돌하기 때문. 이 항목만 "정확히 `LIGHT`(전각 대문자, BLE 명령
  토큰) 텍스트가 아님"으로 별도 검사해 오탐을 없앴다.
- **테스트 인프라 이슈 발견 및 해결 (customtkinter/Tcl 다중 루트 제약)**: 이 프로젝트 환경에서
  같은 OS 프로세스 안에 두 번째 `customtkinter.CTk()`(또는 이를 상속하는 `MainWindow`)를 생성하면
  Tcl 라이브러리 파일 소싱이 간헐적으로 실패하는 현상을 확인했다(파일은 실제로 존재함 — 프로세스 내
  두 번째 이후의 Tk 인터프리터 생성 자체가 이 환경에서 불안정). 실제 앱은 프로세스당 `MainWindow`를
  단 하나만 생성하므로 프로덕션에는 영향이 없지만, 단위 테스트가 GUI 위젯 테스트 파일을 여러 개 만들며
  각각 `CTk()`를 새로 만들다 보니 문제가 드러났다. **해결**: `pytest-xdist`(`--dist=loadfile`)로 테스트
  *파일 단위*로 별도 워커 프로세스에서 실행하도록 `pyproject.toml`의 `addopts`에 고정 — 각 GUI 테스트
  파일이 자기 프로세스에서 "첫 번째" Tk 루트만 생성하게 되어 문제가 사라진다(3회 연속 재현 테스트로
  안정성 확인). 각 파일 내부에서도 모듈 스코프 `root` fixture로 위젯 테스트끼리는 인터프리터를
  공유해 생성 횟수를 최소화했다.
- **검증**: 단위/구조 테스트 28개 신규 추가(총 103개, `py -m pytest tests/ -q`, 3회 연속 안정 통과) +
  실제 `MainWindow`를 띄워 스캔 버튼 클릭 → Artisan 서버 자동 기동(포트 확인) → `(?)` 호버 시 툴팁
  표시/해제(비차단) → 자동 연결 토글 on/off 및 `settings.json` 영속화 → 언어 전환 시 타이틀·버튼·
  툴팁 텍스트 실시간 반영 → 위젯 전수 조사(수동 제어 없음) → 정상 종료까지 프로그램적으로 조작하는
  대화형 스모크 테스트를 수행해 실측 확인.

### M6 구현 노트

- **도움말 아이콘 원형 버튼 교체**: M5의 `(?)` `CTkLabel`(가로 22 · 세로 기본값 28, 정사각형이 아니라
  실제로는 둥근 사각형이었다)을 `CTkButton`(가로=세로=20, `corner_radius=10`)으로 교체해 진짜 원이 되도록
  했다. `command=None`으로 클릭 동작은 없고 호버 색상만 반응하도록 해 "누를 수 있을 것 같은" 오해를
  방지했다. 실제 스크린샷으로 원형 렌더링을 육안 확인했다(값 비교 테스트만으로는 "둥근 사각형"과
  "완전한 원"을 구분할 수 없어서).
- **`app.py` 신설 — 진짜 배선 계층**: `MainWindow`가 스스로 `Settings`/`AsyncWorker`/`RoasterBridge`를
  만들던 M5 구조를 리팩토링했다. 이제 `app.py::main()`이 설정 로드 → `AsyncWorker` 시작 → `RoasterBridge`
  생성 → Artisan 서버 기동 → 자동 연결 시도 → `MainWindow(settings, worker, bridge, ui_events)` 생성
  순서를 전담하고, `MainWindow`는 이미 만들어진 협력 객체들을 주입받기만 한다. `pyproject.toml`의
  `[project.scripts]`가 이미 `sandbox_bridge.app:main`을 가리키고 있었다(M0 스캐폴딩 때 미리 반영).
- **자동 연결 실제 로직**: `app.try_autoconnect(bridge, address)` — "무작정 연결 시도"가 아니라 먼저
  `bridge.scan()`으로 주변을 탐색해 저장된 주소가 실제로 근처에 있을 때만 연결한다(꺼져 있거나
  범위 밖인 기기에 긴 연결 타임아웃을 거는 것을 방지). 발견하지 못하면 오류 팝업 없이 조용히
  일반 스캔 화면으로 폴백 — `autoconnect_enabled`와 `last_device` 둘 다 있을 때만 시도한다
  (`app._maybe_start_autoconnect`). 백그라운드 `AsyncWorker` 루프 위에서 실행되어 GUI가 뜨기 전에도
  절대 블로킹하지 않는다.
- **DROP/OFF → COOLING 자동 매핑 (안전장치)**: `core/bridge.py`에 `RoasterBridge.handle_artisan_command`를
  추가하고, `ws_server`의 `command_sink`를 (기존 `controller.add_command` 대신) 이 메서드로 연결했다.
  Artisan이 보낸 `pushMessage` 값을 정규화(trim+upper)해 정확히 `"DROP"` 또는 `"OFF"`와 일치하면, 그
  문자열을 그대로 로스터기에 전달하지 않고(둘 다 실제 로스터 와이어 명령이 아니다) 대신 이미 검증된
  `"COOLING"` 명령을 강제로 생성해 큐에 넣는다. **정확히 일치하는 경우에만** 반응하도록 설계했다 —
  단순 부분 문자열 검사였다면 예: 미래에 `"OFFSET 5"` 같은 명령이 추가될 경우 `"OFF"`와 오탐할 위험이
  있었기 때문. `COOLING`을 Artisan이 직접 보낸 경우는 이 안전장치를 거치지 않고(이미 올바른 명령이므로)
  그대로 통과되며 별도의 `auto_cooling` 자문 이벤트도 발생하지 않는다.
- **테스트 커버리지 공백 발견 및 보강**: M6 종단 간 스모크 테스트를 작성하던 중, 자동 연결을 검증하려고
  `bridge.controller.connect`를 통째로 몬키패치했더니 실제 `connect()` 코드 경로(및 그 안의 "connected"
  이벤트 발행)가 통째로 우회되어 버그처럼 보이는 실패가 발생했다. 조사 결과 애플리케이션 코드 자체는
  정상이었고(`connect()`는 성공 시 항상 `ControllerEvent(kind="connected", ...)`를 발행함), 기존
  `tests/test_ble_controller.py`에 이 성공 경로를 실제로 검증하는 테스트가 없었던 것이 원인이었다.
  `bleak.BleakClient`를 가짜 클래스로 몬키패치해 실제 `connect()`가 끝까지 실행되도록 하는 테스트
  3건을 추가해 이 공백을 메꿨다.
- **검증**: 단위 테스트 20개 신규 추가(총 123개, `py -m pytest tests/ -q`, 2회 연속 안정 통과) +
  스크린샷으로 원형 도움말 아이콘 육안 확인 + 실제 `AsyncWorker`/`RoasterBridge`/`MainWindow`를
  `app.py`와 동일한 순서로 조립한 종단 간 스모크 테스트로 (1) GUI 클릭 없이 자동 연결이 실제로
  발생하고 device_panel이 "연결 해제" 상태로 반영됨, (2) 진짜 웹소켓 클라이언트가 `pushMessage: "DROP"`을
  보내면 실제 BLE 쓰기(`b"COOLING"`)가 발생함을 실측 확인.

### M7 구현 노트

- **블루투스 비활성화**: bleak 3.0.2의 실제 소스(WinRT 백엔드, `bleak/backends/winrt/scanner.py`)를
  직접 읽어 확인한 결과, 어댑터 없음·BLE central role 미지원·라디오 꺼짐 3가지 경우 모두
  `BleakBluetoothNotAvailableError`(`BleakError`의 서브클래스)를 던진다. `core/ble_controller.py`의
  `connect()`와 `core/bridge.py`의 `scan()` 양쪽에서 이 예외를 제네릭 `Exception` 캐치보다 먼저
  개별적으로 잡아 처리한다.
- **한/영 병기 로그 vs GUI 번역 메시지 분리**: 콘솔/로그 파일은 "누가 보든" 읽을 수 있어야 하므로
  `i18n/translator.py`에 `bilingual(key, **kwargs)` 헬퍼를 신설해 **항상 한국어+영어를 " | "로 붙여**
  로그에 남긴다(`Core` 계층은 GUI의 현재 언어 상태를 모르며 몰라도 된다). 반면 GUI의 `status_panel`에는
  사용자가 선택한 언어 **한 가지**로만 번역해서 보여줘야 하므로, `ControllerEvent`에 `code` 필드를
  추가(예: `"bluetooth_unavailable"`, `"ws_port_in_use"`)하고 `ui/main_window.py`의
  `_show_translated_error()`가 `self.translator.tr(f"error.{code}", ...)`로 그 순간의 UI 언어에 맞게
  번역해 표시한다. `code`가 없는(분류되지 않은) 오류는 기존처럼 원본 메시지를 그대로 보여준다.
- **웹소켓 포트 충돌 — 낙관적 이벤트 발행 버그 수정**: 리팩토링 전 `core/ws_server.py`는
  `serve_forever()`를 `asyncio.create_task()`로 fire-and-forget 실행하고, `core/bridge.py`는 태스크를
  "생성만" 한 직후 바로 `"server_started"` 이벤트를 emit했다 — 즉 **실제 바인딩이 성공했는지 확인하기도
  전에** GUI에 "실행 중"이라고 알리는 잠재적 버그가 있었다. M7에서 `ArtisanWebSocketServer`를
  `start()`/`stop()`/`is_running` 방식으로 다시 설계해(`websockets.serve()`를 직접 `await`하면 accept
  루프는 이벤트 루프의 일반 소켓 처리로 저절로 유지되므로 "영원히 도는" 태스크 자체가 필요 없다는 것도
  확인함), `core/bridge.py::start_server()`가 **실제 바인딩 완료를 기다린 뒤에만** `"server_started"`를
  발행하도록 고쳤다. 포트 충돌(`OSError`)은 실제로 같은 포트에 두 개의 `RoasterBridge`를 바인딩시켜
  재현 검증했다(모킹이 아님).
- **그레이스풀 종료**: M4~M6에서 이미 `WM_DELETE_WINDOW` → `bridge.shutdown()`(BLE 명시적 해제 +
  서버 정지) → `AsyncWorker.stop()`(데몬 스레드 join) → `destroy()` 순서가 갖춰져 있었다. M7에서는
  (a) `MainWindow._on_close()`에 `_closing` 가드를 추가해 중복 호출을 안전한 no-op으로 만들고,
  (b) `AsyncWorker.stop()`이 `Thread.join(timeout)`이 타임아웃될 경우(스레드가 여전히 살아있는 경우)
  경고 로그를 남기도록 보강했다 — `daemon=True`이므로 프로세스 종료 시 강제 정리되어 실제 좀비/행은
  없지만, "그레이스풀하게 못 끝났다"는 사실이 로그에 남아야 진단 가능하다는 취지.
- **테스트 중 발견한 두 가지 실수 (둘 다 애플리케이션 코드가 아니라 테스트 코드의 문제)**:
  1) `BleakBluetoothNotAvailableError`는 `(msg, reason)` 두 인자가 **필수**인데, 테스트 픽스처가
     `reason` 없이 생성하려다 실제로는 `TypeError`가 발생해 의도한 분기가 아닌 제네릭 `except Exception`
     분기로 빠진 것을 발견 → bleak 소스를 다시 확인해 `BleakBluetoothNotAvailableReason.POWERED_OFF`를
     추가해 수정.
  2) `tests/test_app.py`의 `FakeMainWindow.mainloop()`이 즉시 반환하는 스텁이다 보니, 실제 앱이라면
     `mainloop()`이 세션 내내(수 분~수 시간) 블로킹되어 있을 시간 동안 `worker.submit(bridge.start_server())`가
     여유롭게 완료되는 것과 달리, 테스트에서는 `main()` 반환 직후 곧바로 종료 시퀀스가 실행되어 아직
     바인딩 중이던 태스크가 루프 종료와 함께 파괴되는("Task was destroyed but it is pending!") 경합이
     드러났다. 실제 사용 환경에서는 발생할 수 없는(창이 실제로 열려 있는 한 절대 이 타이밍에 닫히지 않는)
     테스트 전용 경합이라고 판단해, 테스트에 짧은 대기를 추가해 해결했다(프로덕션 코드 변경 없음).
- **검증**: 단위 테스트 8개 신규 추가(총 131개, `py -m pytest tests/ -q`, 3회 연속 안정 통과, 경고 없음) +
  실제 GUI(`MainWindow`)를 3개의 독립된 프로세스로 나누어(같은 프로세스에 customtkinter `CTk` 루트를
  두 개 이상 만들면 불안정하다는 M5의 교훈을 그대로 적용) 각각 실측: (1) 블루투스 꺼짐 시뮬레이션 →
  콘솔에 한/영 병기 로그 + GUI에 선택 언어로 번역된 오류 문구 표시, 크래시 없음. (2) 실제로 같은 포트에
  두 번째 `RoasterBridge`를 바인딩 시도 → 콘솔에 한/영 병기 로그 + GUI에 포트 번호가 포함된 번역 문구
  표시, 첫 번째 인스턴스는 전혀 영향받지 않음. (3) 창을 두 번 연속 닫아도 두 번째 호출이 안전하게
  no-op으로 처리됨을 확인.

### M8 구현 노트

- **빌드 방법**: 프로젝트 루트에서 `pip install -e ".[dev]"`(또는 `pip install -r requirements.txt`
  후 `pip install pyinstaller`) → `pyinstaller build.spec`. 결과물은 `dist/SandboxArtisanBridge.exe`
  하나뿐(onefile), 파이썬이 설치되지 않은 Windows 머신에서도 그대로 실행 가능하다.
- **`pyinstaller-hooks-contrib`**: `pip install pyinstaller`가 자동으로 이 패키지도 함께 설치한다
  (PyInstaller 6.x의 정식 의존성). 여기에 `hook-customtkinter.py`/`hook-bleak.py`/`hook-websockets.py`가
  이미 포함되어 있어 빌드 로그에서도 자동 적용되는 것을 확인했다. 다만 검수진 요구사항대로 **자산은
  `build.spec`에서 `collect_data_files("customtkinter")`를 직접 호출**해 명시적으로 `datas`에 포함시켰다
  — 이렇게 하면 나중에 누군가 `pyinstaller-hooks-contrib` 없이 순수 `pyinstaller`만으로 빌드하더라도
  자산 누락이 재현되지 않는다(하나의 self-contained spec 파일로 유지).
- **WinRT 히든임포트 — bleak 소스에서 정확히 확인**: `bleak/backends/winrt/{scanner,client}.py`를 grep해
  실제로 import하는 `winrt.system`, `winrt.windows.devices.bluetooth`(+`.advertisement`,
  `.genericattributeprofile`), `winrt.windows.devices.enumeration`, `winrt.windows.devices.radios`,
  `winrt.windows.foundation`(+`.collections`), `winrt.windows.storage.streams` 를 `hiddenimports`에
  나열했다. `winrt`는 런타임에 동적으로 프로젝션되는 네임스페이스 패키지라 PyInstaller의 정적 import
  분석이 스스로 따라가지 못하기 때문이다 — 이 목록이 빠지면 `import bleak`은 성공해도 실제 스캔/연결
  시도에서 `ModuleNotFoundError`가 난다.
- **메타데이터**: `version_info.txt`(PyInstaller 전용 VSVersionInfo 스크립트, 실제 `.rc`/`.res` 아님)에
  `ProductName`/`FileDescription`을 정확히 `"Sandbox Smart R1 - Artisan Bridge"`로 설정.
- **스크린샷 검증 중 발견한 실제 버그 1건 (수정 완료)**: 패키징된 exe를 실제로 띄워 화면을 캡처해 보니
  `status_panel`의 오류 표시 라벨이 시작하자마자 문자 그대로 `"CTkLabel"`을 보여주고 있었다.
  `CTkLabel`은 `text` 인자를 생략하면 기본값이 리터럴 문자열 `"CTkLabel"`이며, 이 라벨만 유일하게
  `_render()`가 초기화하지 않고 `show_error()`/`clear_error()` 호출 시에만 텍스트가 설정되는 위젯이라
  발생한 코스메틱 버그였다. `.cget("text")` 값만 검사하는 자동 테스트로는 "특정 상태 발생 후"만
  확인했지 "생성 직후 초기 상태"는 아무도 검사하지 않아 놓쳤던 부분 — 스크린샷 기반 육안 검증의 가치를
  보여준 사례. `ctk.CTkLabel(..., text="", ...)`로 수정하고 회귀 테스트를 추가했다.
- **검증**: 단위 테스트 1개 신규 추가(총 **132개**, `py -m pytest tests/ -q` 통과) + 실제 패키징된
  `.exe`를 두 번 빌드(버그 수정 전/후)하며 다음을 전부 실측 확인:
  - `Get-Process`로 확인 시 콘솔 창 없이 GUI 창만 뜸(타이틀 "Sandbox Smart R1 - Artisan 브리지").
  - `(Get-Item ...).VersionInfo`로 ProductName/FileDescription이 정확히 표시됨.
  - 로그 파일(`~/.sandbox_bridge/logs/`)에 정상 부팅→**실제 BLE 스캔으로 주변 기기 11대 탐지**(bleak+winrt
    자산이 실제로 정상 작동함을 증명)→자동 연결 폴백→그레이스풀 종료까지 전체 라이프사이클이 기록됨.
  - `pygetwindow`+`pyautogui`로 실제 OS 마우스 이벤트를 보내 "?" 아이콘에 호버 → 툴팁이 올바른 한국어
    문구로 표시됨을 스크린샷으로 확인, 자동 연결 토글을 실제 클릭 → 스위치가 시각적으로 꺼지고
    `settings.json`에 `autoconnect_enabled: false`로 즉시 영속화됨을 확인.
  - 창을 정상 종료(`CloseMainWindow`) 후 관련 프로세스가 전부 사라짐(좀비 없음) 확인.
  - (참고) 실제 Bluetooth 하드웨어가 있는 이 머신에서 자동 연결이 실제 스캔을 수행해 우연히도 정확한
    수준까지 실측이 이루어졌으나, 로스터기 실기와의 페어링 자체는 여전히 실제 하드웨어 보유 시
    사용자가 최종 확인해야 하는 항목이다.

---

## 3-1. M9 — 제어 불가 문제 해소 + 하드웨어 안전 규약 (2026-08-20 재계획)

> 근거: claude.md 6~8장(2026-08-20 Antigravity 검수 승인). 참고 레포 재분석 + 실기 검증 기록 종합 결과,
> "온도 연동은 되나 열·드럼 제어 불가"의 근본 원인은 (a) R1 펌웨어의 세션 요구사항(HPSTART/HSTART
> 세션 안에서만 액추에이터 반영)과 (b) Artisan 측 이벤트/슬라이더 설정 누락·오기(CHARGE→HSTART 매핑,
> Air 슬라이더의 와이어 명령이 FAN이 아니라 DRAW)로 확정되었다. 코드 프로토콜 계층은 이미 참고 구현과
> 동등 이상이므로, M9는 **브리지 측 보정 + 안전 규약 + 사용자 설정 UX**에 집중한다.

### 선행 정정 사항 (본 문서의 기존 서술 중 폐기·대체되는 것)
- §"참고 구현에서 파악한 핵심 프로토콜"의 "heat/fan/drum/light 0-100" 표기에서 **fan의 실제 와이어
  명령은 `FAN`이 아니라 `DRAW`다** (claude.md 6.1). 이하 모든 구현·문서에서 DRAW로 통일한다.
- M6의 "DROP/OFF → COOLING 자동 매핑"은 **M9-1의 `HSTOP` → `COOLING` 순차 시퀀스로 대체**된다
  (COOLING 단독 전송은 로스팅 세션 정지 절차가 생략됨 — 안전 결함).

### M9-1 — DROP/OFF 안전 시퀀스 수정 (`core/bridge.py`)
- `handle_artisan_command`의 안전장치를 `COOLING` 단독 전송에서 **`HSTOP` 전송 → `COOLING` 전송**
  순차 처리로 변경. 연속 BLE 명령 간 **150ms 인터벌**(검수 권장 100~200ms)을 명령 큐 소비층
  (`command_processor`)에 일반 규칙으로 추가해 패킷 드롭을 방지한다.
- Artisan이 `COOLING`을 직접 보내는 경우(COOL END)는 현행대로 그대로 통과.
- 검증: `pushMessage:"DROP"` 수신 → BLE write 순서가 정확히 `b"HSTOP"`, `b"COOLING"`인지,
  간격이 150ms 이상인지 단위 테스트.

### M9-2 — FAN→DRAW 별칭 전처리 계층 (`core/bridge.py` 또는 `core/protocol.py`)
- 수신 `pushMessage`의 첫 토큰이 정확히 `FAN`(대소문자 무시)이면 `DRAW`로 치환 후 기존 경로로 전달.
  부분 문자열 오탐 금지(예: `FANCY` 불가) — M6 안전장치와 동일한 "정확 일치" 원칙.
- 검증: `"FAN 40"` → `b"DRAW"+bytes([40])`, `"FAN 40.0"`(Artisan float) → 동일, `"DRAW 40"` 무변경.

### M9-3 — 세션 상태 추적 + HPTEMP 자동 폴링 (`core/models.py`, `core/ble_controller.py`)
- `RoasterState`에 세션 상태 필드 추가(`idle / preheating / roasting / cooling`) — 판정 근거:
  브리지가 보낸 명령(HPSTART/HSTART/HSTOP/COOLING)과 수신 프레임 phase(PT/CT/CL)의 조합.
- 폴링 태스크: BLE 연결 중 **최근 3초 내 수신 온도 프레임이 없을 때만 2초 주기로 `HPTEMP` 전송**.
  세션 활성(프레임 스트리밍 중)에는 상태 플래그로 즉시 대기 진입(검수 권장 — 스트리밍과 충돌 방지).
- 검증: 가짜 클라이언트로 "프레임 없음 → 폴링 발생", "PT 프레임 수신 중 → 폴링 중단" 양쪽 단위 테스트.

### M9-4 — 과열 가드레일 (`core/bridge.py`)
- 수신 ET 또는 BT ≥ **250°C** 시 즉시 `HSTOP` → `COOLING`(150ms 인터벌) 전송 + `ControllerEvent`
  (code=`overheat_emergency`)로 GUI에 비상 정지 사유 표시. 중복 발동 방지 래치 포함(냉각 진입 후 재무장).
- 검증: 249°C에서 미발동 / 250°C에서 정확히 1회 발동 단위 테스트.

### M9-5 — Artisan 이탈 시 안전 냉각 (`core/bridge.py`, `core/ws_server.py`)
- 로스팅 세션 중(`roasting` 상태) Artisan WS 클라이언트 수가 0인 상태가 **30초 지속**되면
  자동 `HSTOP` → `COOLING` + GUI 경고(code=`artisan_lost_safety_cooling`). 30초 내 재접속 시 해제.
- `ws_server`에 클라이언트 접속/이탈 알림 콜백 추가(현재는 내부 set으로만 관리).
- 검증: 가짜 시간 진행(짧은 타임아웃 주입)으로 발동/재접속 해제 양쪽 단위 테스트.

### M9-6 — 긴급 정지 버튼 (`ui/status_panel.py` 또는 `ui/main_window.py`)
- 항상 접근 가능한 **긴급 정지** 버튼(적색, 한/영 i18n). 동작: `PREHEAT_STOP` + `HSTOP` → `COOLING`.
  "GUI에 수동 제어 없음" 원칙의 명시적 예외(안전 장치, claude.md 8.5).
- 검증: 클릭 시 백그라운드 루프로 정확한 명령 시퀀스 제출 단위 테스트 + 실행 화면 확인.

### M9-7 — Artisan 설정 접근성 (프리셋 + 가이드)
- Artisan 설정 파일(`Sandbox_R1.aset`) 포맷 조사 후 claude.md 6.3~6.4 전체 매핑(WebSocket 포트,
  getData/BT/ET 노드, 샘플링 2초+HPTEMP, START/CHARGE/DROP/OFF/COOL END 버튼, DRAW/DRUM/HEAT 슬라이더,
  Celsius)을 담은 프리셋을 제작·번들링. **포맷 재현이 불확실하면 폴백 확정**: GUI 내 단계별 설정
  가이드 화면(복사 가능한 명령 문자열 제공) + README 스크린샷 문서로 동일 정보를 제공한다.
- 검증: 실제 Artisan 4.x에 프리셋 로드(또는 가이드대로 수동 설정) 후 6.3의 절차로 연동 확인.

### M9-8 — 문서·표기 정리
- plan.md/README/코드 주석의 `FAN` 표기 정정, 기본 포트 8080 단일 안내(저장된 사용자 설정 존중),
  claude.md 6.3의 사용자 로스팅 절차(서버 기동→ON→START(예열)→CHARGE→슬라이더→DROP→COOL END)를
  README에 사용자 문서로 반영.

### M9 구현 노트 (2026-08-20 — 소프트웨어 구현 완료 ✅, 실기 검증 대기)

- **구현 완료**: M9-1~M9-8 전 항목 구현(실기 필요 항목 제외). 계획 검수는 Antigravity 승인
  (claude.md 6~8장, 본 M9 섹션 모두 '판정: 승인'), 구현은 Sonnet 에이전트 2단계
  (코어 M9-1~5 → UI/문서 M9-6~8)로 수행. 테스트 **166 → 188개, 전부 통과**(3회 연속 안정).
- **코어**: `_write()` 계층에 모든 BLE 명령 공통 150ms 최소 인터벌; DROP/OFF →
  `_force_safety_cooling()`(HSTOP→COOLING) 공용 헬퍼; `protocol.apply_fan_alias()`(FAN→DRAW 정확
  일치 치환); `RoasterState.session`(idle/preheating/roasting/cooling, note_command/note_phase로
  판정 — HT 프레임은 세션 판정에서 의도적으로 제외해 HPTEMP 폴링이 세션 시작으로 오인되지 않게 함);
  `temperature_poll_loop()`(3초 무프레임 시 2초 주기 HPTEMP, 파라미터 주입 가능); 과열 래치
  (250°C, 1회 발동 후 정상화 시 재무장); `ws_server.on_client_change` 콜백 + 로스팅 중 클라이언트
  0명 30초 워치독(`artisan_lost_safety_cooling`).
- **UI/문서**: `bridge.emergency_stop()` 공개 코루틴(PREHEAT_STOP + HSTOP→COOLING) + status_panel의
  상시 노출 적색 긴급 정지 버튼(확인 대화상자 없음 — claude.md 8.5, 긴급 장치); `main_window`의
  `_show_translated_error`를 하드코딩 if/elif에서 제네릭 `error.{code}` 조회로 리팩토링;
  `ui/setup_guide.py` 신설(단계별 Artisan 설정 가이드 창, 명령 문자열 클립보드 복사 버튼, 한/영);
  `README.md` 신설(전체 Artisan 매핑 표·로스팅 절차·안전 기능); `docs/ARTISAN_SETUP.md`의 낡은
  `FAN {}` 예시를 `DRAW {}`로 정정(문서화되어 있던 바로 그 버그). `.aset` 프리셋은 계획된 폴백대로
  이번 범위에서 제외하고 README 후속 과제로 기록.
- **구현 중 발견·수정한 기존 버그 2건**: (1) `RoasterController.connect()`가 이전 `disconnect()`
  후 `running=True`를 복구하지 않아 재연결 시 command_processor가 즉시 종료되던 버그, (2) app.py에
  남아 있던 임시 DEBUG 로깅 라인(이전 세션 진단용 — 메모리에 "revert 필요"로 기록되어 있던 것) 제거.
- **패키징**: M9 반영 exe 재빌드(`pyinstaller build.spec`)는 본 노트 작성 시점에 수행.

### M9 실기 검증 체크리스트 (하드웨어 필요 — 최종 단계)
1. HPSTART 세션 → 예열 중 히터 실동작(기검증) → **CHARGE(HSTART) 후 HEAT/DRAW/DRUM 슬라이더 실반영 확인**
   (이전 세션에서 미확인으로 남은 항목).
2. DROP → HSTOP+COOLING 시퀀스에 장치가 정상 반응(드럼 정지·냉각 진입)하는지.
3. HPTEMP 자동 폴링으로 예열 전 온도가 GUI/Artisan에 갱신되는지.
4. 긴급 정지 버튼 실동작.

---

## 3-2. M10 — 실기 테스트 피드백 반영 (2026-08-26)

> 근거: M9 반영 exe로 실제 로스터기 테스트 완료(공기/드럼/버너 슬라이더 실동작 확인됨).
> 그 과정에서 사용자가 보고한 3가지 문제를 로그·설정 스크린샷으로 진단한 결과다.

### 문제 진단
1. **예열 목표온도 설정 불가 + 도달 알림 없음**: Artisan START 버튼에 `HPSTART 1200 170`이
   하드코딩돼 있어 사용자가 예열 온도를 바꿀 수 없고, 벤더 앱과 달리 목표 도달 시 투입(CHARGE)
   시점을 알려주는 알림이 없다.
2. **ET/BT 온도가 Artisan 화면에 미표시**: 코드 문제가 아니다. 브리지에 직접 `getData`를
   보내 `{"ET": 40, ...}` 정상 응답을 확인했다. 원인은 Artisan `시리얼 포트 설정 > 웹소켓 >
   입력` 탭의 입력1/2 마디(Node)·모드가 비어 있던 것 — 가이드 보강만 필요.
3. **쿨링 오작동(안전 최우선)**: "쿨링 종료"/"꺼짐"을 눌러도 쿨링이 멈추지 않고 팬이 점점
   세게 재가동해 결국 전원을 직접 차단해야 했다. **원인**: `ui/setup_guide.py`가 DROP에
   브리지 안전 토큰(`"DROP"`) 대신 와이어 명령 `HSTOP`을, OFF/COOL END에 브리지 안전 토큰
   (`"OFF"`) 대신 와이어 명령 `COOLING`을 직접 보내도록 안내하고 있어, `core/bridge.py`의
   안전망(`handle_artisan_command`)이 애초에 발동하지 못했다. `COOLING`은 냉각을 "시작"하는
   명령이므로 이미 냉각 중에 재전송하면 냉각이 처음부터 재시작된다 — 관찰된 증상과 정확히 일치.

부가로 로그 조사에서 두 가지 잠재 버그 발견: (C-1) BLE 돌발 단절 후 `temperature_poll_loop`/
`command_processor`가 죽지 않고 계속 돌며 죽은 커넥션에 쓰기를 시도(실측: 단절 7분 뒤 쓰기
실패 로그), (C-2) `_run_preheat`가 이벤트를 전혀 발행하지 않고 연결 여부 확인 없이 write.

### M10-1 — 예열 목표온도 설정 + 도달 알림
- `config/settings.py`: `preheat_target_c: int = 170`(60~230°C 클램프, `from_dict` 목록에도
  추가 — 누락 시 조용히 로드 실패하는 기존 함정). `settings_panel.py`에 최초의 숫자 입력
  위젯(`CTkEntry`, 커밋 시 유효성 검사, 실패 시 조용히 이전 값 복원). `main_window.py`에서
  변경 시 저장 + `worker.submit(bridge.set_preheat_target(value))`로 실행 중 브리지에도 반영.
- `core/bridge.py::handle_artisan_command`: Artisan이 인자 없는 `"PREHEAT"`(정확 일치,
  `"PREHEAT_STOP"`과 혼동 금지)를 보내면 `f"PREHEAT {self.preheat_target_c}"`로 재작성 후
  기존 경로로 전달(그대로 두면 `parse_preheat_request`가 `len(parts)<2`로 실패해 와이어에
  `b"PREHEAT"`가 그대로 나가는 잠재 버그였음). 명시적 `"PREHEAT 200"`은 변경 없이 통과.
- `core/ble_controller.py::_run_preheat`: `preheat_done` set 시점(소크 시작 전, 벤더 앱 알림
  시점과 동일)에 `ControllerEvent(kind="preheat_target_reached", message=target)` 발행,
  타임아웃 시 `ControllerEvent(kind="error", code="preheat_timeout", ...)` 발행(claude.md 8.6
  요구사항이 지금까지 미구현이었음 — 이번에 충족).
- `utils/sound.py` 신설: `notify()` — Windows `winsound`(표준 라이브러리, import를 try/except로
  감싸 비-Windows 안전) 우선, 실패 시 `widget.bell()` 폴백. UI 스레드 논블로킹(`after()`로
  반복), 모든 예외는 내부에서 흡수(오디오 장치 없어도 절대 크래시 안 함), 테스트에서
  monkeypatch 가능해야 함.
- `status_panel.py`: 에러 라벨과 별도의 알림(notice) 표시용 라벨/메서드(`show_notice`/
  `clear_notice`) 신설. `main_window.py`에 `preheat_target_reached` 분기 추가 → 알림 표시 +
  소리.

### M10-2 — 쿨링을 확실히 멈추는 체계 (안전 최우선)
- **Artisan 가이드 수정(근본 원인 제거)** — `ui/setup_guide.py`의 버튼 명령을 전부 가상
  토큰으로 변경:

  | 버튼 | 기존(문제) | 수정 후 |
  |---|---|---|
  | START | `send({"pushMessage":"HPSTART 1200 170"})` | `send({"pushMessage":"PREHEAT"})` |
  | CHARGE | `send({"pushMessage":"HSTART"})` | 변경 없음(실제 와이어 명령) |
  | DROP | `send({"pushMessage":"HSTOP"})` ← 안전망 미발동 원인 | `send({"pushMessage":"DROP"})` |
  | OFF | `send({"pushMessage":"COOLING"})` ← 재가동 버그 원인 | `send({"pushMessage":"OFF"})` |
  | COOL END | (기존에 별도 행 없음) | `send({"pushMessage":"COOLING_STOP"})`(신규) |
  | 슬라이더 3종 | 변경 없음(실기 검증 완료) | 변경 없음 |

- **`core/bridge.py::handle_artisan_command` 세션 인지형 재설계**:
  - `DROP`: 항상 `HSTOP`→`COOLING` 강제(기존 동작 유지).
  - `OFF`: `preheating`/`roasting` 중이면 DROP과 동일하게 강제 냉각. `cooling` 중이면
    `COOLING`을 또 보내지 않고 **`HSTOP`만** 전송(쿨링 정지). `idle`이면 방어적으로 `HSTOP`만.
  - **`COOLING_STOP`(신규 토큰)**: 세션 무관 항상 `HSTOP`만(`_force_safety_cooling`을
    `also_cool` 매개변수로 확장하거나 형제 헬퍼 신설).
  - Artisan이 `COOLING`을 직접 보내는 경로는 현행대로 통과.
  - > **하드웨어 가정(실기 검증 1번 필요)**: `HSTOP`이 진행 중인 쿨링도 정지시킨다는 전제
    > (참고 레포 DEBUG.md는 HSTOP을 "Stop the roaster"로 설명). **드럼을 비운 상태로 먼저
    > 검증**하기 전엔 원두로 사용하지 않는다.
- **GUI "쿨링 정지" 버튼**: 긴급정지와 동일한 예외 규칙으로 `status_panel.py`에 추가(Artisan
  없이도 브리지에서 직접 정지 가능).
- **50°C 자동 정지(벤더 앱 동일 기능)**: `cooling_auto_stop_c: int = 50` 설정 추가.
  `core/bridge.py`에서 온도 이벤트의 `reading.phase == "CL"`을 이용해 쿨링 진입 시각 기록 →
  최소 10초 그레이스 기간이 지난 뒤, 임계값 이하 판독이 **연속 3회 이상**(디바운스) 수신돼야
  `HSTOP` + `ControllerEvent(kind="cooling_complete")`를 발행(latch로 중복 방지, 다음
  COOLING/COOLING_STOP 시 재무장). 임계값 초과 판독이 한 번이라도 들어오면 연속 카운터를
  즉시 0으로 리셋. 그레이스 기간은 쿨링 시작 직전의 오래된 저온 판독값으로 인한 즉시
  오발동을 막기 위함이고, 3회 디바운스는 **센서/통신 노이즈 1회 글리치로 인한 조기 정지**를
  막기 위함이다(Antigravity 검수 필수 보완 사항 — 고온 원두가 든 드럼에서 팬이 조기 정지되면
  축열 위험이 있다는 지적을 반영).

### M10-3 — 실기 조사로 드러난 버그 수정
- **C-1**: `core/bridge.py`의 `_emit`이 `kind="disconnected", message="unexpected_disconnect"`
  를 받으면(컨트롤러의 event_sink가 바로 브리지의 `_emit`이므로 이미 이 경로로 들어옴) 기존
  `_cancel_task` 헬퍼로 `_temp_poll_task`/`_artisan_lost_task`를 정리(정상 `disconnect()`가
  하는 정리를 돌발 경로에서도 동일하게 수행). `RoasterState.session`을 `idle`로 리셋하고
  브리지의 과열/쿨링 래치도 리셋(그렇지 않으면 재연결 후 이전 세션이 고정돼 워치독/쿨링
  로직이 오판할 수 있음).
- **C-2**: `_run_preheat`의 소크 재시도 `_write` 호출 앞에 `is_connected` 가드 추가.
  `asyncio.create_task`로 생성된 프리히트 태스크에 완료 콜백을 달아 예외를 로그에 남김(지금
  까지 완전히 버려지고 있었음).

### M10-4 — 진단 로깅 보강
- `process_command`에서 전송되는 모든 명령을 로그(HPTEMP 폴링은 DEBUG로 낮춰 2초 주기 스팸
  방지 — 원문 토큰 단계에서 판별해야 하므로 `_write`가 아닌 `process_command`에서 로그).
- `ws_server`에서 Artisan이 보낸 `pushMessage`를 INFO로 로그(현재는 DEBUG 전체 덤프뿐이라
  기본 INFO 레벨에서 아무것도 안 남아 이번 실기 조사에서 로그가 거의 무용했음).
- 폴링 루프에 카운터를 두어 약 30초마다 "session=… ET=… BT=…" 요약을 INFO로 남김.
- `SANDBOX_BRIDGE_DEBUG=1` 환경변수로 DEBUG 레벨 전환(`utils/logging_setup.py`).

### M10-5 — 문서 동기화
- `ui/setup_guide.py`: M10-2의 새 매핑 + COOL END 전용 행 추가 + 강조 안내 2건: (1) 웹소켓
  입력1 마디=BT/입력2 마디=ET/모드=C 필수(문제 2 원인), (2) "메세지 히스토리"의 투입/배출
  필드는 비워둘 것(사용자 환경에 `startRoasting`/`endRoasting`이 남아있던 것 발견).
- `README.md`: 매핑 표 갱신, 새 설정 2종 안내, "쿨링 정지" 버튼 안내, `SANDBOX_BRIDGE_DEBUG`
  진단 안내.
- `claude.md`: §6~8은 그대로 유지(이미 검수 승인된 확정 스펙), **§9 "M10 실기 피드백 보정"**
  신설(COOLING은 시작 명령이며 재전송 시 재가동됨, OFF/COOLING_STOP 세션 인지형 분기 등 명문화).

### M10 테스트 계획
- `tests/test_bridge.py`: DROP/OFF/COOLING_STOP × 세션상태 조합 테이블 테스트, 쿨링
  자동정지(그레이스 전/후·**디바운스 3회 미달 시 미발동·중간에 초과값 섞이면 카운터 리셋**·
  중복방지·재무장), 돌발 단절 시 태스크 취소+session 리셋, 바깥 `"PREHEAT"` 재작성(정확 일치)
  과 `"PREHEAT 200"` 통과. 기존 M9의 "OFF=DROP과 동일 취급" 테스트는 세션 인지형 분기로
  의도적으로 수정(수정 전 실제 테스트명 확인 후 반영).
- `tests/test_ble_controller.py`: 목표 도달/타임아웃 이벤트, 연결 끊긴 중 write 미시도,
  프리히트 태스크 예외 로그, HPTEMP DEBUG 레벨 확인.
- `tests/test_ws_server.py`: pushMessage 수신 INFO 로그(caplog).
- UI 테스트: notice 표시, 쿨링 정지 버튼(수동제어 금지 예외 목록에 추가), 설정 숫자 입력
  유효성, 갱신된 setup_guide 문자열, `sound.notify` monkeypatch(실패해도 예외 전파 안 됨).
- 전체 `py -m pytest tests/ -q` 통과가 완료 조건(188개 → 증가).

### M10 실기 검증 체크리스트 (가장 안전/저비용 순서)
1. **드럼을 비운 상태**로 쿨링 도중 `COOLING_STOP`(또는 새 브리지 버튼)으로 팬이 실제로
   멈추는지 확인 — 핵심 가정 검증, 통과 전엔 원두 사용 금지.
2. 그 상태에서 `COOLING`을 다시 보내면 재시작되는지(양방향 확인).
3. 쿨링을 끝까지 진행시켜 50°C에서 자동 `HSTOP`이 나가는지.
4. Artisan START(=`PREHEAT`)가 설정 패널에서 바꾼 목표온도를 실제로 쓰는지.
5. 목표온도 도달 시 브리지 GUI에서 소리+화면 알림이 뜨는지.
6. 로스터 전원을 강제로 끊어 돌발 단절 재현 → 5분 이상 지난 로그에 추가 쓰기 실패가 더는
   쌓이지 않는지.
7. Artisan 웹소켓 입력 노드 설정(입력1=BT/입력2=ET/모드=C) 수정 후 Artisan 자체 LCD에도 ET가
   표시되는지(코드 변경 없는 설정 재확인).

### M10 구현 노트 (2026-08-26 — 소프트웨어 구현 완료 ✅, 실기 검증 대기)

- **구현 완료**: M10-1~M10-5 전 항목 구현(실기 필요 항목 제외). 계획 검수는
  Antigravity 승인, 구현은 Sonnet 에이전트 2단계(코어 M10-1~M10-4 → UI/설정가이드/
  문서 M10-1 UI 부분·M10-2 UI 부분·M10-5)로 수행. 테스트 **240 → 266개, 전부
  통과**(pytest-xdist `--dist=loadfile` 설정 변경 없음).
- **코어(직전 단계에서 이미 완료됨, 이번 단계는 확인만)**: `RoasterBridge`에
  `preheat_target_c`/`cooling_auto_stop_c` 생성자 매개변수, `set_preheat_target()`/
  `stop_cooling()` 공개 코루틴, `handle_artisan_command`의 세션 인지형 DROP/OFF/
  COOLING_STOP/바깥-PREHEAT 처리, 50°C 자동정지(그레이스 10초+디바운스 3회),
  `_run_preheat`의 `preheat_target_reached`/`error.preheat_timeout` 이벤트,
  돌발 단절 시 태스크 취소+session 리셋(C-1)과 소크 재시도 연결 가드(C-2),
  `process_command`/`ws_server` INFO 로깅과 `SANDBOX_BRIDGE_DEBUG` 환경변수 —
  모두 코드를 직접 읽고 확인함. 실제로 확인해 보니 **`RoasterBridge`에
  `set_cooling_auto_stop()` 공개 코루틴이 없었고, `config/settings.py`에도
  `cooling_auto_stop_c` 필드가 없었으며, `app.py`가 `RoasterBridge` 생성 시
  두 설정값을 전혀 주입하지 않고 있었다** — 지시문이 예상한 그대로의 누락이었고,
  이번 단계에서 세 가지 모두 보완했다(아래 참고).
- **이번 단계에서 core에 보완한 것(범위를 벗어나는 게 아니라 누락분 보완)**:
  `config/settings.py`에 `cooling_auto_stop_c: int = 50` 필드 +
  `DEFAULT_COOLING_AUTO_STOP_C` 상수 + `from_dict` 목록 추가;
  `core/bridge.py`에 `async def set_cooling_auto_stop(value)`(30~80°C 클램프,
  `set_preheat_target`과 동일 패턴) 추가; `app.py`의 `RoasterBridge(...)` 생성부에
  `preheat_target_c=settings.preheat_target_c`,
  `cooling_auto_stop_c=settings.cooling_auto_stop_c` 배선.
- **UI**: `ui/settings_panel.py`에 앱 최초의 숫자 입력(`CTkEntry`) 두 개(예열
  목표온도 60~230°C, 쿨링 자동정지 30~80°C) — `<Return>`/`<FocusOut>` 커밋,
  실패 시 조용히 이전 값 복원(공유 헬퍼 `_commit_numeric_entry`), 두 콜백
  (`on_preheat_target_change`/`on_cooling_auto_stop_change`)을 `main_window.py`가
  설정 저장 + `worker.submit(bridge.set_preheat_target/set_cooling_auto_stop(...))`로
  배선. `ui/status_panel.py`에 에러와 분리된 `notice_label`
  (`show_notice`/`clear_notice`, 파란색 계열)과 새 **[쿨링 정지]** 버튼
  (`stop_cooling_button`, 긴급정지와 동일한 "안전장치 예외" 규칙, 앰버 계열 색상,
  `worker.submit(bridge.stop_cooling())`). `main_window._handle_event`에
  `preheat_target_reached`/`cooling_complete` 분기 추가 → `notice_label` 표시 +
  `sound.notify()`(실패 시 `self.bell()` 폴백).
- **버그 수정(이번 단계에서 발견)**: `main_window._show_translated_error`가
  `error.{code}` 템플릿에 `port=` 키워드만 넘기고 있었는데, M10-1이 추가한
  `error.preheat_timeout` 템플릿은 `{target}` 자리표시자를 쓴다 — 실기에서
  예열 타임아웃이 실제로 발생하면 에러 메시지를 렌더링하다가
  `str.format()`이 `KeyError`를 던져 그 자리에서 앱이 죽었을 것이다(문서에는
  없던, 코드를 직접 읽다가 발견한 결함). `port=`와 `target=`를 모두
  `event.message`로 넘기도록 수정해 해소(모든 템플릿이 안 쓰는 키워드는
  `str.format()`이 무시하므로 다른 템플릿에는 영향 없음).
- **`ui/setup_guide.py` — 이번 M10의 근본 원인 수정**: `_START_COMMAND`를
  `HPSTART 1200 170`에서 `PREHEAT`로, `_DROP_COMMAND`를 `HSTOP`에서 `DROP`으로,
  `_OFF_COMMAND`를 `COOLING`에서 `OFF`로 변경하고 신규 `_COOL_END_COMMAND`
  (`COOLING_STOP`) + `cool_end_row`(`_CommandRow`) 추가. 강조 안내 2건
  (`_notice()` 헬퍼, 볼드+앰버 배경 라벨) 추가: 웹소켓 입력1=BT/입력2=ET/모드=C
  필수, 메세지 히스토리 투입/배출 필드는 비워둘 것. `tests/test_ui_setup_guide.py`의
  기존 상수 참조 테스트를 새 값으로 갱신 + 신규 상수·안내에 대한 테스트 추가.
- **"수동 제어 위젯 없음" 고정 테스트 갱신**: `tests/test_ui_panels.py`와
  `tests/test_ui_main_window.py`의 forbidden-substring 스윕이 새 위젯들의
  정당한 텍스트("Stop Cooling", "Preheat Target (°C)", "Cooling Auto-Stop
  Temp (°C)")와 충돌해, 기존 예외 목록(`ignore_text_widgets`)에 정확히
  추가함(스윕의 본래 취지인 "Scale류 슬라이더 금지"는 그대로 유지 — 실제로
  스윕은 이번에도 새 슬라이더가 없음을 계속 확인한다).
- **i18n**: `settings.preheat_target_label`, `settings.cooling_auto_stop_label`,
  `status.stop_cooling_button`, `notice.preheat_target_reached`,
  `notice.cooling_complete`, `guide.event_cool_end_label`,
  `guide.notice_websocket_nodes`, `guide.notice_message_history` 등을 ko/en에
  동일한 키 집합으로 추가(`tests/test_i18n.py` 통과 확인). `guide.event_off_label`은
  기존의 "OFF / COOL END" 결합 문구를 "OFF" 단독으로 수정(COOL END가 별도
  행이 되었으므로).
- **문서**: `README.md`(3.4 표 갱신 + 안전 토큰 설명, 신규 3.7 절로 예열
  목표온도/쿨링 자동정지 설정 안내, 5장에 쿨링 정지 버튼·50°C 자동정지·예열
  알림 추가, 7장에 `SANDBOX_BRIDGE_DEBUG` 진단 안내, English Summary 동기화),
  `claude.md`(§6~8 무수정, 신규 §9 "M10 실기 피드백 보정" 추가 — 근본 원인,
  COOLING 재시작 특성, OFF/COOLING_STOP 세션 분기표, 50°C 그레이스+디바운스
  설계 근거, 예열 목표온도/알림 요구사항).
- **패키징**: 이번 단계에서는 `pyinstaller build.spec` 재빌드를 수행하지
  않음(실기 검증 전 소프트웨어 변경 단계이므로 M9와 동일하게 실기 검증 이후
  재빌드가 합리적 — 다음 단계 과제로 기록).

---

## 3-3. M11 — 정품 앱 BLE 캡처 기반 쿨링 프로토콜 정정 (2026-08-26)

> §10에서 정정됨: M10 구현 노트(위 §3-2 끝부분)가 언급한 "COOLING 재시작 특성"은 본 절에서
> 완전히 정정된다 — COOLING은 애초에 정품 앱이 보내는 명령이 아니었다.

### Context
M10 반영 exe로 실기 검증 중, "HSTOP이 진행 중인 냉각을 정지시킨다"는 핵심 가정을 확인하려
했으나 `HSTOP`도 `DRAW 0`도 팬 가동에 전혀 영향이 없었다(`LIGHT ON`은 정상 반영돼 통신 자체는
살아있었음). 로그를 보니 `COOLING` 전송 후 냉각 온도 프레임(`CL`)이 단 한 번도 오지 않았다 —
즉 냉각이 애초에 시작된 적이 없었다. 사용자가 안드로이드 정품 Sandbox Smart 앱의 Bluetooth
HCI 스누프 로그(버그 리포트로 추출)를 캡처해 실제 BLE 트래픽을 직접 파싱한 결과, **`COOLING`
이라는 와이어 명령은 정품 앱 트래픽에 단 한 번도 등장하지 않았다.** 참고 오픈소스
(jzarca01/artisan-sandboxsmart)의 문서 자체가 애초에 잘못된 정보였다. 실제 확인된 시퀀스:

```
HSTOP    (예열/로스팅 세션 종료)
COTIME   (파라미터 없는 명령 — 참고 레포에 전혀 없던 새 명령)
  → 응답: "CO" + 2바이트 정수 (항상 0x0e10=3600, 조건과 무관한 고정값으로 보임)
  → CL(냉각) 온도 프레임 스트리밍 시작
...
HSTOP    (다시 전송 → CL 프레임 스트리밍 정지 = 냉각 정지 확인)
```

즉 `HSTOP`이 진행 중인 냉각을 정지시킨다는 가정은 맞았다 — 브리지가 냉각을 `COOLING`으로
"시작"하려던 것 자체가 애초에 잘못이었을 뿐이다. 캡처에서 4번의 시도 중 3번은 냉각이 시작
안 됐고 1번만 성공했는데, 성공 시도만 직전 여열로 온도가 73→92°C였고 실패한 3번은 25~60°C
였다 — 온도가 충분히 높아야 `COTIME`이 냉각을 트리거하는 것으로 보이나 정확한 임계값은
미확정이다(시도3은 60°C까지 올랐는데도 실패). 이 불확실성은 안전과 무관하다(실전 드롭 온도는
항상 100°C 이상).

### M11-1 — `core/bridge.py`
1. `_send_hstop_sequence(also_cool=True)`의 `add_command("COOLING")`을 `add_command("COTIME")`
   로 교체 — DROP/OFF(활성 세션)/과열가드/Artisan이탈워치독/긴급정지의 냉각 시작 전송을
   전부 커버(구조 그대로 재사용).
2. `handle_artisan_command`의 `normalized == "COOLING"` 직접 패스스루 분기(존재하지 않는
   명령을 그대로 와이어에 흘려보내던 버그)를 제거하고, 리터럴 `"COOLING"`을 `"OFF"`와 동일한
   세션 인지형 안전 분기로 합류(M10 이전 낡은 Artisan 설정에 대한 방어책 — 안전 토큰만
   노출한다는 원칙과 일치).
3. 관련 로그·독스트링의 "HSTOP -> COOLING" 표기를 "HSTOP -> COTIME"으로 정정,
   `_force_hstop_only`의 "COOLING 재전송 시 재시작"이라는 근거를 "COOLING은 애초에 실재하지
   않는 명령이었다"로 교체.

### M11-2 — `core/models.py`
`_COMMAND_SESSION`의 `"COOLING": "cooling"`을 `"COTIME": "cooling"`으로 교체. 낙관적 세션
갱신 설계(M9)는 그대로 유지.

### M11-3 — `core/ble_controller.py`
`add_command`의 `if upper == "COOLING": self.state.bt = None`을 `"COTIME"` 기준으로 교체.

### M11-4 — `ui/setup_guide.py`
기능적 변경 없음(COOL END는 이미 `"COOLING_STOP"` 브리지 토큰을 보냄) — 모듈 독스트링의
근거 설명만 정정.

### M11-5 — 문서 정정
- `claude.md`: §6.1/6.2/6.3/7.2(참고 레포 분석 당시 근거, 보존)에 인라인 정정 표시만 추가.
  §9.2/9.3/9.5(오늘 같은 날 작성분)는 직접 정정(COOLING→COTIME 인과관계, 하드웨어 가정을
  "확인된 사실"로 승격). 신설 §10에 캡처 방법·확인된 시퀀스·미확정 임계값을 명문화.
- `README.md`: 잘못된 서술 4곳(COOLING 재전송 재시작, 안전망 우회 설명 등)을 COTIME 기준으로
  교정.

### M11 테스트 계획
- `tests/test_bridge.py`: `[b"HSTOP", b"COOLING"]` 단언들을 `[b"HSTOP", b"COTIME"]`로 교정.
  리터럴 COOLING 패스스루를 검증하던 테스트는 "OFF와 동일 처리"를 검증하도록 재작성. 쿨링
  자동정지 재무장 테스트의 트리거 토큰을 COTIME/OFF 경로로 갱신.
- `tests/test_ble_controller.py`: BLE 쓰기·세션 매핑·BT 리셋 테스트를 COTIME 기준으로 교정.
- `tests/test_ui_setup_guide.py`: "와이어 명령 직접 노출 금지" 검사는 그대로 유지(이 테스트가
  애초에 이 버그를 잡을 수 있었다는 점을 주석으로 남김).
- `tests/test_protocol.py`: COOLING을 예시로 쓰던 5개 테스트를 COTIME으로 교체. `COTIME` 응답
  프레임(`"CO"` + 2바이트, 예: `b"CO\x0e\x10"`)이 `parse_temperature`에서 PT/CT/CL/HT 어느
  프리픽스와도 안 맞아 `None`을 반환(= `ble_controller`에서 DEBUG 레벨 "Unrecognized
  notification frame"으로만 로그되고 크래시·오작동 없음)하는지 검증하는 테스트를 명시적으로
  1건 추가(Antigravity 검수 권장 사항 — 기존 파서 구조상 이미 안전하지만 회귀 방지용으로 고정).
- 전체 `py -m pytest tests/ -q` 통과가 완료 조건(266개 → 변경).

### M11 실기 검증 체크리스트
1. 빈 드럼+완전 냉각 상태에서 `HSTOP`→`COTIME` 후 CL 프레임 여부 확인(저온에서 안 와도
   정상, 안전 문제 없음).
2. 충분히 데운 뒤 같은 시퀀스로 실제 CL 프레임 스트리밍 여부를 로그로 확인하고, **동시에
   팬의 실제 회전음·바람 배출을 육안·청각으로 교차 확인**(소프트웨어 로그만으로 판단하지 않음).
3. 냉각 중 `COOLING_STOP`/쿨링 정지 버튼으로 `HSTOP`만 전송돼 팬이 실제로 멈추는지 로그와
   **청각(팬 소리 정지) 양쪽으로** 확인.
4. 50°C 자동정지가 실전 냉각에서 끝까지 발동하는지, 발동 시점에 팬이 실제로 멈추는지 확인.
5. Artisan DROP/CHARGE/COOL END 전체 절차 종단 간 확인.

### M11 구현 노트 (2026-08-26)

- 계획서 그대로 구현했다. `core/bridge.py`/`core/models.py`/`core/ble_controller.py`
  세 곳의 리터럴 `"COOLING"`을 `"COTIME"`으로 교체했고, `handle_artisan_command`의
  리터럴 `"COOLING"` 직접 패스스루 분기를 제거해 `if normalized in ("OFF", "COOLING")`
  형태로 `"OFF"`의 세션 인지형 분기에 합류시켰다(로그에는 `command` 원문을 그대로
  남겨 어느 토큰이 왔는지 구분 가능하게 유지).
- 테스트 재작성 범위가 계획서 지시보다 약간 넓어졌다: 리터럴 COOLING 패스스루를
  검증하던 두 테스트(`test_handle_artisan_command_cooling_itself_passes_through_
  normally`, `test_handle_artisan_command_cooling_passthrough_still_reaches_wire`)
  뿐 아니라, "쿨링 자동정지 재무장"을 리터럴 `handle_artisan_command("COOLING")`
  직접 트리거로 검증하던 두 테스트(`test_cooling_auto_stop_rearms_after_a_fresh_
  cooling_cycle`이 그중 하나)도 함께 갱신이 필요했다 — COOLING이 더 이상 독립
  경로가 아니므로, `bridge.state.session = "roasting"`을 먼저 설정해 OFF 분기의
  "활성 세션" 쪽 경로를 타도록 만들어 재무장을 검증했다(계획서의 "COTIME 경로
  (직접 트리거) 또는 OFF 경로로 갱신" 지시 중 후자를 리터럴 COOLING에 적용한
  형태). `test_cooling_auto_stop_rearms_via_safety_net_cooling_too`(DROP 경로)는
  그대로 유효했으므로 어서션 문자열만 COTIME으로 교정했다.
- `core/protocol.py` 자체는 계획서 지시대로 변경하지 않았다(순수 인코딩/파싱
  함수는 명령 이름에 의미를 두지 않으므로 COOLING/COTIME 어느 쪽이든 동일하게
  동작한다) — 다만 그 테스트 파일(`tests/test_protocol.py`)의 COOLING 예시들은
  전부 COTIME으로 교체했고, COTIME 응답 프레임이 `parse_temperature`에서 안전하게
  `None`을 반환하는 회귀 테스트를 추가했다.
- `ui/main_window.py`의 `auto_cooling` 이벤트 로그 라인이 "COOLING"이라는 문구를
  담고 있어("Roaster safety net triggered COOLING") 계획서 범위(4개 핵심 모듈)에는
  없었지만 함께 정정했다 — 실제 와이어 명령이 아니라 로그 문구였을 뿐이지만, 향후
  진단 로그를 읽을 사람이 "COOLING"을 실재하는 명령으로 오인하지 않도록 "forced a
  cooling cycle"로 바꿨다. 사용자 노출 i18n 문자열에는 애초에 "COOLING"이 없었음을
  최종 grep으로 확인했다(수정 불필요).
- 최종 grep으로 `add_command`/`_write`로 흘러가는 경로에 리터럴 `"COOLING"`이
  전송되는 곳이 없음을 확인했다(남아있는 `"COOLING"` 문자열은 전부 주석/독스트링/
  `COOLING_STOP`/`_COOLING_AUTO_STOP_*` 식별자/이 세션-인지형 분기의 토큰 비교
  자체뿐이다).
- `py -m pytest tests/ -q` 267개 전체 통과(기존 266개 + M11 신규 COTIME 파싱
  회귀 테스트 1개).

### M11 후속 — `COTIME`은 파라미터(초)가 필요한 명령이었다 (2026-08-26, 실기 검증 완료)

M11 반영 exe로 재검증하던 중 온도 임계값 가설(§10.3, 72°C 성공/60°C 실패)이
다시 깨졌다(72°C 성공 후, 그보다 더 뜨거웠던 88→100°C 시도가 오히려 실패했고
`HSTOP` 이후에도 30초 넘게 온도가 134°C까지 치솟는 이상 현상 관찰). 사용자
요청으로 참고 레포 GitHub 이슈 트래커 등 다방면 웹 조사를 진행한 결과, 참고
레포 자체의 **Issue #5 "Get cooling status"**에서 결정적 단서를 찾았다:
`COTIME`은 `COTIME <초>`(예: `COTIME 3600`) 형태로 냉각 지속시간을 지정하는
**파라미터 명령**이었다 — 지금까지 계속 인자 없이 보냈던 것이 불안정 동작의
진짜 원인이었다(같은 이슈에서 `CL` 프레임에 "남은 냉각 시간(초)" 카운트다운
필드가 있다는 것도 확인 — 현재 파서는 온도만 읽고 이 필드는 무시, 안전 무관한
향후 개선 과제로 남김).

**수정**: `core/protocol.py::encode_simple_command`에 `COTIME` 전용 2바이트
인코딩 예외(`_SINGLE_VALUE_TWO_BYTE_COMMANDS`)를 추가(HEAT/DRAW/DRUM 등
실제 액추에이터의 0~100 클램프는 이름으로 명시적으로 배제해 그대로 유지 —
값 크기로 추론하지 않음). `core/bridge.py::_send_hstop_sequence`가 이제
`"COTIME"` 대신 항상 `f"COTIME {_COTIME_DURATION_S}"`(=`"COTIME 3600"`)를
전송. `core/ble_controller.py::add_command`의 `COTIME` 매치를 정확 일치에서
선행 토큰 매치로 변경(`"COTIME 3600"`도 인식하도록). 관련 테스트 전부 갱신 +
`COTIME`의 2바이트 인코딩·기존 액추에이터 클램프 유지를 검증하는 회귀 테스트
3건 신규 추가 — `py -m pytest tests/ -q` **270개 전체 통과**.

**실기 검증(같은 날, exe 재빌드 후)**: `DROP` → `HSTOP` → `COTIME 3600` 전송
→ `CL` 프레임 안정적 스트리밍 + 팬이 실제로 강해짐(청각 확인) → `COOLING_STOP`
→ `HSTOP`만 전송 → 냉각 즉시 정지(청각 확인) — 전체 사이클을 실기로 완전히
재현·검증했다. claude.md §10.2~10.4에 캡처 재해석과 확정 사실을 기록했다.

**미확정으로 남긴 것(안전 무관)**: `3600`이라는 값이 냉각 지속시간의 고정
상한인지 기본값인지는 불확실 — 다만 브리지의 50°C 자동정지(§9.5)가 실제
발동 시점에 개입하고, `HSTOP`이 언제든 즉시 정지시킬 수 있음이 확인됐으므로
"3600초를 다 채우도록 방치되는" 시나리오 자체가 안전에 영향을 주지 않는다.

---

## 3-3-1. M11 이후 실기 검증 중 발견된 후속 개선 과제 (2026-08-26, 미착수)

M10 기능 실기 검증(예열 목표온도/알림 등) 진행 중 발견된, 안전과 무관한 UX
개선 항목들. 아직 착수하지 않았다 — 순서대로 처리 예정.

1. **메인 창 기본 크기가 너무 작음**: `ui/main_window.py`의 `self.geometry("440x480")`
   가 M10에서 늘어난 위젯(설정 패널의 예열목표온도/쿨링자동정지온도 입력,
   상태 패널의 긴급정지/쿨링정지 버튼 등)을 다 담기엔 부족해서, 실기 사용자가
   "예열 목표온도 입력란이 안 보인다"고 혼란을 겪었다(실제로는 창 하단이 화면
   밖으로 잘려 있었을 뿐). 기본 창 높이를 늘리거나(예: 440x620 이상) 스크롤
   가능한 레이아웃으로 바꾸는 수정이 필요하다.
2. **예열 목표온도 도달 알림음이 너무 작고 짧음**: `utils/sound.py::notify()`가
   Windows에서 `winsound.MessageBeep(...)` 계열의 기본 시스템 알림음을 쓰는데,
   실기 확인 결과 사용자가 알아차리기 어려울 만큼 소리가 작고 짧다. 더 뚜렷한
   알림음 파일을 새로 준비해(다운로드 또는 직접 제작) 재생하는 방식으로
   교체가 필요하다 — PyInstaller 배포 시 자산(asset) 파일로 번들링하는 것까지
   고려해야 한다(현재는 외부 파일 없이 `winsound` 시스템 API만 사용).

## 3-3-2. M11 재후속 — 진짜 냉각 트리거 규명 (2026-08-26, 실기 완전 검증)

M11의 `COTIME 3600`(2바이트 인코딩) 재검증 중에도 간헐적 실패(72°C 성공,
111°C·122°C 실패 — 온도와 무관)가 계속 관찰됐다. 사용자 지적("실패는 안전에
무관하지 않다, 100% 성공률을 지향해야 한다")에 따라 체계적 대조 실험을 설계·
진행했다.

**실험 1 — 1바이트 인코딩 가설**: `COTIME`을 1바이트(0~100) 값(`COTIME 60`)
으로 바꿔 재현 시도 → 첫 시도 성공(75°C, 도어 개폐 있었음) → 재현 시도
2회 실패(72°C 도어 없음, 64°C 도어 있음) → 도어 개폐도 인코딩도 단독 결정
요인이 아님을 확인. **코드는 2바이트 `COTIME 3600`으로 원복**(참고 이슈의
명시적 근거가 있는 값이자 더 안전한 긴 상한이므로).

**실험 2 — 온도 계단식 재확인(2바이트 원복 후)**: 107°C 성공 → 120°C 성공
→ 122°C 실패(COOLING_STOP 직후 재예열 없이 바로 재시도). 온도가 비슷한데도
갈린 것을 보고 "직전 세션 상태(예열 세션이 활성이었는지)"가 진짜 변수라는
새 가설 수립.

**실험 3 — 세션 가설 확정 실험**: `COTIME` 없이 순수 `HSTOP`만, 활성 예열
세션 중에 전송 → **5회 반복 전부 성공**(85~105°C, 매번 새 예열 세션 직후).
대조군으로 세션 없음(idle) 상태에서 순수 `HSTOP`, 온도는 오히려 더 높게
(113→121°C) → **실패**(8초 이상 대기해도 CL 없음). 마지막으로 로스팅 세션
(`HSTART` 이후)에서도 동일 실험 → **성공**(실전 DROP 시나리오와 정확히
일치하는 조건).

**결론**: 냉각을 트리거하는 것은 `COTIME`이 아니라 **"활성 세션(preheating/
roasting) 상태에서 HSTOP을 보내는 것"** 자체다. 온도는 무관. `COTIME`은
불필요함이 확정됐으나, 사용자 제안(이름·문서상 "냉각 지속시간" 의미로 보아
로스터기 자체의 안전 타임아웃일 가능성)을 받아들여 **코드에서 제거하지 않고
그대로 유지**하기로 결정 — 소프트웨어 자동정지(1차)와 별개인 하드웨어 레벨
2차 안전장치가 될 수 있고, 유지해도 성공률에 손해가 없으므로(실패 원인은
`COTIME`이 아니라 세션 상태였음) 비용 없는 이중 안전망으로 판단. 코드 변경
없음(이미 §10.4/M11에서 `COTIME 3600` 2바이트 인코딩으로 확정돼 있던 상태
그대로). claude.md §11에 상세 기록.

**부가 검증 — 50°C 자동정지 실전 확인**: 위 실험 중 마지막 냉각 사이클을
수동 개입 없이 끝까지 지켜본 결과, 그레이스(10초)+디바운스(연속 3회) 자동
정지가 정확히 설계대로 발동해 `HSTOP`만(재시작 없이) 전송되고 팬이 실제로
멈췄다(사용자 청각 확인). M10 설계 이후 최초의 완전한 실전 검증 성공.

### M11 재후속 남은 과제
- 실험 과정에서 발견한 UX 이슈 2건(§3-3-1 뒤 "M11 이후 실기 검증 중 발견된
  후속 개선 과제" 참고 — 창 크기, 알림음)은 그대로 유효.
- `COTIME`의 정확한 의미(3600의 근거)는 여전히 미확정이나 안전 무관(claude.md
  §11.3).
- 남은 실기 검증 항목(4. 쿨링 정지 GUI 버튼 직접 클릭, 5. 긴급정지 버튼,
  6. Artisan 웹소켓 입력 노드 설정, 7. Artisan 종단 간 테스트)은 여전히
  미완료.

---

## 3-3-3. M11 실기 검증 중 발견된 안전사고 대응 — 자동 재연결 구현 (2026-08-27, 완료)

### 배경
Artisan `사용자콘트롤` 탭(입력소스 ET/최저0/최고100/눈금간격5, 공기·드럼·
버너 3개 이벤트 전부 활성)이 슬라이더 하나 조작 시 세 액추에이터가 모두
동일값(온도를 5단위로 양자화한 값)으로 튀는 "치명적" 버그의 원인이었음이
확정됨(Artisan 자체 설정 문제, 브리지 코드 결함 아님 — 로그 실측으로 완전
반증: 가짜 재전송 가설·WS서버 변수공유 가설 둘 다 기각, 서로 다른 `id`를
가진 독립 요청 3개였음이 확인됨). 이 검증 도중 실기에서 두 건의 별도 안전
사고가 발생해 대응했다 — claude.md §12에 상세 기록.

### 사고 1 — §8.3이 약속한 자동 재연결이 실제로는 없었다
빠른 드럼 슬라이더 반전 직후 `BLE disconnected unexpectedly` 발생, 정품
앱조차 블루투스 인식 불가로 전원 코드 강제 차단. 조사 결과 재연결 로직이
코드 전체에 전혀 없었고(§8.3의 명시적 약속과 불일치), 연결 끊김 경고가
내부 코드명 문자열을 그대로 노출하며, 끊김 중 긴급정지가 GUI에 아무 신호
없이 조용히 버려지는 것도 함께 발견됨.

### 구현 완료 — 30초 자동 재연결 (정품 앱 사양 동일)
사용자 지시("정품 앱은 30초 재접속 시도 후 실패 시 로스터기 자체 블루투스
문제임을 알리고 전원을 끄도록 안내한다 — 우리도 이 기능이 필요하다")에
따라 그대로 구현.

- **`src/sandbox_bridge/core/ble_controller.py`**: `_handle_unexpected_disconnect`
  재설계 — 즉시 `unexpected_disconnect`를 보내던 것을 (1) 전이 신호
  (`code="ble_reconnecting"` + `message="reconnect_pending"`, GUI 표시만
  갱신·세션/래치는 보존) → (2) `_reconnect_loop`(3초 간격, 최대 30초,
  `connect(..., quiet=True)`로 개별 실패 스팸 방지) → (3) 성공 시
  `kind="reconnected"`(알림+소리) / 실패 시 그제서야
  `code="ble_reconnect_failed"` + 기존 `unexpected_disconnect` 쌍(세션/래치
  정리 트리거)으로 교체. `connect()`에 `quiet` 파라미터 추가, `disconnect()`
  가 진행 중인 재연결 루프를 취소하도록 보강.
- **`src/sandbox_bridge/core/models.py`**: `ControllerEvent` 독스트링에
  새 kind/code/message 의미 문서화.
- **`src/sandbox_bridge/ui/main_window.py`**: `kind="reconnected"` 처리
  분기 추가(연결 표시 갱신 + 확인 알림).
- **`src/sandbox_bridge/i18n/ko.py`/`en.py`**: `notice.ble_reconnected`,
  `error.ble_reconnecting`, `error.ble_reconnect_failed`(사용자 요청 문구:
  "브리지 문제가 아니라 로스터기 자체 블루투스 문제일 가능성이 크다, 전원을
  직접 꺼서 정지하라") 추가.
- **핵심 설계 결정**: 재시도 창 동안 `RoasterState.session`과 안전 래치를
  절대 건드리지 않는다 — 새 온도 프레임이 없으면 안전 체크 자체가 실행되지
  않으므로 별도 처리 없이 안전하고, 성공 시 정말로 "로스팅이 정상적으로
  이어진다"(정품 앱 사양 그대로).
- **테스트**: `tests/test_ble_controller.py`(성공/실패/취소/중복신호 4종),
  `tests/test_bridge.py`(전이·성공 신호가 세션/래치를 안 건드림, 기존
  최종 정리 로직은 그대로 유지), `tests/test_ui_main_window.py`(재연결
  알림, 두 에러 코드가 실제 번역 문구로 렌더링 — 사고 1의 내부 문자열
  노출 재현 방지). `py -m pytest tests/ -q` 277개 전체 통과.

### 사고 2 — "좀비 링크" (원인 조사 진전, 방어 코드는 아직 미착수)
사고 1 재연결 직후 세션에서 배출 후 `HSTOP`/`COTIME 3600`이 로그상
"성공"으로 기록됐지만 실제로는 냉각 팬이 돌지 않음(냉각 온도 하강 속도가
비정상적으로 급격히 둔화, 이후 세션의 다른 로스팅에서는 정상 하강 — 대조
확인). `write_gatt_char(..., response=False)` 특성상 로컬 블루투스 전송
성공과 로스터기 펌웨어의 실제 명령 실행 여부를 구분할 방법이 프로토콜상
없다 — **30초 재연결 기능은 이 사고를 해결하지 못한다**(disconnected_callback
자체가 발동하지 않으므로).

**2026-08-30 후속(claude.md §12.4)**: 사용자가 정품 앱으로 2026-08-27
13:20~14:14에 실제 진행한 로스팅 2회의 btsnoop 캡처를 추가로 확보·분석한
결과, §6.2가 부분적으로만 알고 있던 ACK 프레임 매핑이 완전히 확정됐다 —
`HEAT`→`XAOK`, `DRAW`→`XBOK`(신규 확인), `DRUM`→`XDOK`. 캡처 전체 범위에서
액추에이터 명령 45건(HEAT/DRAW/DRUM 각 15건) 전부가 대응 ACK를 정확히
받았다(누락 0건) — 건강한 세션에서는 좀비 신호가 전혀 없었다는 뜻이며,
이 ACK 채널이 좀비 상태 탐지에 실제로 쓸 수 있는 신뢰 가능한 신호임을
뒷받침한다. 정품 앱의 명령 빈도(트리오당 20~70초)가 사고 직전 우리의
빠른 연속 슬라이더 조작과 현격히 다르다는 정황도 확인됨(직접 인과 증명은
아님). **다음 구현 단계(미착수)**: `core/protocol.py::parse_temperature`에
`XAOK`/`XBOK`/`XDOK` 인식 추가 + `core/ble_controller.py`에 "최근 전송한
HEAT/DRAW/DRUM에 대해 합리적 시간 내 ACK가 왔는지" 추적 로직 추가, 타임아웃
시 `disconnected_callback` 경로와는 별도의 GUI 경고(예:
`code="ble_command_unacknowledged"`)로 구분해서 표시.

### 기록만 — 예열 도달 알림 오발동 (수정 보류, 사용자 지시)
`_notification_handler`의 예열-도달 체크가 "이번 배치에서 가열해 도달"과
"이전 배치 잔열로 이미 목표 초과 상태로 시작"을 구분하지 않아, 잔열이
남은 채 예열을 다시 시작하면 즉시(수 초 내) 도달 알림이 오발동한다. 실측
확정(claude.md §12.4). 사용자 지시로 이번 범위에서는 기록만 하고 수정하지
않는다.

---

## 3-4. M12 (예정, 미착수) — 비개발자를 위한 Artisan 사용법 시각 가이드 (2026-08-26 요구사항 접수)

### 배경 (사용자 원문 요구사항)
샌드박스와 아티산을 연동하는 사람은 아티산 조작법을 모르는 사람이 대부분이고,
컴퓨터에 익숙하지 않은 사람일 가능성이 매우 높다. 따라서:

1. 현재 방식(Artisan 설정 화면에 넣을 웹소켓 명령어를 복사·붙여넣기로 안내하는
   `ui/setup_guide.py` 방식)은 그대로 유지한다.
2. 여기에 **사진(스크린샷) 설명을 추가**해 이해를 더 쉽게 한다.
3. 이와 별도로, **"Artisan으로 어떻게 로스팅하는지" 자체를 다루는 상세 사용법
   가이드**를 사진 기반으로 하나하나 만든다. 다룰 범위:
   - 시작(ON)
   - 예열 온도 설정
   - 예열(START)
   - 투입(CHARGE)
   - 변수 조작(화력/팬/드럼 슬라이더)
   - 각 이벤트 기록(1차크랙 등 마킹)
   - 배출(DROP)
   - 로스팅 기록 조회
4. 이 가이드의 **배포 매체는 아직 미정**이다 — (a) 별도 웹 페이지로 독립 배포,
   또는 (b) 브리지 프로그램 자체에 내장(예: `ui/setup_guide.py`류 확장) 둘 다
   가능하며 결정되지 않았다. 다만 "이 내용을 사용자에게 쉽게 설명한다"는 목표는
   확정.

### 착수 전 필요한 결정 사항 (다음에 이 마일스톤을 시작할 때 먼저 정할 것)
- 배포 매체 확정(웹 페이지 vs 브리지 내장 vs 둘 다).
- 스크린샷을 실제 Artisan 화면에서 새로 촬영할지, 참고 레포 README의 기존
  스크린샷(6.3~6.4 근거 자료)을 재사용/보완할지.
- 웹 페이지로 갈 경우 호스팅 방식(정적 페이지, 기존 README 확장 등).

이 항목은 아직 설계·계획 단계가 시작되지 않았다 — 착수 시 별도로 계획을
세우고(필요시 Antigravity 검수) 진행한다.

---

> ⚠️ **워크플로우 리마인더 (2026-08-26 사용자 지시, 반드시 지킬 것)**: M9~M11의
> 기능 개발(안전 시퀀스·프로토콜 정정·실기 검증)이 모두 종료되는 시점부터는
> 아래 M13(다국어 지원)·M14(UI 개편)를 포함한 **비기능적 요구사항**(다국어
> 지원, M12의 시각 가이드, UX/UI 개선) 작업으로 넘어간다. **그 전환 시점에
> 반드시 사용자에게 "이제부터는 컨텍스트를 줄이는 스킬을 사용하자"고 먼저
> 리마인드할 것** — 사용자가 명시적으로 이렇게 지시했다(이 항목 자체가 그
> 지시의 기록). 남은 기능 테스트(위 M11 재후속의 4~7번 실기 검증 항목,
> M10-1의 나머지)가 전부 끝나고 M12/M13/M14로 넘어가기 직전이 그 리마인드
> 타이밍이다.

## 3-5. M13 (예정, 미착수) — 다국어 지원 확대: 영어·중국어 (2026-08-26 요구사항 접수)

현재 `i18n/ko.py`·`en.py`로 한/영만 지원한다(`Translator`는 이미 언어 스위칭
구조를 갖추고 있어 확장 자체는 구조적으로 어렵지 않음). 사용자 요청으로 **중국어
지원을 신규 추가**하고 영어 번역의 완성도도 함께 재점검한다. 착수 시 결정할 것:
간체/번체 여부, 번역 검수 방법(기계번역 초안 후 검수 등), `ui/setup_guide.py`의
와이어 명령 상수 등 "번역하면 안 되는" 문자열과 UI 라벨의 명확한 구분 유지.
아직 설계 단계 착수 전 — 진행 시 M12와 마찬가지로 별도 계획을 세운다.

## 3-6. M14 (예정, 미착수) — UI 개편 (2026-08-26 요구사항 접수 시작)

메인 창의 사용성 문제를 다루는 마일스톤. 착수 전이지만, 실기 테스트 중
발견된 구체적 이슈를 지금 기록해 둔다:

- **버튼 클릭 시 상태 피드백 부재(전체 액션 버튼 공통 이슈로 확인됨)**:
  최초 접수 당시엔 `device_panel`의 "연결" 버튼만 지적됐으나(클릭 직후에도
  버튼 표시가 전혀 안 바뀌어 "방금 클릭이 실제로 먹힌 건지" 알 방법이 없음
  — BLE 연결은 수 초가 걸리는데 그동안 아무 시각적 신호가 없어 다시 누르거나
  멈췄다고 오인하기 쉬움), 2026-08-26 실기 검증(M11 재후속 4번 항목,
  "쿨링 정지" 버튼)에서 사용자가 동일한 문제를 다시 지적 — **로그로는 버튼이
  정확히 배선되어 매 클릭마다 올바른 명령을 보내는 게 확인됐지만(2회 클릭 →
  2회 정확한 HSTOP), 화면상으로는 클릭이 반영됐는지 전혀 알 수 없었다.**
  즉 이 문제는 `device_panel`의 연결 버튼 하나가 아니라 **`status_panel`의
  긴급정지·쿨링정지 버튼을 포함한 액션 버튼 전반**에 공통된 결함이다. 최소한
  클릭 직후 짧게라도 상태 텍스트가 바뀌거나(예: "정지 명령 전송됨"), 버튼이
  잠깐 비활성화됐다 돌아오는 등의 즉각적인 시각 피드백이 모든 액션 버튼에
  필요하다.
- (§3-3-1에 이미 기록된) 메인 창 기본 크기가 M10 이후 늘어난 위젯을 다 못
  담아 설정 패널 등이 화면 밖으로 잘리는 문제도 이 마일스톤에서 함께 다룬다.
- (§3-3-1에 이미 기록된) 예열 도달 알림음이 너무 작고 짧은 문제도 UI/UX
  개편 범위에 포함해 검토한다.

착수 시 전체 UI를 다시 훑어 추가 이슈를 모으고 별도 계획을 세운다(M12/M13과
동일하게 필요시 Antigravity 검수).

## 3-7. 상업화 전략 확정 (2026-09-01)

제품명 **RoastLink**로 상업화 진행(별도 웹사이트 저장소 `rhyskim/roastlink`,
claude memory `roastlink-website-project-setup` 참고). 무료→유료 전환 방식을
논의한 결과 다음으로 확정:

- **지금 버전(현재 exe, M11 반영분)은 영구 무료로 고정** — 이후에 이 버전
  자체를 유료로 강제 전환하지 않는다. 사이트에도 **"베타 버전"**임을 명시한다
  (RoastLink `roastlink` 저장소의 `TODO.md`에 반영 예정 — 다운로드 페이지/홈
  실제 문구 작성 시 "Beta, free" 배지 형태로 노출).
- **버그 수정 + 새 기능이 들어간 v2부터 유료 전환.** 기존 v1 무료 사용자를
  소급 적용해 막지 않는 방식(버전 기준 프리미엄) — "무료로 쓰던 사람도 갑자기
  못 쓰게 됨" 류의 평판 리스크를 피함.
- **v2의 결제/라이선스 방식은 "B안" — 자체 서버 없이 Gumroad/LemonSqueezy
  같은 개인 개발자용 결제 서비스의 라이선스 키 발급·검증 API를 사용.** v2
  개발 착수 시점에 다음이 필요: (1) 결제 서비스 선택·계정 개설, (2) 앱에
  라이선스 키 입력 화면 + 검증 로직 추가(오프라인 사용 고려해 "최초 1회
  온라인 확인 후 로컬 캐시, 주기적 재확인" 방식 권장), (3) 무료(v1 동결)와
  유료(v2+) 기능 경계 정의.
- **지금 당장은 코드 변경 없음** — v1은 이미 배포 준비된 그대로 유지, 라이선스
  관련 작업 전체는 v2 개발 착수 시점으로 이월.

---

## 4. 재사용/이식 대상 (참고 구현 → 본 프로젝트)

참고 구현 `src/artisan_sandboxsmart/` 의 다음을 분석·이식한다(그대로 복사가 아니라 모듈 경계에 맞게 리팩토링):
- `controller.py` → `core/protocol.py`(순수 인코딩/파싱) + `core/ble_controller.py`(bleak I/O)로 **분리**.
- `server.py` → `core/ws_server.py`(Artisan JSON 프로토콜, 응답 스키마 유지).
- `config.py` → `config/settings.py`(단, GUI 설정 항목으로 확장: 언어·테마·마지막 기기·autoconnect).
- `cli.py`/`cli_ws.py` 의 진입 로직 → `app.py`/`async_worker.py`(스레드·루프 조립)로 대체.

---

## 5. 검증 (Verification)

1. **단위 테스트 (하드웨어 불필요)**: `python -m pytest tests/`
   - `test_protocol.py`: 알려진 알림 바이트 → 기대 ℃, 명령→기대 바이트 검증.
   - `test_i18n.py`: `ko.py`/`en.py` 키 집합 일치 검증.
2. **BLE 스캔/연결 (실기)**: `python main.py` 실행 → 스캔 버튼으로 R1 발견 → 연결 →
   status_panel 에 온도 실시간 갱신 확인. (블루투스 꺼짐 시 오류 메시지 확인.)
3. **Artisan end-to-end**: Artisan Config > Port > Websocket 을 본 앱 서버 포트로 설정 →
   Artisan ON 시 ET/BT 그래프 표시 확인 → Artisan에서 화력/팬 이벤트 발생 시 로스터기 반응 확인.
4. **UI 검증**: 한/영 전환·라이트/다크 전환 즉시 반영, `after()` 큐 드레인으로 UI 프리징 없음 확인.
   자동 연결 토글 on/off 동작 확인.
5. **패키징 검증** ✅ 완료(M8): `pyinstaller build.spec` → `dist/SandboxArtisanBridge.exe` 실행 →
   콘솔창 없음·테마/i18n/BLE(winrt) 자산 정상 로드(실제 스캔으로 11대 탐지)·설정 토글/툴팁 실제 마우스
   조작 확인·그레이스풀 종료까지 전부 실측. 자세한 내용은 "M8 구현 노트" 참고.

## 6. 의존성
- `bleak` (크로스 플랫폼 BLE), `customtkinter` (GUI), `websockets` (Artisan 서버).
- 표준 라이브러리: `asyncio`, `threading`, `queue`, `pathlib`, `json`, `logging`.
- 개발/빌드: `pytest`, `pytest-xdist`, `pyinstaller`(및 그 의존성으로 자동 설치되는
  `pyinstaller-hooks-contrib` — customtkinter/bleak/websockets용 커뮤니티 훅 제공, `build.spec`은
  이에 의존하지 않고 자체적으로 `collect_data_files`/`hiddenimports`를 명시해 self-contained 유지).
