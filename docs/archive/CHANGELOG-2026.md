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

