# Artisan configuration notes (real-hardware session, Artisan 4.0.2, Korean UI)

See `HANDOFF.md` for overall project status. This document is the detailed
"how do I make Artisan actually talk to the bridge" reference, reconstructed
from a long trial-and-error session with a first-time Artisan user. Several
of these steps are genuinely non-obvious in Artisan's UI — that's why they're
written down in this much detail.

Official Artisan docs used as sources during this session (fetched live,
worth re-checking for updates):
- https://artisan-scope.org/devices/websockets/
- https://artisan-scope.org/docs/events/

## 1. Toolbar buttons — what they actually are

In the main Artisan window, left to right (Korean labels seen in this
session): `초기화`(Reset) / `준비`(this is the **ON/OFF device-connection
toggle** — after pressing it, its own label changes to `끄기`(Off)) /
`시작`(Start — begins Artisan's own recording session/timer; this is
**not** the same thing as opening a session on the physical roaster).

**Do not confuse `준비`/`끄기` (device connection toggle) with `시작`
(recording start).** Pressing `시작` alone, with no device connected,
still transitions to the roasting-graph screen and starts a clock — with a
flat/no temperature line, since no data source is attached. This looks like
"it started" but nothing is actually connected.

## 2. The generic WebSocket device — host/port config location

**Wrong place (does nothing for a generic WebSocket device):**
`장비 설정` dialog → `네트워크` tab. This tab has per-brand sections
(Santoker, Kaleido, Mugma, ColorTrack, Shelly 3EM Pro, Shelly Plus Plug) —
these are Artisan's built-in integrations for those *specific* roaster
brands. Filling in Kaleido's or Santoker's host/port here has **zero
effect** if your selected sensor type is the generic `WebSocket`, not
`Kaleido`/`Santoker`. This cost a lot of debugging time early in the
session (zero `pushMessage` traffic ever reached the bridge until this was
found).

**Right place:** a *separate* dialog, `시리얼 포트 설정` (Serial Port
Settings) → `웹소켓` (WebSocket) tab. Fields confirmed working:

| Field | Value used |
|---|---|
| 호스트 (Host) | `localhost` |
| 포트 (Port) | `8299` (must match `settings.json`'s `ws_port` / the app log's "listening on ws://localhost:PORT") |
| 통로 | `WebSocket` |
| 신분증 (ID) | `0` |
| 타임아웃: 잇다/다시 연결/의뢰 | left at defaults (4.0s / 0.2s / 0.5s) |

Node field-name mapping (these configure what JSON *keys* Artisan uses on
the wire — the bridge's `core/ws_server.py` expects literally `id`,
`command`, `pushMessage`; extra keys like `roasterID` are harmless and
ignored):

| Label | Value |
|---|---|
| 메시지 ID | `id` |
| 컴퓨터 ID | `roasterID` |
| 명령어 | `command` |
| 데이터 | `data` |
| 메시지 | `pushMessage` (shown truncated as "pushMess" in the narrow UI field — full value is `pushMessage`, confirmed by matching wire traffic in the log) |
| 데이터 요청 (command value for status polls) | `getData` |
| 투입 (Charge command value) | `startRoasting` (Artisan's own default — **not** currently used by anything in the bridge; see HANDOFF §5.5/5.3 re: 투입/종료 semantics) |
| 배출 (Drop command value) | `endRoasting` (same caveat) |

Confirmed working via live DEBUG log: Artisan sends e.g.
`{"command":"getData","id":21664,"roasterID":0}` and the bridge replies
`{"data": {"ET": ..., "BT": null, "ET_ror": 0.0, "BT_ror": 0.0, "status": ""}, "last_command": "getData", "id": 21664}`.

## 3. ET/BT tab (in the `장비 설정` dialog)

- `센서` (Sensor) radio button selected, dropdown = `WebSocket`. (The `PID`
  radio + Fuji PXG/PXR fields are for actual PID hardware controllers —
  irrelevant here, leave unselected.)
- `제어버튼` (Control button) checkbox — **must be checked** to make the
  Heat/Fan/Drum/SV sliders appear at all on the roasting screen. Unchecked
  is the default and looks like "there's no way to control the roaster from
  here," which is misleading.
- `곡선`(Curve)/`LCD들` checkboxes for ET/BT, plus a `교체` (swap?)
  checkbox — captured in an earlier screenshot but **not yet fully
  re-verified against a confirmed-heating session** where temperature still
  didn't display. See HANDOFF.md §5.1 — this is an open lead.

## 4. Sliders (설정 → 이벤트 → 슬라이더들 tab)

Rows are fixed: 공기(Air/Fan), 드럼(Drum), 댐퍼(Damper — **leave unchecked,
this device's protocol has no damper concept**, see `core/protocol.py`),
버너(Burner/Heat).

For each row you want live control over, two columns must both be set —
leaving either blank means **nothing gets sent, silently, with no error
anywhere**:

- `기능설정` (Function) = **웹소켓 명령** (WebSocket Command)
- `명령어` (Command) = a `send({...})` template. **Artisan's custom
  slider/button actions require doubling every literal JSON curly brace**
  (`{{`, `}}`); the single, un-doubled `{}` is the placeholder that gets
  replaced with the slider's live value:

  | Row | 명령어 |
  |---|---|
  | 버너 (Heat) | `send({{"pushMessage": "HEAT {}"}})` |
  | 드럼 (Drum) | `send({{"pushMessage": "DRUM {}"}})` |
  | 공기 (Fan/Air) | `send({{"pushMessage": "DRAW {}"}})` (M9 correction: the device's real wire command for air/fan speed is `DRAW`, not `FAN` — `FAN` is not a command this device recognizes at all, see `docs/PROTOCOL.md` §5.1. The bridge now also tolerates a leading `FAN` token as an alias and rewrites it to `DRAW`, but configuring Artisan with the correct `DRAW` command directly is recommended.) |

**Important:** Artisan sends the slider's value as a **float string**, e.g.
`"HEAT 92.0"`, never `"HEAT 92"`. The bridge's `core/protocol.py` used to
crash on this (`int("92.0")` → `ValueError`) — now fixed (see HANDOFF §4).
If you see commands silently do nothing again in the future, check the log
for `invalid literal for int()` first.

Confirmed working via live DEBUG log, e.g.:
`{"pushMessage":"HEAT 100.0","id":21873,"roasterID":0}` → bridge replies
`{"success": true}` → BLE notification `58414f4b` (ASCII `XAOK`) received
from the real device shortly after.

## 5. Buttons (설정 → 이벤트 → 버튼들 tab)

**This tab has a different column layout than Sliders** — no visible
`명령어` (Command) column in the base view:

| 라벨 | 설명 | 타입 | 값 | 기능설정 | 참고문헌 | 표시여부 | 색상 | 글자색상 |
|---|---|---|---|---|---|---|---|---|

A first attempt here failed silently: a button labeled "PreHeat" with
`타입 = 버너` (Burner) and `값 = 100` looks like it should preheat, but
**`타입 = 버너` just means "set the Burner output to a fixed value" — it is
the button-equivalent of snapping the Heat slider to 100, not a custom
`PREHEAT` wire command.** With `기능설정` left blank, it also sent nothing
at all (same silent-no-op failure mode as an unconfigured slider).

**What eventually worked:** wiring `기능설정 = 웹소켓 명령` on the button
with a `send({{"pushMessage": "PREHEAT 100"}})`-style command template (no
`{}` placeholder needed for a button — the value is fixed, unlike a
slider). This was confirmed working — the app log showed
`Preheat: target 100 reached, holding for 60s` shortly after, and the real
roaster's ET climbed accordingly.

**Not yet re-screenshotted:** the exact final state of the Buttons tab
row(s) after they started working. If revisiting, get a fresh screenshot of
the working config for the record — the screenshot on file
(`PreHeat.png` in the project root, if not already cleaned up) is the
*non-working* attempt only.

## 6. Known-inert configuration (don't waste time here)

- The `장비 설정 > 네트워크` tab's Kaleido/Santoker/etc. sections — see §2.
  Harmless to leave populated (localhost:8299, as the user has them), just
  not the thing actually wiring the connection.
- `투입`/`배출` (Charge/Drop) default command values `startRoasting` /
  `endRoasting` (§2 table) — these are Artisan's own built-in event-marker
  strings for the WebSocket protocol's dedicated node keys, and are
  **separate from** the generic `이벤트 > 버튼들` mechanism in §5. Whether
  the bridge should do anything special on `투입`/`배출` (vs. them just
  being pass-through commands the device firmware ignores, per
  `core/protocol.py` not recognizing them) is an open product question —
  see HANDOFF.md §5.3.
