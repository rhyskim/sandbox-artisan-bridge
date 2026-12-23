# Handoff: RoastLink (Sandbox Smart R1 ↔ Artisan Bridge)

운영 팁 전용 문서(현재 상태는 `docs/STATUS.md`, 규칙은 루트 `CLAUDE.md`).
v1 디버깅 서사는 `docs/archive/plan.md`, 변경 이력은 `docs/archive/CHANGELOG-2026.md`.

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

`pytest` (`pytest-xdist --dist=loadfile` — each
test *file* gets its own process since GUI tests each create a Tk root).
Run before any commit: `pytest -q`.

## 3.1 Change log

`docs/archive/CHANGELOG-2026.md`로 이동(원문 보존). 열린 이슈는 `docs/STATUS.md`.
Site deploy 점검법(요약): 사이트 저장소에 푸시한 뒤 커밋에 Workers Builds check run이 붙는지
확인할 것 — 2026-10에 Cloudflare↔GitHub 연결이 끊겨 조용히 배포가 멈춘 적 있음. 절차는 `/site-ops`.

## 4. Reference docs

- `CLAUDE.md` — 핵심 규칙·명령어 (항상 로드). `docs/PROTOCOL.md` — 프로토콜/안전 규약 상세 명세.
- `docs/STATUS.md` — 현재 상태 · `docs/DECISIONS.md` — 결정 기록
- `docs/ARTISAN_SETUP.md`, `docs/HARDWARE_PROTOCOL_NOTES.md`, `docs/bugs/`
- `docs/archive/` — `plan.md`(v1 M1–M14 역사), `CHANGELOG-2026.md`, `ROASTLINK_CONSOLE_BRIEF*.md`
  (다음 프로젝트 RoastLink Console 기술 검토). 대용량이므로 통째로 읽지 말 것.
