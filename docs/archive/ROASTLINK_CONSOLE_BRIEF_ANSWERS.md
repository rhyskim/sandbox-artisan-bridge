# RoastLink Console — 기술 명세 회신 및 실현 가능성 판단

> `ROASTLINK_CONSOLE_BRIEF.md`(2026-09-02)에 대한 답변 문서.
> 아래 답변은 전부 실제 코드를 읽고 작성했으며, 파일/함수/클래스명을 근거로 표기했습니다.
> 코드는 전혀 수정하지 않았습니다 — 이 문서만 새로 작성했습니다.

---

## 1. 코드베이스 개요

- **src**: 27개 `.py` 파일, 5,022줄. **tests**: 15개 파일, 4,651줄 (거의 1:1 비율).
- 모듈 구성: `core/`(protocol.py, ble_controller.py, ws_server.py, bridge.py, models.py) ·
  `ui/`(main_window.py 외 7개) · `i18n/`(ko.py/en.py/translator.py) ·
  `config/settings.py` · `utils/`(paths.py/logging_setup.py/sound.py) ·
  최상위 `app.py`/`async_worker.py`/`main.py`.
- 의존성(실제 설치 버전): `bleak==3.0.2`, `websockets==16.0`, `customtkinter==6.0.0`
  (pyproject.toml은 `>=` 하한만 명시).
- **데이터 흐름 한 줄 요약**: BLE 알림이 `RoasterController._notification_handler`에서
  파싱되어 공유 `RoasterState` 객체(딱 두 필드, `et`/`bt`)에 덮어써지고,
  Artisan(또는 그 무엇이든)이 자기 주기로 `getData`를 요청할 때마다 그 시점의
  `RoasterState` 스냅샷이 그대로 응답으로 나갑니다. **푸시 스트림이 아니라
  풀(polling) 기반**입니다 — 자세한 내용은 4.1.

---

## 2. 질문별 답변

### 4.1 실시간 데이터 경로

**Q1. 데이터 흐름 (샘플 → Artisan)**

1. R1이 BLE GATT notification을 `NOTIFY_UUID`(`protocol.py:18`)로 보냄. 구독은
   `RoasterController.connect()`(`ble_controller.py:270`)의
   `self.client.start_notify(NOTIFY_UUID, self._notification_handler)`.
2. `RoasterController._notification_handler`(`ble_controller.py:424`)가 원시 bytes를
   받아 `protocol.parse_temperature()`(`protocol.py:53`)로 파싱 → `TemperatureReading
   (channel, phase, value_celsius)`(`models.py:16`) 또는 `None`.
3. 파싱 성공 시: `self.state.note_phase(reading.phase)`(`models.py:203`, 세션 상태
   갱신) 호출 후, **`value_celsius > 0`일 때만** `self.state.apply_reading(reading)`
   (`models.py:183`)로 `RoasterState.et`/`.bt`에 덮어씀(0은 "센서 미가동"으로 취급,
   무시).
4. `self._emit(ControllerEvent(kind="temperature", reading=reading))`
   (`ble_controller.py:471`) → `core/bridge.py`의 `RoasterBridge._emit`
   (`bridge.py:186`, **모든 이벤트가 지나가는 단일 관문** — 과열 가드/쿨링
   자동정지 체크도 여기서 실행) → `queue.Queue`(GUI가 폴링).
5. **"최종 형태"는 `RoasterState`(`models.py:154`) 객체 자체**입니다 — `et`, `bt`
   (둘 다 `Optional[int]`), `et_ror`/`bt_ror`(항상 0.0 placeholder), `status`(항상
   `""`), `session`. `bridge.py.__init__`이 인스턴스 하나를 만들어
   `RoasterController`와 `ArtisanWebSocketServer` 둘 다에 **같은 객체**로 넘깁니다
   — BLE 쓰기와 WS 읽기가 큐/복사 없이 메모리를 공유합니다.
6. Artisan이 (자기 폴링 주기로) `{"command":"getData",...}`를 보내면
   `ArtisanWebSocketServer._handle_message`(`ws_server.py:160`) →
   `build_command_response`(`ws_server.py:66`) → `state.to_artisan_data()`
   (`models.py:224`)가 **그 순간의** `RoasterState`를 JSON으로 직렬화해 **그 클라이언트
   에게만** 응답.

**핵심**: BLE→Artisan은 스트림이 아니라 "BLE가 공유 객체를 갱신 → 누군가 물어보면
그 순간 값을 응답"하는 구조입니다. 개별 샘플의 로그/큐/이력은 어디에도 없습니다.

**Q2. 필드 전체와 단위/자료형**

| 필드 | 타입 | 비고 |
|---|---|---|
| `et` | `Optional[int]` | 환경온도, 섭씨 정수 |
| `bt` | `Optional[int]` | 원두온도, 섭씨 정수 |
| `et_ror` | `float` | 항상 `0.0` — RoR 미계산(설계 의도, `models.py:158` docstring) |
| `bt_ror` | `float` | 항상 `0.0` — 위와 동일 |
| `status` | `str` | 항상 `""` — 코드 전체에 값을 쓰는 곳이 없음. **코드에서 확인 불가**(왜 있는지) |
| `session` | `str` | `idle`/`preheating`/`roasting`/`cooling`. **Artisan에는 전송 안 됨**(`to_artisan_data`에 없음), 내부 전용 |

**화력/배기/드럼(변수) 값 자체는 어디에도 저장되지 않습니다** — `HEAT n`/`DRAW n`/
`DRUM n` 문자열이 들어오면 큐를 거쳐 바로 BLE로 나갈 뿐, 마지막 값을 기억하는 상태가
없습니다(Q9 참고).

**Q3. 타임스탬프**

**코드에 타임스탬프 필드가 전혀 없습니다.** `TemperatureReading`, `RoasterState`,
websocket 응답 스키마 어디에도 시각 정보가 없습니다. 시각을 다루는 곳은 딱 둘 —
`ble_controller.py`의 `_last_temp_frame_time`/`_last_write_time`과 `bridge.py`의
`_cooling_since` — 전부 `asyncio.get_running_loop().time()` 또는 `time.monotonic()`
(모노토닉·상대시각), staleness 판정 전용으로 내부에서만 쓰이고 밖으로 안 나갑니다.
**즉 "시간 기준의 단일 출처"가 존재하지 않습니다** — Artisan은 자기가 요청을 보낸
시각을 스스로의 타임스탬프로 삼고 있는 것으로 추정됩니다(Artisan 쪽 코드는 이
저장소에 없으므로 추정).

**Q4. 샘플 주기 / 지연**

- 세션(예열/로스팅) 중 로스터기 자체 스트리밍 주기: **코드에서 확인 불가**(실기
  로그 필요).
- 세션 밖 또는 3초(`HPTEMP_STALE_THRESHOLD_S`, `ble_controller.py:79`) 이상
  스트림이 끊기면 브리지가 `HPTEMP_POLL_INTERVAL_S = 2.0`초(`ble_controller.py:78`)
  마다 자동 폴링(`temperature_poll_loop`).
- README가 권장하는 Artisan Sampling 설정도 2.0초.
- 실측 왕복 지연: **코드에서 확인 불가**(claude.md에 액추에이터 명령 ACK 왕복시간
  "60~310ms" 관찰치는 있으나, 이는 온도 프레임이 아니라 HEAT/DRAW/DRUM 명령의 ACK
  왕복시간).

**Q5. 다중 클라이언트 허용 여부**

**네, 이미 지원합니다.** `ArtisanWebSocketServer.clients`(`ws_server.py:125`)는
`set()`이고 `_register`/`_unregister`(`ws_server.py:132-140`)가 연결마다 추가/제거할
뿐, 인원 제한이나 "이미 연결돼 있으면 거부" 로직이 전혀 없습니다. 각 클라이언트는
독립적으로 `getData` 요청을 보내고 서버는 그때그때 공유 `RoasterState`를 스냅샷
응답합니다 — **클라이언트별 세션이 없는 순수 stateless request/response**라서,
Console이 두 번째 클라이언트로 붙어 자기 폴링 주기로 `getData`를 보내면 원칙적으로
그냥 됩니다.

**단, 부작용이 하나 있습니다**: `on_client_change` 콜백(`ws_server.py:118`,
`bridge.py`의 `_on_artisan_client_change`, `bridge.py:641`)은 "연결된 클라이언트
수"만 세지 누가 연결했는지 구분하지 않습니다. 로스팅 중 Artisan이 사라지면 30초 뒤
자동 냉각시키는 안전 워치독(`_artisan_lost_watchdog`, `bridge.py:668`)이
`client_count > 0`이면 무조건 재무장을 취소합니다(`bridge.py:652`) — **Console이
연결돼 있으면, 실제로 Artisan이 죽어도 이 안전장치가 발동하지 않습니다.** 이건 3장
안전 원칙과 직결되는 문제라 §3/§4의 판단에 반영했습니다.

### 4.2 Console이 스트림을 받을 방법

Q5의 전제("그냥 붙을 수 없다")가 실제로는 성립하지 않습니다 — 이미 다중 클라이언트가
됩니다. 그래도 요청하신 비교표를 제공합니다.

| 선택지 | RoastLink 수정 파일/코드량 | 기존 루프 영향 | Console 장애 시 v1 영향 | 사용자 추가 설정 |
|---|---|---|---|---|
| (a) 기존 WS 서버, 두 번째 `getData` 클라이언트로 그냥 붙기 | **이미 됨(0줄)**, 단 안전 워치독 클라이언트 구분 수정 필요(추정 2~4시간, `bridge.py`+`ws_server.py`) | 없음(기존 asyncio 소켓 accept 루프 그대로) | 없음(Console이 뭘 하든 RoastLink는 자기 페이스로 응답만 함) | 없음 — 기존 8080 포트 그대로 |
| (b) 읽기 전용 브로드캐스트 별도 포트 신설 | 새 모듈 + `bridge.py` 연동, 추정 100~150줄 | 같은 루프에 태스크 추가(신규 소켓 accept) | 거의 없음(fire-and-forget, 죽은 소켓 제거만 하면 됨) | 새 포트 노출 필요, 방화벽 팝업 가능성 |
| (c) 로컬 파일 append + tail | `_notification_handler`나 `_emit`에 파일 쓰기 수 줄 | 없음 | 없음(단방향 쓰기) | 없음, 다만 실시간성이 파일시스템 버퍼링에 좌우됨 |
| (d) named pipe / 유닉스 도메인 소켓 | 크로스플랫폼 asyncio 표준 API 부재, 추가 의존성(`pywin32` 등) 가능성 | 불명 | 불명 | Windows 전용 구현이면 claude.md 2장의 "macOS 확장 가능 구조" 원칙과 마찰 |
| (e) 그 외 | — | — | — | (a)가 사실상 "더 나은 방법"이라 별도 제안 없음 |

**추천: (a).** 이미 지원되고, RoastLink 쪽 실질 수정이 안전 워치독 하나뿐이며, 이건
"침습"이 아니라 **안전 규약(3장 원칙 1번)을 지키기 위해 반드시 필요한 수정**입니다
(§4의 Q20 참고). 새 포트/방화벽 이슈도 없습니다.

### 4.3 이벤트와 기존 저장 데이터

**Q6. 현재 로스팅 데이터 저장 여부**

**저장하지 않습니다.** 디스크에 쓰는 건 `settings.json`(`config/settings.py`, 경로
`~/.sandbox_bridge/settings.json`) 하나뿐 — 언어/테마/포트/자동연결/예열목표/쿨링
자동정지온도/마지막 기기 정보뿐이고, 온도 이력이나 배치 기록은 없습니다. 로그 파일
(`~/.sandbox_bridge/logs/`)에 텍스트로 가끔 온도가 찍히긴 하지만(2초 폴링의 15회마다
INFO 하트비트), 사람이 읽는 디버그 로그지 구조화된 레코드가 아닙니다.

**Q7. Artisan `.alog` 인지 여부**

저장소 전체를 검색해도 `.alog` 관련 코드가 전혀 없습니다. RoastLink는 Artisan
프로파일 파일 포맷을 읽거나 쓰지 않습니다.

**Q8. 이벤트(드라잉엔드/1차크랙) 마킹**

전적으로 Artisan 쪽입니다. `handle_artisan_command`(`bridge.py:530`)가 인식하는
토큰은 `DROP`/`OFF`/`COOLING`/`COOLING_STOP`/`PREHEAT`뿐이고, Artisan의 이벤트
마킹 버튼은 RoastLink로 오는 경로가 전혀 없습니다(`ws_server.py`의
`parse_artisan_message`는 `command`/`pushMessage` 두 키만 인식). **따라서 Console이
독자적으로 이벤트를 마킹하면 Artisan 쪽 마킹과 100% 별개의 기록이 되고, 지금 코드로는
사후 대조할 방법이 없습니다.** 의견은 §6.

**Q9. 변수(화력/배기/드럼) 변경 이력**

**어디에도 남지 않습니다.** `HEAT n`/`DRAW n`/`DRUM n` 문자열은
`handle_artisan_command` → `apply_fan_alias` → `add_command` → 큐 →
`process_command` → `encode_command_string` → BLE 즉시 전송으로 흐르고, 어떤
상태 객체에도 저장되지 않습니다. Console이 이 값을 보려면 `RoasterState`에 새
필드(예: `last_heat`/`last_draw`/`last_drum`)를 추가하고 채우는 코드 변경이
필요합니다 — **지금은 관찰 불가능**.

### 4.4 리플레이 녹화 지점

**Q10. 녹화하기 가장 적합한 지점**

- **(a) RoastLink 쪽에서 기록**: `_notification_handler`(가장 원본에 가까움).
  장점: Console 유무와 무관하게 항상 기록됨. 단점: RoastLink 코드 수정 필요(3장
  "최소 침습" 원칙과 충돌).
- **(b) Console이 받은 걸 자기 쪽에서 기록**: `getData` 응답을 받는 시점(자기
  폴링 주기)에 그대로 append. 장점: RoastLink 코드 무수정. 단점: Artisan/Console의
  폴링 해상도(보통 2초)로 제한, Console이 그 세션에 붙어 있어야만 녹화됨.

**8일 제약 + 최소 침습 원칙을 최우선하면 (b)를 추천**합니다 — RoastLink는 정말
한 줄도 안 건드립니다.

**Q11. 녹화 파일 포맷 제안**

**JSON Lines(.jsonl)**, 한 줄에 한 샘플: `{"t": <경과ms>, "et": .., "bt": .., "session": ".."}`.
사람이 grep/열람 가능, 줄 간 `t` 차이만큼 sleep하면 원 타이밍 그대로 재생 가능,
2초 간격 30분 세션이면 900줄 안팎이라 저장소에 커밋해도 수십 KB 수준입니다.

### 4.5 실행·배포 환경

**Q12. 배포 형태 / 포트**

- 배포: PyInstaller 단일 파일 EXE(`build.spec`) — `dist/RoastLink.exe`, Windows
  1차 배포(README 명시).
- 포트: 웹소켓 서버 기본 **8080**(`ws_server.py::DEFAULT_PORT`,
  `config/settings.py::DEFAULT_WS_PORT`), 설정 패널에서 변경 가능·`settings.json`에
  저장. BLE는 GATT UUID 기반(`NOTIFY_UUID`/`CONTROL_UUID`)이라 포트 개념 없음.

**Q13. Console을 함께 쓰려면?**

지금 코드에는 다른 프로세스를 실행/감지하는 기능이 전혀 없습니다(`app.py`의
`main()`은 자기 자신만 기동). **사용자가 RoastLink와 Console을 각자 따로 실행해야
합니다.** "한쪽이 다른 쪽을 띄운다"는 RoastLink에 프로세스 스폰 코드를 추가해야 하므로
8일 일정에서는 "각자 실행" 전제가 안전합니다.

**Q14. 실사용 환경에서 걸릴 만한 것**

- 포트 충돌: `start_server()`(`bridge.py:794`)가 `OSError`를 잡아
  `code="ws_port_in_use"`로 이미 처리(RoastLink 자신의 8080 한정). Console이 별도
  포트를 새로 연다면 그 포트 충돌은 RoastLink가 전혀 모름.
- 방화벽: localhost 웹소켓은 보통 문제없으나, (b) 선택지처럼 새 TCP/UDP 포트를 열면
  Windows 방화벽 팝업 가능성(**코드에서 확인 불가**, 일반적 Windows 동작).
- 관리자 권한: 코드 어디에도 권한 상승 로직이 없음 — 지금은 불필요하다는 것만
  코드로 확인됨.

**Q15. 코드베이스 규모**

§1 참고. 요약: src 27파일/5,022줄, tests 15파일/4,651줄, pytest+pytest-xdist(파일당
독립 프로세스, GUI 테스트의 Tk 루트 충돌 회피), 이번 세션 중 299개 테스트 반복
통과 확인. (a) 추천안 기준 Console 작업으로 실제 건드릴 RoastLink 파일은
`bridge.py`/`ws_server.py` 2개뿐입니다.

---

## 3. 실현 가능성 판단

**Q16. 추천 방법(§2 (a)) 적용 시간 — RoastLink 쪽만**

안전 워치독 클라이언트 구분 수정: `bridge.py`의 `_on_artisan_client_change` +
`ws_server.py`의 클라이언트 추적 확장. 코드 변경 자체는 작지만, 이 저장소는 안전
회귀에 특히 엄격한 테스트 문화(299개 테스트, `tests/test_bridge.py`)를 갖고 있어
회귀 검증에 시간이 더 듭니다. **추정 2~4시간.**

**Q17. C# 신규 개발자가 8일(6~8시간/일)에 2장 전체를 끝낼 수 있는가**

**냉정하게 판단하면, 못 끝냅니다.**

- C#/WPF/xUnit/SQLite+Dapper가 전부 처음(문서 1.2절). 언어+프레임워크+ORM을 동시에
  처음 배우며 실전 앱을 만드는 작업은 숙련자 견적의 2~3배가 통상적입니다 — **이
  배수는 코드가 아니라 일반적인 개발 견적 경험칙이며, 이 저장소에서 산출된 수치가
  아닙니다.**
- 2장의 범위만 나열해도: 실시간 수신+스레드분리+렌더링, 이벤트 마킹, 변수이력
  기록, 배치 DB 적재(2.1) / 생두정보·커핑·목표맛 CRUD(2.2) / SQL 추천(2.3) /
  리플레이 녹화·재생(2.4) — 최소 6개의 독립된 기능 축입니다.
- 참고로 RoastLink 자신(숙련 언어인 Python)도 27파일/5,000줄에 도달하기까지
  claude.md에 기록된 여러 마일스톤(M2~M14대)을 거쳤습니다(**정확한 소요 기간은
  코드에서 확인 불가** — claude.md 날짜 기록으로 미루어 최소 두 달 이상).
- 48~64시간(8일×6~8h)에서 C# 학습 오버헤드를 빼면, 실제 "기능 구현"에 쓸 시간은
  이보다 적습니다.

**Q18. 무엇을 어떤 순서로 자를 것인가 / 절대 자르면 안 되는 것**

우대사항 표(1.1) 기준 채용 손실이 적은 순서:

1. **최우선으로 자를 것 — 2.3 2단계(LLM 자연어 조언)**: 문서 자체가 "여유 있으면"
   이라 명시했고, "관계형 DB·SQL" 우대사항은 1단계(SQL 검색)만으로 이미 증명됩니다.
   손실 거의 0.
2. **다음 — 2.2 범위 축소**: 생두정보/커핑/목표맛 CRUD를 최소 스키마(자유서술 최소,
   상세 필터 UI 생략)로. "DB·SQL"은 스키마 설계 자체로 이미 증명되므로 화면
   완성도를 낮춰도 손실 작음.
3. **다음 — 2.1의 "변수 변경 이력" 기록**: Q9에서 확인했듯 RoastLink에 없는
   데이터라 Console이 새로 만들어야 하는데, "Thread 기능"/"실시간 수신" 증명에는
   필수가 아님(그 증명은 온도 스트림 수신만으로 충분).

**절대 자르면 안 되는 것**(부록 C 근거): **2.1의 실시간 수신 국면 전체**(스레드
분리+수신+UI 갱신)와 **2.4의 리플레이**(문서가 이미 "이게 없으면 8일 일정이 성립하지
않는다"고 명시) — 이 둘이 "같은 문제를 C#의 동시성 모델로 다시 풀었다"는 채용 핵심
문장을 직접 증명합니다.

**Q19. 가장 큰 기술적 리스크 3개 + 회피책**

1. **C#/WPF 학습 곡선이 8일 안에서 과소평가될 위험.** WPF의 MVVM 데이터바인딩과
   스레드-안전 UI 업데이트(`Dispatcher.Invoke` 등, RoastLink의
   `queue.Queue`+`root.after()`와 개념은 비슷하나 문법은 완전히 다름)는 처음 접하면
   하루 이상 순수 디버깅에 쓰일 수 있습니다. **회피책**: 1일차를 "타이머로 가짜
   숫자를 1초마다 차트에 그리는" 스파이크에 통째로 배정하고, 여기서 막히면 즉시
   WinForms로 전환 — 부록 B에서 이미 스스로 "WinForms가 나을 수도"라 언급한 것과
   직결됩니다.
2. **리플레이 녹화 파일을 확보하지 못할 위험.** 문서(§2.4)가 이미 "녹화 파일이
   없으면 8일 일정이 성립하지 않는다"고 명시. **회피책**: 8일 중 가장 이른 시점
   (1~2일차)에 실기 세션 1회를 확보해 녹화 + Q5/Q9 실측을 한 번에 몰아서 끝냅니다.
3. **Artisan-lost 안전 워치독 회귀 위험.** Console이 두 번째 클라이언트로 붙으면
   `bridge.py`의 안전장치 하나가 조용히 무력화됩니다(Q5). 8일 일정을 날리는
   리스크는 아니지만 **v1 사용자에게 실제 화재 위험**을 만드는 리스크라 우선순위가
   다릅니다(3장 원칙 1번 위반). **회피책**: §2(a) 추천안의 클라이언트 구분 수정을
   Day 1에 반드시 포함(Q16, 2~4시간).

**Q20. v1 안정성을 깨뜨릴 위험이 있는 변경**

정확히 하나: Q5/Q19-3의 Artisan-lost 워치독 오인식입니다. 중요한 건 이게 **"코드를
고쳐서 생기는" 위험이 아니라 "아무것도 안 고쳐도 이미 존재하는" 위험**이라는
점입니다 — 즉 3장 원칙 3번("최소 침습")을 지키려고 이 부분을 안 건드리면 오히려
원칙 1번("안전 규약 불변")을 어기게 되는 상충 관계입니다. **대안**: 이 수정은
"침습"이 아니라 "안전 규약 유지에 필수인 변경"으로 재분류해서 반드시 포함해야
합니다.

**Q21. 잘못 가정하고 있는 것**

핵심 전제 "RoastLink에 실시간 스트림이 흐르고 있으니 하나 더 붙이면 된다"는
**절반만 맞습니다.**

- 맞는 부분: 다중 클라이언트 연결 자체는 이미 지원(Q5).
- **틀린 부분**: "스트림"이 암시하는 푸시/구독 모델이 아니라 **폴링(pull) 기반
  request/response**입니다(Q1). Console이 스스로 주기적으로 `getData`를 보내야만
  값을 받습니다 — 서버가 알아서 밀어주지 않습니다. "구독하면 자동으로 들어온다"고
  가정하고 짜면 실제로는 아무것도 안 옵니다.
- **또 틀린 부분**: "스트림에 시간축이 같이 흐르고 있다"는 암묵적 가정도 틀렸습니다
  (Q3) — 타임스탬프가 아예 없습니다.
- Q5에서 지적한 대로, "하나 더 붙이는" 행위 자체가 무해하지 않습니다(안전
  워치독).

**Q22. 하드웨어 없이 개발이 어디까지 가능한가**

리플레이로 커버: `getData` 응답 재생(2.1 대부분), UI 렌더링/스레딩 전부, DB
CRUD(2.2) 전부, 추천 로직(2.3).

**리플레이만으로 안 되고 실기가 꼭 필요한 것**:

- Console을 실제로 붙였을 때 변수 변경(Q9)이 정말 다른 경로로도 안 새는지 최종
  실측(코드 읽기로는 "없다"까지만 확인됨).
- 클라이언트 구분 수정(Q19-3) 후, 진짜 Artisan을 끄고 Console만 남겨도 워치독이
  올바르게 발동하는지 최종 검증(유닛 테스트로 상당 부분 커버되지만 완전 대체는
  어려움).
- 리플레이 녹화 파일 자체를 만드는 최초 1회(실기 없이는 원천적으로 불가능,
  문서도 이미 인지).

**즉 최소 2번의 실기 세션**(1: 리플레이 녹화 + 실측, 2: 최종 검증)으로 계획하는
게 안전합니다.

---

## 4. 8일 일정 초안

(Q18의 축소안 반영 — 2단계 LLM 제외, 2.2 최소 스키마, 변수이력 기록 제외 기준)

| 일자 | 내용 |
|---|---|
| Day 1 (9/3) | WPF 학습 스파이크(타이머 기반 가짜 실시간 차트) + WinForms 전환 여부 go/no-go. 동시에 RoastLink 쪽 안전 워치독 수정(Q16) 작성 + 기존 299개 테스트 회귀 확인 |
| Day 2 (9/4) | 실기 세션 확보 — 리플레이 녹화 1회 + Console 프로토타입으로 `getData` 폴링 실측(Q5/Q9 겸용) |
| Day 3 (9/5) | 실시간 수신 계층(폴링 루프 + 스레드 분리) + JSONL 리플레이 재생기, 녹화 파일로 반복 테스트 |
| Day 4 (9/6) | 실시간 차트/상태표시/이벤트 마킹 UI |
| Day 5 (9/7) | SQLite+Dapper 스키마, 배치 레코드 적재, 생두정보 입력(최소 스키마) |
| Day 6 (9/8) | 커핑평가/목표맛 입력 + 과거배치 조회 |
| Day 7 (9/9) | 추천 1단계(SQL 검색+비교표) + xUnit 최소 테스트(스트림 파싱/시간 계산) |
| Day 8 (9/10) | 실기 최종 검증(안전 워치독 포함) + 버퍼 + 공개 저장소 정리 |

**이 일정은 이미 Q18의 축소를 반영한, "잘라낸 뒤" 범위 기준입니다.** 축소 없이
원안 그대로 진행하면 Q17의 결론대로 8일 안에 끝나지 않습니다.

---

## 5. 제안 (선택)

- **Q8(이벤트 중복/불일치) 관련**: Console이 마킹한 이벤트에 "RoastLink/Console
  출처" 태그를 붙여 Artisan 쪽 마킹과 애초에 구분되게 저장하고, 사후 병합·동기화는
  시도하지 않는 걸 제안합니다 — 실시간 동기화는 8일 예산 밖의 문제입니다.
- **WPF vs WinForms**: 이미 Day 1에 반영했지만 재강조하면, 우대사항 표는 "WPF"를
  요구하지 않고 "Windows Application 개발 경험"만 요구합니다. 채용 관점에서
  WinForms로 8일 안에 완성하는 게 WPF로 미완성인 것보다 명백히 낫습니다.
- **공개 범위 분리(3장 원칙 4)**: RoastLink의 기존 2-저장소 패턴(비공개 소스 +
  공개 사이트/릴리스)과 일치시키기보다, **8일 안에는 전부 공개로 시작하고 나중에
  필요해지면 추천 엔진만 분리**하는 걸 제안합니다. 지금 시점(1단계 SQL 매칭 수준)
  에는 사업적으로 민감한 로직이 실제로 존재하는지 불확실하고, 저장소 분리 자체가
  8일 예산 안에서는 불필요한 오버헤드이기 때문입니다.
