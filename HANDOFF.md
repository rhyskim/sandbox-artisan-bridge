# Handoff: RoastLink (Sandbox Smart R1 ↔ Artisan Bridge)

Last updated: 2026-12-04. v1.0.0-beta is shipped and live — this file now
covers day-2 operational tips only. Read `CLAUDE.md` first (architecture,
confirmed protocol spec, safety covenant); everything in §5 of the old
version of this file (Artisan not showing temperature, sliders not
responding, stop not working) was fully root-caused and fixed during v1
development — see `CLAUDE.md` §5-7 for the confirmed final behavior, or
`plan.md` for the full investigation history if you need it.

## 1. What this project is

A GUI bridge (`customtkinter` + `bleak` + `websockets`) between a real
**Sandbox Smart R1** coffee roaster (BLE) and **Artisan** roasting software
(connects as a WebSocket client). Product name is **RoastLink**; site/
downloads at https://roastlink.rhyskim.workers.dev.

## 2. Operational traps (read before debugging anything)

1. **Two ways to run the app — not the same binary:**
   - `python main.py` — runs current source. Use for all dev/debugging.
   - `dist/RoastLink.exe` — a frozen PyInstaller build that does **not**
     pick up source changes until rebuilt (`pyinstaller build.spec`).
     Always confirm which one is actually running before chasing a
     "regression" — it's easy to relaunch a stale exe out of habit.
2. **The log file is the best diagnostic tool**: `~/.sandbox_bridge/logs/
   sandbox_bridge.log` (rotating, persists across restarts — always check
   the tail, don't assume you're looking at the current run). Default
   level is INFO; set env var `SANDBOX_BRIDGE_DEBUG=1` before launching
   for DEBUG (raw BLE frame hex dumps, HPTEMP polling spam) — noisy,
   revert to unset for normal use.
3. **BLE allows only one central connection at a time.** A standalone
   diagnostic script (`bleak.BleakClient`) can't connect while the app/exe
   already holds the connection — stop it first.
4. **Real test device**: BLE name `SandboxSmart R1 000076`, address
   `CF:05:01:00:00:76`. Websocket port is whatever the app's settings show
   (`~/.sandbox_bridge/settings.json`, default 8080) — don't assume a
   fixed value, check the running app's own display or the log line
   `Artisan websocket server listening on ws://localhost:PORT`.
5. **Artisan config**: use `docs/아티산 설정.aset` (unchanged since app
   install — just re-check the port field matches) rather than re-typing
   `docs/ARTISAN_SETUP.md`'s field values by hand; the in-app "Artisan 설정
   가이드 열기" button has copy buttons for every value if the preset
   doesn't apply cleanly.

## 2.1 Before re-uploading the GitHub release asset

GitHub resets an asset's `download_count` to 0 whenever it's deleted and
re-uploaded (a new asset object, e.g. via `gh release delete-asset` +
`gh release upload`) — this already happened twice during v1 (exe rename,
brand-header rebuild). The site's download-count display compensates with a
cumulative offset (`roastlink` repo's `assets/download_count_offset.json`).
**Before ever re-uploading `RoastLink-windows.zip` again**: read the asset's
current `download_count` from `gh release view v1.0.0-beta --repo rhyskim/
roastlink --json assets`, add it to `offset` in that JSON file, commit+push
— otherwise the displayed count drops back down after the re-upload.

**New releases:** publish a new tag (don't replace assets): draft release with
`RoastLink-windows.zip`, set `offset` += the outgoing latest asset's
`download_count`, publish as latest, then merge the site change.

## 2.2 Working while the owner is using the app

The owner roasts with `dist/RoastLink.exe` from this folder. While it runs:

- **Don't build into `dist/`.** Build elsewhere (`build/` is gitignored):
  `pyinstaller build.spec --distpath build/fontfix/dist --workpath build/fontfix/work`
- **Don't run the app or tests against the real home directory.** Point
  `USERPROFILE` at a temp folder so settings (autoconnect, port) and logs
  stay untouched. GUI tests also open windows and can play alert sounds —
  isolate or silence them during a roast.

## 3. Test suite

`pytest` (308 tests as of 2026-12-04, `pytest-xdist --dist=loadfile` — each
test *file* gets its own process since GUI tests each create a Tk root).
Run before any commit: `pytest -q`.

## 3.1 Change log

- **2026-12-04 — preheat restarted after CHARGE, drum slow (user report,
  GitHub issue #4, `docs/bugs/2026-12-04-charge-during-preheat-hold.md`).**
  The soak loop outlived `HSTART`. Fixed in `process_command`; 7 tests, 5 of
  which failed before the fix. Verified on the real roaster and **released as
  `v1.0.1-beta`** (offset 40 → 42; v1.0.0-beta kept for rollback: re-mark it
  latest and set the offset back to 40). Download pages now carry a dated
  one-line fix note (`_build/content/*/download/index.html`) — update it with
  each release.
- **Open, not fixed:** Artisan commands sent while the roaster is not connected
  are queued and all run at connect time (seen 2026-12-04 18:20). A queued
  `PREHEAT` with no later `OFF` would start heating on connect.
- **2026-11-28 — unreadable Korean text (user report, `images/bug_1.png`).**
  Cause: customtkinter's default Roboto has no Hangul, so Tk substituted a
  per-machine font (extremely heavy on the reporter's PC, Gulim on the dev
  PC). Fix: `ui/theme.py::apply_ui_font()` (Malgun Gothic on Windows). The
  website CSS (`roastlink` repo) now names Malgun Gothic / Microsoft YaHei
  explicitly. **Released 2026-12-02:** the v1.0.0-beta asset
  `RoastLink-windows.zip` was replaced with the font-fixed exe (version label
  unchanged; only the exe differs, sha256 `73683675…`). Offset in
  `download_count_offset.json` raised 4 → 40 first, per §2.1. The previous zip
  is kept at `build/release-backup-2026-09-01/` (gitignored) for rollback.
  Site deploy: pushes to the `roastlink` repo silently stopped deploying
  after 2026-10-06 because the Cloudflare Worker was disconnected from GitHub
  (dashboard banner "disconnected from your Git account"). After reconnecting,
  the Worker had been re-linked to `rhyskim.github.io` — check Settings →
  Builds shows `rhyskim/roastlink`, and that the GitHub app has access to it.
  Fixed and verified live 2026-12-02 (font CSS and offset 40 served). After any
  push, confirm a Workers Builds check run appears on the commit. Not yet
  confirmed on the reporter's PC.

## 4. Reference docs

- `CLAUDE.md` — architecture + confirmed protocol/safety spec (read first).
- `docs/ARTISAN_SETUP.md` — Artisan config screenshots/field values.
- `docs/HARDWARE_PROTOCOL_NOTES.md` — raw BLE wire-protocol research notes.
- `plan.md` — full v1 milestone history (M1–M14), mostly archival now.
- `ROASTLINK_CONSOLE_BRIEF_ANSWERS.md` — technical Q&A written for the next
  planned project (RoastLink Console, a separate C#/WPF companion app) —
  covers this codebase's real-time data flow, multi-client support, and
  what would need to change to support it.
