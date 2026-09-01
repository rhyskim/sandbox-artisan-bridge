# Real-hardware BLE protocol notes (Sandbox Smart R1)

See `HANDOFF.md` for overall project status. This document is everything
learned empirically about the real device's BLE behavior during a live
debugging session — most of this is NOT documented anywhere else (the
reference repo, `jzarca01/artisan-sandboxsmart`, is itself described as a
reverse-engineering "attempt" and doesn't cover this).

## Device identifiers

- Advertised BLE name: `SandboxSmart R1 000076`
- Address (Windows-side MAC): `CF:05:01:00:00:76`
- Matches the app's `DEFAULT_DEVICE_NAME_HINTS` in `core/ble_controller.py`
  (`"SANDBOX"`, `"SMART R1"`, etc.) with no changes needed — `scan_for_devices`
  works correctly against the real device.

## GATT layout (from a live `client.services` dump)

Relevant service: `0000d0ff-3c17-d293-8e48-14fe2e4da212`, containing (among
others not used by this project):
- `0000ffa0-0000-1000-8000-00805f9b34fb` — write-without-response — this is
  `CONTROL_UUID` in `core/protocol.py`. All outgoing commands go here.
- `0000ffa1-0000-1000-8000-00805f9b34fb` — notify + read — this is
  `NOTIFY_UUID`. All incoming frames (both real temperature data and
  ACK/status frames) arrive here.

Also present but unused by this project: `0000ffd1`–`0000ffd5`, `0000fff1`,
`0000fff2`, `0000ffe0`, and a non-standard-looking UUID
`35343332-3130-0081-c2ad-0081bdd90081` (write-without-response) — none of
these were investigated; the reference implementation and this port only
ever use `ffa0`/`ffa1`.

## Frame types seen on the notify characteristic

`core/protocol.py`'s `parse_temperature()` recognizes exactly 4 hex prefixes
as real temperature frames; everything else returns `None` (logged as
`"Unrecognized notification frame"` at DEBUG level) and is correctly treated
as a non-temperature ACK/status frame:

| Hex prefix | Phase | Channel |
|---|---|---|
| `5054` | PT (Preheating) | ET |
| `4354` | CT (Roasting) | BT |
| `434c` | CL (Cooling) | ET |
| `4854` | HT | ET |

**Only `ET` was ever observed populated in this entire session — `BT` stayed
`None` throughout every test, including active heating.** This device may
simply not expose a second (bean) probe, or the `4354`/CT frame with its BT
mapping was never actually triggered. This is directly relevant to
HANDOFF.md §5.1 (temperature not displaying in Artisan) — worth checking
whether Artisan's WebSocket driver requires both ET and BT non-null.

### ACK/status frames decoded (ASCII, not temperature — correctly ignored by `parse_temperature`)

| Raw hex | ASCII | Seen after sending |
|---|---|---|
| `58414f4b` | `XAOK` | `HEAT <n>` |
| `58444f4b` | `XDOK` | `DRUM <n>` |
| `48314f4b...` | `H1OK...` | `HPSTART <timeout> <target>` (immediate ack) |
| `48324f4b` | `H2OK` | observed once, ~2s after a `DRUM 0` command during an active preheat — possible state-transition signal, meaning not confirmed |
| `48344f4b` | `H4OK` | part of the stop sequence, after `HSTOP` |
| `4835454e44` | `H5END` | part of the stop sequence, after `HSTOP` |
| `48364f4b32` (or `...31`) | `H6OK2` / `H6OK1` | part of the stop sequence, after `HSTOP` |

No ACK pattern for `FAN` was explicitly captured in a transcript, but `FAN`
commands were confirmed reaching the device and getting a `{"success":
true}` reply from the bridge in every test — presumably a similar `X_OK`
frame just wasn't captured in the specific logs reviewed.

## THE key finding: `HPSTART` is required for anything to physically happen

Reproduced independently, multiple times, via two different methods:

1. A standalone `bleak` script (bypassing Artisan entirely) that connected
   directly, sent `DRUM 30` then `HEAT 20`, and watched for 20+ seconds:
   only ACK frames (`XDOK`, `XAOK`) came back, ET never moved from its
   resting value, no `PT`/`CT` frames appeared at all.
2. The same script, this time sending `HPSTART <timeout> <target>` first:
   a `PT` frame appeared within ~1 second (`ET=22`ish, near room
   temperature), and kept streaming every ~1s afterward.

**Sustained test transcript** (target 45°C, `HPSTART` sent, then explicit
`DRUM 80`/`FAN 60`/`HEAT 90` sent ~2s later, observed for 45s, `HSTOP` sent
at the end):

```
t=  0.0s  ack: H1OK (HPSTART accepted)
t=  1.1s  ET 22C (PT)
  >>> sent DRUM 80, FAN 60, HEAT 90
t=  2.1s  ET 22C ... (ack XDOK, XAOK follow)
t= 24.3s  ET 26C
t= 33.3s  ET 32C
t= 42.4s  ET 40C
t= 47.5s  ET 43C
  >>> HSTOP sent
  ack: H4OK, H5END, H6OK2
SUMMARY: ET 22C -> 43C, +21C over 47s. Heater confirmed physically working.
```

**Live-injection confirmation** (this time through the actual running bridge
app, with Artisan simultaneously connected and HEAT/DRUM/FAN sliders already
set to 100/100/40 with *no* effect — then a second websocket client
connected to the same `ws://localhost:8299` port and injected a bare
`{"pushMessage": "PREHEAT 45"}`, followed by `getData` polls every 2s):

```
PREHEAT ack: {"success": true}
t= 2s   ET 24
t=16s   ET 25
t=22s   ET 26
t=28s   ET 28
t=30s   ET 30
```

Same session, same slider values, only difference is PREHEAT being sent —
temperature started climbing immediately. This rules out "the slider wiring
is broken" as an explanation on its own; the missing ingredient was always
the PREHEAT/HPSTART session.

**Conclusion:** bare `HEAT`/`FAN`/`DRUM` commands sent outside an active
`HPSTART` session are accepted at the protocol level (ACKed) but the
firmware appears to ignore them for actual actuation. Some kind of session
must be open first. This matches `core/ble_controller.py`'s existing
`_run_preheat()` implementation (already ported from the reference repo) —
the missing piece was purely on the **Artisan configuration** side (getting
a `PREHEAT <target>` pushMessage to actually fire — see
`docs/ARTISAN_SETUP.md` §5), not the bridge code itself.

## Open questions for next session (see HANDOFF.md §5 for full context)

- Does manual HEAT/FAN/DRUM control actually persist once inside an active
  PREHEAT hold, or does `_run_preheat`'s auto-re-issued `HPSTART` (on
  temperature dip below tolerance) silently override it? The early
  sustained test above suggests manual commands can coexist with an active
  PT phase, but the user's later, careful test run reported the opposite.
  Needs a clean, single-task (see HANDOFF §5.4) re-test.
- Is there a genuine device-firmware auto-cutoff a fixed time (~60s?) after
  reaching target-and-holding, independent of anything the bridge software
  does? The bridge's own `soak_duration=60` default does NOT send any stop
  command on completion (verified by reading `_run_preheat`'s code) — so if
  the roaster stops ~60s after reaching target, that must be either firmware
  behavior or an artifact of the overlapping-task bug (HANDOFF §5.4).
- What does the `H2OK` frame actually mean? Only observed once, following a
  `DRUM 0` command. Worth deliberately reproducing (send `DRUM 0` during an
  active, isolated single preheat session and watch closely) to see if it
  correlates with any real state change.
