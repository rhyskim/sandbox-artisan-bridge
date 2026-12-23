# RoastLink

(구 "Sandbox Smart R1 - Artisan Bridge" — 2026-09-01 정식 제품명을 RoastLink로 확정)

'Sandbox Smart R1' 커피 로스터기(BLE)와 로스팅 프로파일 소프트웨어 'Artisan'을
연결해 주는 크로스 플랫폼 GUI 브리지 프로그램입니다. 비개발자도 터미널 명령
없이 기기 스캔·연결과 Artisan 연동을 마칠 수 있도록 설계되었습니다.

- 대상 OS: Windows(1차 배포 대상), macOS 등으로 확장 가능한 구조
- 기술 스택: Python 3.10+, customtkinter(GUI), bleak(BLE), websockets(Artisan 연동)
- 이 앱이 하는 일: BLE 기기 스캔/연결, 실시간 온도(ET/BT) 표시, Artisan과의
  WebSocket 통신 중계, 하드웨어 안전 장치(긴급 정지·과열 가드·이탈 시 자동 냉각)
- 이 앱이 하지 않는 일: 화력/팬/드럼/조명 등의 **수동 슬라이더 제어**는 제공하지
  않습니다. 로스팅 중 실제 제어는 전부 Artisan에서 이루어지며, 이 앱은 그 명령이
  로스터기까지 안전하게 전달되도록 중계하는 역할만 합니다.

![RoastLink와 Artisan 연동 화면](images/github.png)

## 목차

1. [실행 방법](#1-실행-방법)
2. [기기 연결 방법](#2-기기-연결-방법)
3. [Artisan 설정 전체 절차](#3-artisan-설정-전체-절차)
4. [사용자 로스팅 절차](#4-사용자-로스팅-절차)
5. [안전 기능](#5-안전-기능)
6. [후속 과제](#6-후속-과제)
7. [개발자 정보](#7-개발자-정보)
8. [English Summary](#english-summary)

## 1. 실행 방법

### 1.1 exe로 실행 (일반 사용자, 권장)

Python 설치가 필요 없습니다.

1. `dist/RoastLink.exe`를 더블 클릭해 실행합니다.
2. 콘솔 창 없이 GUI 창만 뜹니다. 창이 뜨면 준비가 끝난 것입니다.
3. 실행 로그는 `~/.sandbox_bridge/logs/`(사용자 홈 폴더 아래) 에 저장됩니다.
   문제가 생기면 이 로그 파일을 먼저 확인하세요.

exe가 없다면 아래 "빌드 방법"을 참고해 직접 빌드할 수 있습니다.

### 1.2 소스에서 실행 (개발자)

```
pip install -e ".[dev]"
py main.py
```

### 1.3 빌드 방법 (exe 새로 만들기)

```
pip install -e ".[dev]"
pyinstaller build.spec
```

결과물은 `dist/RoastLink.exe` 하나입니다(단일 실행 파일).

## 2. 기기 연결 방법

1. 로스터기 전원을 켜고, 블루투스 사거리 안에 둡니다.
2. 앱 상단의 **[기기 검색]** 버튼을 누릅니다.
3. 잠시 후 드롭다운 목록에 발견된 기기가 표시됩니다. 원하는 기기를 선택하고
   **[연결]** 버튼을 누릅니다.
4. 연결에 성공하면 상태 표시등이 "연결됨"으로 바뀌고, ET/BT 온도 표시가
   시작됩니다(로스팅 세션이 열리기 전에는 브리지가 자동으로 온도를 주기적으로
   조회하므로 `--`로 계속 남아있지 않고 실제 값이 표시됩니다).
5. **자동 연결**: 환경설정의 "자동 연결 사용"을 켜두면(기본값: 켜짐), 다음
   실행 시 마지막에 연결했던 기기를 자동으로 찾아 연결을 시도합니다. 근처에
   기기가 없으면 오류 없이 조용히 수동 검색 화면으로 넘어갑니다.
6. 연결을 마치려면 **[연결 해제]** 버튼을 누르세요. 앱을 그냥 닫아도 종료
   과정에서 로스터기에 안전 정지(HSTOP) 명령을 보낸 뒤 연결을 해제합니다.

## 3. Artisan 설정 전체 절차

**이 단계가 가장 중요합니다.** "온도 그래프는 보이는데 화력/팬/드럼 제어가 안
된다"는 문제는 대부분 아래 설정 중 하나가 빠졌기 때문입니다. 앱 안의
**[Artisan 설정 가이드 열기]** 버튼을 누르면 아래 각 명령을 클립보드로 바로
복사할 수 있는 화면이 열립니다 — 직접 타이핑하지 말고 복사/붙여넣기를
권장합니다(오타 방지).

### 3.1 Config > Device

- Meter(센서 종류) = **WebSocket**
- Curves/LCDs에서 **ET**, **BT** 모두 체크

### 3.2 Config > Port > WebSocket 탭

> 반드시 **WebSocket 탭**에 입력하세요. `Network` 탭의 Kaleido/Santoker 등은
> 이 장치와 무관하며, 여기 입력해도 아무 효과가 없습니다.

| 항목 | 값 |
|---|---|
| Host | `localhost` |
| Port | **이 브리지 화면(상태 패널)에 표시된 포트 번호를 그대로 입력** (기본값 `8080`) |
| Data Request | `getData` |
| Input1 Node | `BT` |
| Input2 Node | `ET` |
| Mode | `C` (섭씨) |

### 3.3 Config > Sampling

- 주기: **2.0초**, **Keep ON** 체크
- WebSocket Command: `send({ "pushMessage": "HPTEMP" })`
  (브리지가 자체적으로도 온도를 주기 폴링하므로 이 설정이 없어도 어느 정도
  동작하지만, 설정해 두면 더 안정적입니다.)

### 3.4 Config > Events > Config (버튼)

> **M10 이후 중요 변경**: 아래 명령들은 로스터기로 바로 나가는 와이어 명령이
> **아닙니다**. 전부 이 브리지가 이해하는 **안전 토큰**이며, 브리지가 현재
> 세션 상태(예열/로스팅/냉각)에 맞는 실제 명령 순서로 내부에서 변환해
> 전달합니다. 과거 버전에서는 이 필드에 `HSTOP`/`COOLING` 같은 와이어 명령을
> 직접 넣도록 안내했는데, 이렇게 설정하면 브리지의 안전장치(정지→냉각 순서
> 보장, 냉각 중 재가동 방지)가 애초에 발동하지 못해 "쿨링 종료를 눌러도
> 팬이 멈추지 않고 오히려 세게 재가동되는" 실제 오작동이 있었습니다.
> **반드시 아래 표의 문자열을 그대로 사용하세요.**

| Artisan 버튼 | 의미 | WebSocket Command |
|---|---|---|
| **START** | 예열 시작 | `send({ "pushMessage": "PREHEAT" })` |
| **CHARGE** | 로스팅 시작(투입) — **슬라이더가 작동하려면 반드시 필요** | `send({ "pushMessage": "HSTART" })` |
| **DROP** | 배출/정지 | `send({ "pushMessage": "DROP" })` |
| **OFF** | 꺼짐 | `send({ "pushMessage": "OFF" })` |
| **COOL END** | 냉각 종료(정지) | `send({ "pushMessage": "COOLING_STOP" })` |

> `PREHEAT`는 브리지 환경설정에서 지정한 **예열 목표온도**(기본 170°C, 아래
> 3.7 참고)로 자동 변환되어 로스터기에 전달됩니다 — Artisan 쪽 설정에
> 온도를 하드코딩하지 않으므로, 목표 온도를 바꾸고 싶으면 Artisan을 다시
> 설정할 필요 없이 브리지 화면의 환경설정만 바꾸면 됩니다.
>
> `DROP`/`OFF`/`COOL END`가 위와 다른 명령으로 설정되어 있어도, 브리지
> 자체에 "DROP 또는 OFF로 인식되는 명령을 받으면 정지(HSTOP) 후
> 냉각(`COTIME`)을 자동으로 실행"하는 안전장치가 내장되어 있습니다(5장
> 참고). 냉각을 실제로 시작시키는 와이어 명령은 `COTIME`이며(2026-08-26
> 정품 앱 BLE 캡처로 확인 — 이전에 알려졌던 `COOLING`이라는 명령은 정품
> 앱이 실제로는 전혀 보내지 않는 명령이었습니다), 이미 진행 중인 냉각에
> `COTIME`을 다시 보내면 처음부터 재시작되는 것이 로스터기의 정상 동작이므로,
> "냉각을 멈추고 싶을 때"는 반드시 `COOLING_STOP`(또는 브리지 화면의
> [쿨링 정지] 버튼)을 사용해야 합니다 — 냉각 시작 명령을 다시 보내는 것으로는
> 절대 멈추지 않습니다.

### 3.5 Config > Events > Sliders (슬라이더)

> Artisan의 커스텀 슬라이더 명령은 **이중 중괄호(`{{ }}`) 이스케이프가
> 필수**입니다. 명령 안의 홑겹 중괄호 `{}`는 Artisan이 실제 슬라이더 값으로
> 바꿔주는 자리이므로, 중괄호 개수를 절대 바꾸지 마세요.

| 슬라이더 | WebSocket Command |
|---|---|
| **Air**(공기/팬) | `send({{ "pushMessage": "DRAW {}" }})` |
| **Drum**(드럼) | `send({{ "pushMessage": "DRUM {}" }})` |
| **Burner**(화력) | `send({{ "pushMessage": "HEAT {}" }})` |

> **중요 — FAN이 아니라 DRAW입니다.** 이 로스터기의 실제 공기(팬) 제어 명령은
> `FAN`이 아니라 `DRAW`입니다. `FAN`은 이 장치가 아예 인식하지 못하는 명령이라,
> Air 슬라이더를 `FAN {}`으로 설정하면 겉보기엔 아무 오류 없이 "슬라이더를
> 움직여도 반응이 없는" 증상만 나타납니다. (브리지는 혹시 모를 실수에 대비해
> `FAN`으로 시작하는 명령이 들어와도 자동으로 `DRAW`로 바꿔 전달하지만, Artisan
> 쪽 설정 자체를 `DRAW`로 맞추는 것을 권장합니다.)

### 3.6 Config > Temperature

- **Celsius Mode**(섭씨)로 설정

### 3.7 브리지 화면의 온도 관련 설정 (환경설정 패널)

Artisan이 아니라 **이 브리지 앱 자체의 환경설정 패널**에 있는 두 항목입니다.

| 설정 항목 | 기본값 | 설명 |
|---|---|---|
| 예열 목표온도 | 170°C (60~230°C 범위) | START(`PREHEAT`) 버튼이 예열할 목표 온도. 값을 바꾸면 실행 중인 브리지에도 즉시 반영됩니다. 목표 온도에 도달하면 화면에 알림과 소리로 알려줍니다 — 이때 원두를 투입하고 Artisan CHARGE를 누르면 됩니다. |
| 쿨링 자동정지 온도 | 50°C (30~80°C 범위) | 냉각 중 이 온도 이하로 (연속 3회 판독) 떨어지면 자동으로 정지(HSTOP)합니다. 화면에 알림이 표시됩니다. |

숫자를 입력한 뒤 **Enter 키를 누르거나 다른 곳을 클릭(포커스 이동)**하면
저장됩니다. 범위를 벗어난 값이나 숫자가 아닌 값을 입력하면 오류 창 없이
조용히 이전 값으로 되돌아갑니다.

## 4. 사용자 로스팅 절차

Artisan 설정을 마쳤다면, 실제 로스팅은 다음 순서로 진행합니다.

1. 이 브리지 앱을 먼저 실행하고, 로스터기에 연결합니다(2장 참고). 원하면
   환경설정에서 예열 목표온도를 먼저 조절해 둡니다(3.7 참고, 기본 170°C).
2. Artisan에서 **ON**(장치 연결 토글)을 눌러 WebSocket 연결을 시작합니다.
3. Artisan **START** 버튼 → 예열 세션이 열립니다(`PREHEAT` → 브리지가 내부적
   으로 `HPSTART`로 변환). 목표 온도에 도달하면 브리지 화면에 알림(소리 +
   문구)이 표시됩니다.
4. 원두를 투입하며 Artisan **CHARGE** 버튼 → 로스팅 세션이 시작됩니다
   (`HSTART`). **이 시점부터 Air/Burner/Drum 슬라이더 제어가 실제로
   반영됩니다.** (로스터기 펌웨어가 세션 밖에서는 화력/팬/드럼 명령을 받아도
   물리적으로 반응하지 않기 때문입니다 — 버그가 아니라 장치 사양입니다.)
5. 슬라이더로 Air(팬)/Burner(화력)/Drum(드럼)을 조절하며 로스팅을 진행합니다.
6. 원두 배출 시점에 Artisan **DROP** 버튼 → 로스터기가 정지하고 냉각이
   시작됩니다.
7. 냉각이 끝나면 Artisan **COOL END** 버튼(`COOLING_STOP`)을 눌러 마무리
   합니다. 냉각 자동정지 온도(기본 50°C, 3.7 참고)에 도달하면 브리지가
   자동으로 정지시키므로 COOL END를 누르는 걸 잊어도 안전합니다. Artisan
   없이 즉시 멈추고 싶다면 브리지 화면의 **[쿨링 정지]** 버튼을 눌러도
   됩니다.

## 5. 안전 기능

로스터기는 고온 발열체를 원격 제어하는 실제 물리 장치이므로, 이 앱에는 아래
안전 장치가 항상 활성화되어 있습니다.

- **긴급 정지 버튼**: 앱 화면에 항상 표시되는 빨간색 **[긴급 정지]** 버튼을
  누르면, 확인창 없이 즉시 예열 취소 + 정지(HSTOP) + 냉각(`COTIME`) 명령을
  전송합니다. 실행 후 화면에 상태 메시지가 표시됩니다.
- **DROP/OFF 안전 시퀀스**: Artisan이 DROP 또는 OFF에 해당하는 명령을 보내면,
  브리지가 반드시 정지(HSTOP)를 먼저 보낸 뒤 냉각(`COTIME`)을 보냅니다(냉각만
  단독으로 보내면 로스팅 정지 절차가 생략되어, 원두를 배출한 뒤에도 히터가 켜진
  채 남을 수 있는 화재 위험이 있기 때문입니다).
- **과열 가드**: ET 또는 BT 온도가 **250°C 이상**으로 감지되면, 슬라이더
  조작과 무관하게 즉시 정지(HSTOP) + 냉각(`COTIME`)을 전송하고 화면에 비상
  정지 사유를 표시합니다.
- **Artisan 이탈 시 자동 냉각**: 로스팅이 진행 중인데 Artisan과의 WebSocket
  연결이 **30초 이상** 끊긴 상태로 지속되면, 브리지가 자동으로 정지 + 냉각을
  전송하고 경고를 표시합니다(일시적인 재연결은 30초 유예 안에 재접속하면
  취소됩니다).
- **BLE 돌발 단절 알림**: 블루투스 연결이 예기치 않게 끊기면 조용히 실패하지
  않고 화면에 즉시 눈에 띄는 경고를 표시합니다.
- **정상 종료 시 안전 정지**: 앱을 정상적으로 종료하거나 연결 해제 버튼을
  누르면, 연결을 끊기 전에 항상 정지(HSTOP) 명령을 먼저 보냅니다.
- **쿨링 정지 버튼**: 앱 화면에 항상 표시되는 **[쿨링 정지]** 버튼을 누르면
  Artisan을 거치지 않고 브리지가 즉시 정지(HSTOP)를 전송합니다. 진행 중인
  냉각에 냉각 시작 명령(`COTIME`)을 다시 보내면 처음부터 재시작되는 로스터기
  특성 때문에, "냉각을 멈추는" 유일하게 안전한 방법은 재전송이 아니라 이 버튼
  (또는 Artisan의 COOL END, 즉 `COOLING_STOP`)입니다.
- **쿨링 50°C 자동정지**: 냉각 중 온도가 (연속 3회 판독 기준, 노이즈로 인한
  오작동 방지) 설정된 온도(기본 50°C, 3.7 참고) 이하로 내려가면 브리지가
  자동으로 정지(HSTOP)를 전송하고 화면에 알림을 표시합니다.
- **예열 목표온도 도달 알림**: 예열이 설정된 목표 온도에 도달하면 화면 알림과
  소리로 알려줍니다 — 벤더 앱과 동일하게, 투입(CHARGE) 시점을 놓치지 않도록
  돕는 기능입니다.

## 6. 후속 과제

- **Artisan 설정 프리셋(.aset) 파일 자동 로드**: `.aset` 파일 포맷이
  공식적으로 문서화되어 있지 않고, 이번 개발 단계에서는 실제 Artisan
  환경에서 왕복 검증할 방법이 없어 정확한 포맷 재현을 보장할 수 없었습니다.
  대신 앱 내장 [Artisan 설정 가이드]와 이 문서의 3장으로 동일한 정보를
  제공합니다. `.aset` 포맷이 확인되면, 3장의 설정을 그대로 담은 프리셋
  파일을 만들어 앱 배포물에 포함시키는 것을 다음 목표로 합니다.
- macOS 정식 빌드·서명·공증(notarization) — 경로 추상화(`pathlib`) 등 코드
  구조는 이미 대비되어 있으나, 실제 macOS 빌드 검증은 아직 이루어지지
  않았습니다.

## 7. 개발자 정보

- `CLAUDE.md`: 핵심 규칙·명령어. `docs/PROTOCOL.md`: 프로토콜 명세와 하드웨어 안전 규약(확정 명세).
- `docs/archive/plan.md`: 마일스톤별 구현 기록.
- `docs/ARTISAN_SETUP.md`, `docs/HARDWARE_PROTOCOL_NOTES.md`: 실기 검증 중
  기록된 세부 노트.
- 테스트: `py -m pytest tests/ -q` (pytest-xdist로 테스트 파일 단위 병렬 실행)
- **문제가 생겼을 때 진단 로그 늘리기**: 기본 로그 레벨은 INFO입니다. 환경
  변수 `SANDBOX_BRIDGE_DEBUG=1`을 설정하고 앱을 다시 실행하면 DEBUG
  레벨까지 로그가 남습니다(HPTEMP 자동 폴링, 원시 알림 프레임 hex 덤프
  등). exe 실행 전 PowerShell에서 `$env:SANDBOX_BRIDGE_DEBUG=1` 을 설정한
  뒤 같은 창에서 exe를 실행하면 됩니다. 로그 파일 위치는 1장과 동일하게
  `~/.sandbox_bridge/logs/`입니다.

---

## English Summary

**Sandbox Smart R1 - Artisan Bridge** is a cross-platform GUI (customtkinter)
that bridges the Sandbox Smart R1 coffee roaster (BLE) and Artisan roasting
software (WebSocket). It provides device scanning/connection and live ET/BT
temperature display; all actual roaster control (heat/fan/drum) happens from
Artisan's own sliders and event buttons, relayed safely by this bridge.

- **Run**: double-click `dist/RoastLink.exe` (no Python needed), or
  `py main.py` from source (`pip install -e ".[dev]"` first). Build the exe
  with `pyinstaller build.spec`.
- **Connect**: click "Scan for Devices", select your roaster, click "Connect".
  Enable "Auto-Connect" in settings to reconnect automatically on next launch.
- **Artisan setup** (see section 3 above for the full table): Device meter =
  WebSocket; Port config on the **WebSocket tab** (not Network) with Host
  `localhost` and the port shown on this app's screen (default `8080`), Data
  Request `getData`, Input1/Input2 = BT/ET, Mode `C` (leaving Input1/Input2/
  Mode blank is a common real-world cause of "no temperature shows up at
  all" -- the in-app setup guide calls this out explicitly); Sampling 2.0s;
  Events -> START = `PREHEAT`, CHARGE = `HSTART` (required for sliders to
  have any effect), DROP = `DROP`, OFF = `OFF`, COOL END = `COOLING_STOP`
  (as of M10, these are all bridge-side *safety tokens*, not raw wire
  commands -- see the important-change note in section 3.4 above: wiring
  Artisan directly to raw wire commands bypasses the bridge's safety net
  and was the root cause of a real "cooling won't stop" bug); Sliders -> Air
  = `DRAW {}` (not `FAN` -- the real wire command is `DRAW`), Drum =
  `DRUM {}`, Burner = `HEAT {}` (double-brace escaping required for custom
  slider commands). Use the in-app "Open Artisan Setup Guide" button to copy
  every command string exactly, instead of typing it by hand.
- **Preheat target / cooling auto-stop** (new in M10, section 3.7): the
  bridge's own settings panel -- not Artisan -- has two numeric fields:
  preheat target temperature (default 170C, 60-230C range; START now reads
  this live instead of a value hardcoded into Artisan) and cooling
  auto-stop temperature (default 50C, 30-80C range; the bridge auto-sends
  HSTOP once cooling drops to/below this for 3 consecutive readings).
  Reaching the preheat target shows an on-screen notice plus a sound, the
  same "time to CHARGE" cue the vendor app gives.
- **Roasting flow**: start this bridge and connect -> Artisan ON -> START
  (preheat) -> CHARGE once beans are in (this is what makes sliders take
  effect) -> adjust Air/Burner/Drum -> DROP -> COOL END (or the bridge's own
  "Stop Cooling" button, or just wait for the 50C auto-stop).
- **Safety features**: an always-visible red EMERGENCY STOP button (cancels
  preheat, then stops and cools down, no confirmation dialog); an
  always-visible "Stop Cooling" button (HSTOP only -- re-sending the
  cooling-start wire command `COTIME` while already cooling restarts the
  cycle instead of stopping it, which is why this is a separate
  button/token from COOL END/OFF -- as of M11, confirmed via vendor-app
  BLE capture that `COTIME`, not `COOLING`, is the real cooling-start
  command; `COOLING` never appears in the genuine app's traffic at all,
  see docs/PROTOCOL.md section 7); a forced stop-then-cool sequence whenever
  Artisan sends DROP/OFF; a 50C cooling auto-stop; an overheat guardrail
  that force-stops and cools if ET or BT reaches 250C; an automatic
  safety cooldown if Artisan's WebSocket client
  is gone for over 30 seconds during an active roast; a safety HSTOP sent on
  every clean disconnect/exit.
- **Diagnostics**: set the `SANDBOX_BRIDGE_DEBUG=1` environment variable
  before launching to get DEBUG-level logging (HPTEMP polling, raw
  notification frame hex dumps) in `~/.sandbox_bridge/logs/`.
- **Follow-up work**: an Artisan `.aset` settings preset file for one-click
  import is not yet implemented (the file format isn't officially documented
  and could not be round-trip verified against a real Artisan install this
  round) -- the in-app setup guide and section 3 of this document are the
  current fallback.
