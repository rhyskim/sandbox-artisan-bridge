# Handoff: Sandbox Smart R1 ↔ Artisan Bridge

Last updated: 2026-07-25, after an extended real-hardware debugging session.

This document is the entry point for a new Claude Code session picking up this
project. Read this first, then `docs/ARTISAN_SETUP.md` (how to configure the
real Artisan app to talk to this bridge) and `docs/HARDWARE_PROTOCOL_NOTES.md`
(everything learned about the real device's BLE wire behavior) as needed.

## 1. What this project is

A GUI bridge (`customtkinter` + `bleak` + `websockets`) that sits between:
- a real **Sandbox Smart R1** coffee roaster (BLE), and
- **Artisan** roasting software (connects to us as a WebSocket client using
  its generic "WebSocket" device driver).

Architecture, threading model, and design principles are documented in
`CLAUDE.md` (project root) — read that for the "why" of the code structure.
`plan.md` has the full historical build log (milestones M1–M7); it's large
and mostly of historical interest now that the bridge is real-hardware
verified — this HANDOFF.md documents the *current* state instead.

## 2. Critical operational traps (read this before doing anything else)

1. **Two ways to run the app — they are NOT the same binary:**
   - `python main.py` (or `py main.py`) from the project root — runs from
     **current source**. Use this for all development/debugging.
   - `dist/SandboxArtisanBridge.exe` — a **frozen PyInstaller build that does
     NOT pick up source changes** until it's rebuilt (`build.spec` /
     pyinstaller). This caused significant real confusion during this
     session: the user repeatedly re-launched the old `.exe` out of habit
     after a source fix, and the bug appeared to "come back."
   - **Always confirm which one is running** before debugging a regression:
     `Get-CimInstance Win32_Process -Filter "Name='python.exe' or Name='SandboxArtisanBridge.exe'"`
     and check the `CommandLine`/`Path`.

2. **The log file is the single most useful diagnostic tool.** It lives at
   `C:\Users\user\.sandbox_bridge\logs\sandbox_bridge.log` (rotating,
   `RotatingFileHandler`, persists across app restarts — always read the
   very end via `tail`, don't assume you're looking at the current run).
   - Default log level is INFO (quiet). To see the actual JSON traffic
     between Artisan and the bridge (`getData` polls, `pushMessage`
     contents, raw BLE ACK frames), temporarily edit
     `src/sandbox_bridge/app.py`'s `main()`:
     ```python
     configure_logging(level=logging.DEBUG)  # needs `import logging` added at top
     ```
     Restart the app, reproduce, read the log, **then revert this edit**
     (remove the `import logging` too) — DEBUG level is very noisy and not
     meant for normal use. **As of this writing the edit is still in place
     (DEBUG is currently ON)** — revert it once the open issues below are
     resolved, or leave it if actively debugging.

3. **BLE allows only one central connection at a time.** If you want to run
   a standalone diagnostic script (raw `bleak.BleakClient`) against the
   roaster, the bridge app (or the `.exe`) must not be holding the
   connection — stop it first.

4. Real device for testing: BLE name `SandboxSmart R1 000076`, address
   `CF:05:01:00:00:76` (Windows-side MAC; see `docs/HARDWARE_PROTOCOL_NOTES.md`
   for full GATT details). Artisan's WebSocket port in the user's saved
   settings is **8299** (`~/.sandbox_bridge/settings.json`), not the code
   default of 8080 — always check `settings.json` or the app's own log
   ("Artisan websocket server listening on ws://localhost:PORT") rather than
   assuming the default.

## 3. What's fully verified working (real hardware, this session)

- BLE scan → connect → subscribe to notifications → write commands, all via
  the actual GUI app and via standalone `bleak` scripts. `scan_for_devices`'s
  name-hint filter (`DEFAULT_DEVICE_NAME_HINTS` in `core/ble_controller.py`)
  correctly matches the real device's advertised name — no changes needed.
- Artisan (real app, v4.0.2, Korean UI) connecting to our WebSocket server,
  polling `getData`, and receiving correctly-shaped JSON responses.
- Artisan sending `pushMessage` control commands (`HEAT`, `FAN`, `DRUM`) that
  reach `core/ws_server.py` → `core/bridge.py` → `core/ble_controller.py` →
  a real BLE write, with the device ACKing each one.
- **The roaster physically heats** when driven through `HPSTART` (see
  §4 and `docs/HARDWARE_PROTOCOL_NOTES.md`) — confirmed via real ET
  temperature rise on multiple independent test runs (direct `bleak` script,
  and live-injected `pushMessage` while Artisan was also connected).

## 4. One real code bug found & fixed this session

**Artisan sends slider values as floats** (e.g. `"HEAT 92.0"`, not
`"HEAT 92"`). `core/protocol.py`'s `encode_simple_command` used to do
`int(values[0])`, which raises `ValueError: invalid literal for int() with
base 10: '92.0'` — silently caught and logged by
`RoasterController.command_processor`'s catch-all, so it looked to the user
like "nothing happens" with no visible error.

**Fix applied:** parse as float first — `int(float(values[0]))` — in both
the single-value and multi-value branches. Added a regression test
(`test_encode_simple_command_single_value_float_string` in
`tests/test_protocol.py`). All 28 tests in `tests/test_protocol.py` pass.

This fix is real and should stay; it is unrelated to the open issues below.

## 5. Open issues — unresolved, needs the next session's attention

These are the user's own precise, corrected account of the most recent test
run (준비 → 시작 → 예열(PREHEAT) button → **heating did happen** → 투입
mid-preheat → 종료). Do not re-litigate whether PREHEAT is required — that
part is settled (see §6). The open problems are all *downstream* of a
working PREHEAT:

### 5.1 Artisan's UI never displays temperature — even while the roaster is confirmed actively heating

This is not intermittent — the user reports it **never** shows, across the
whole test run described above. Important: this is NOT the same as the
"ET/BT show `--`" symptom from earlier in the session (that one was just the
roaster being idle/no session open, and was correctly explained by the lack
of a PREHEAT session). This is different: the roaster IS in an active,
verified-heating PREHEAT session, and Artisan *still* shows nothing.

We independently proved, via a raw script that connects to the bridge's
websocket as a second client alongside Artisan and polls `getData` directly,
that **the bridge's own `getData` responses do contain correct, live-rising
ET values** during an active PREHEAT (see `docs/HARDWARE_PROTOCOL_NOTES.md`
§"Live temperature is real" for the exact transcript). So the wire protocol
is not the problem — something about how Artisan itself is configured to
receive/display ET/BT is.

**Leads to check next session:**
- `core/models.py`'s `RoasterState.et`/`.bt` are `Optional[int]`, and `.bt`
  is **always `None`** for this device (it appears to only ever report one
  channel, mapped to `"ET"` — see `docs/HARDWARE_PROTOCOL_NOTES.md`).
  Investigate whether Artisan's WebSocket device driver requires **both**
  ET and BT to be non-null before it will plot/display anything. If so,
  either (a) find an Artisan-side "single channel" mode, or (b) consider
  mirroring ET into BT as a stopgap (would need product-decision sign-off,
  this changes semantics).
- Re-check the `장비 설정 > ET/BT` tab's `곡선`(Curve)/`LCD들` checkboxes and
  the `교체` (swap ET/BT?) checkbox — screenshotted earlier in this session,
  never fully triple-checked against a live, confirmed-heating session.
  See `docs/ARTISAN_SETUP.md` for what was captured.
- Double check whether Artisan expects `ET`/`BT` as float rather than int in
  the JSON (`to_artisan_data()` currently emits Python `int`/`None` — `null`
  when unset). Try changing to float and see if that unblocks display.

### 5.2 HEAT/FAN/DRUM sliders have no effect once a PREHEAT session is active

Earlier in this session, manual HEAT/DRUM/FAN commands sent shortly after an
`HPSTART` DID appear to correlate with continued real temperature rise (see
the `test_hpstart_sustained.py` transcript in
`docs/HARDWARE_PROTOCOL_NOTES.md`). But the user's most recent, careful test
run reports the opposite: **during an active preheat, no slider had any
effect on the roaster.**

**Leading hypothesis (needs verification):** `core/ble_controller.py`'s
`RoasterController._run_preheat()` soak-hold loop automatically re-sends a
fresh `HPSTART` toward the *original* target whenever `ET` dips more than
`tolerance` (default 5°C) below `target_temp`:

```python
if diff < -tolerance:
    logger.warning(...)
    await self._write(encode_simple_command("HPSTART", str(timeout), str(target_temp)))
    soak_start = loop.time()
```

If the device treats a fresh `HPSTART` as authoritative (resetting its own
internal heat/fan/drum state), this would silently fight/overwrite the
user's manual slider adjustments — the roaster would just keep chasing the
original PREHEAT target regardless of what the user dials in. This needs a
controlled re-test: start a PREHEAT, then send one manual HEAT/DRUM/FAN
change and watch (a) whether a fresh `HPSTART` write appears in the DEBUG
log shortly after, and (b) whether the manual value actually persists at the
device or gets silently reverted.

### 5.3 "종료" (stop) does not immediately stop the roaster — it keeps running for ~60s more

The user is explicit that this is **not** explained by Artisan's WebSocket
connection closing (an earlier, since-retracted theory from this session).
Their account: pressing 종료 → roaster keeps heating → stops on its own
about a minute later, matching a pattern also seen in an earlier test run
the same day.

**What we know for certain:**
- Artisan's own WebSocket disconnect (however it happens — OFF button, or
  otherwise) does **not**, by itself, touch the BLE connection or cancel any
  running `_preheat_task` — `RoasterBridge`'s BLE session and
  `RoasterController`'s background tasks are completely independent of the
  Artisan-facing `ArtisanWebSocketServer` client lifecycle
  (`core/ws_server.py`'s `_unregister` only removes the socket from
  `self.clients`; nothing there touches `core/bridge.py` or the BLE layer).
  This is consistent with "roaster kept running after 종료" — nothing in
  the code *should* stop it just because Artisan disconnected.
- Only an explicit `"EXIT"` pushMessage (see `RoasterController.add_command`)
  triggers `_cancel_preheat()` + a real `HSTOP` write. Check whether
  Artisan's actual "OFF"/종료 button is configured to send `EXIT` as a
  pushMessage at all — if it isn't wired to send anything recognized, the
  bridge has literally no way to know the user wants to stop.
- `_run_preheat`'s default `soak_duration` is **60 seconds** — suspiciously
  close to the observed ~1 minute delay, TWICE, in two different test runs.
  But this soak loop, on completing, does **nothing except log and return**
  — it does not send `HSTOP` or any other command. So if the device stops
  heating ~60s after reaching target, that's either (a) a genuine
  device-firmware safety auto-cutoff independent of our software (plausible
  — many roasters refuse to hold indefinitely at temperature without further
  instruction), or (b) an artifact of the overlapping-task bug in §5.4 below
  confusing the timing.

**Recommended next step:** fix §5.4 first (so there's only ever one clean
`_run_preheat` task running), then re-test in isolation: start PREHEAT once,
do nothing else, and watch purely how long it holds before the device stops
on its own. That isolates "device firmware behavior" from "our bug."

### 5.4 Confirmed code bug: repeated PREHEAT triggers stack up overlapping tasks

`core/ble_controller.py`, `RoasterController.process_command()`:

```python
if isinstance(command, tuple) and command[0] == "PREHEAT":
    ...
    self._preheat_task = asyncio.create_task(self._run_preheat(target_temp, **kwargs))
    return
```

This **unconditionally overwrites** `self._preheat_task` without cancelling
any existing one first (contrast with `_cancel_preheat()`, which exists and
is used elsewhere — e.g. on `EXIT`/disconnect — but is never called here).
If the user presses a PREHEAT-triggering Artisan button more than once (or
Artisan reconnects and resends it), multiple `_run_preheat` coroutines run
concurrently, each independently writing `HPSTART` and monitoring/holding
against the shared `self.preheat_done` event and `self.state`. This is a
real, fixable bug — call `self._cancel_preheat()` (or at least cancel the
previous task) before assigning a new one. **Not yet fixed** — do this
first, since it's cheap and will make §5.3's investigation trustworthy.

### 5.5 Artisan Buttons tab wiring — worked, but the exact steps aren't fully documented

The user got a PREHEAT-sending button working in Artisan's
`설정 > 이벤트 > 버튼들` tab, but the precise final configuration wasn't
screenshotted after it started working (only the earlier, non-working
attempt was captured — see `docs/ARTISAN_SETUP.md`). If revisiting Artisan
config, ask the user to screenshot the current working Buttons tab row for
the record.

## 6. Settled, don't re-litigate

- **`HPSTART` (via a `PREHEAT <target>` pushMessage) is required** for the
  roaster to do anything physically. Bare `HEAT`/`FAN`/`DRUM` outside an
  active session are ACKed by the device (`XAOK`/`XDOK`-style frames) but
  produce zero physical effect — reproduced multiple times, independently,
  via both raw `bleak` scripts and live Artisan sessions. This is device
  firmware behavior, not a bridge bug. Full detail and raw frame transcripts
  in `docs/HARDWARE_PROTOCOL_NOTES.md`.
- Artisan's generic `WebSocket` device type is configured in
  **`시리얼 포트 설정 > 웹소켓` tab**, not the `장비 설정 > 네트워크` tab
  (that one is for Kaleido/Santoker/other branded integrations and is
  inert for a generic WebSocket device). Full field-by-field values in
  `docs/ARTISAN_SETUP.md`.
- Artisan Sliders need `기능설정 = 웹소켓 명령` + a `send({{"pushMessage":
  "HEAT {}"}})`-style command template (double-brace escaping, `{}` for the
  live value) — this is what the float-parsing bug in §4 was hit by. Full
  detail in `docs/ARTISAN_SETUP.md`.
