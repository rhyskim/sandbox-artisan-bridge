---
name: site-ops
description: 릴리스·사이트 운영 절차(상태 점검, 로그 확인, 배포, 롤백). 사용자가 직접 호출할 때만 실행.
disable-model-invocation: true
---

# 사이트·릴리스 운영

**운영 환경을 바꾸는 단계(★)는 매번 실행 직전에 대상과 명령을 보여주고 사용자 승인을 받는다.
이전 승인은 다음 단계로 이어지지 않는다.**

- 앱 릴리스 저장소: `rhyskim/roastlink` (GitHub Releases, 에셋 `RoastLink-windows.zip`)
- 사이트 저장소(별도): `C:\Users\user\Desktop\프로젝트\roastlink` — 정적 사이트(ko/en/zh),
  푸시하면 Cloudflare Workers Builds가 배포 → https://roastlink.rhyskim.workers.dev
- 이 저장소에서는 사이트 저장소 파일을 수정하지 말고, 수정이 필요하면 무엇을 바꿀지만 제안한다
  (사이트 저장소에서 작업할 때는 사용자 승인을 받고 그 경로에서 진행).

## 1. 상태 점검 (읽기 전용, 승인 불필요)
- 최신 릴리스/에셋/다운로드 수: `gh api repos/rhyskim/roastlink/releases/latest --jq '{tag:.tag_name,assets:[.assets[]|{name,download_count}]}'`
- 사이트 응답: `curl -sI https://roastlink.rhyskim.workers.dev/ko/download/`, offset: `curl -s .../assets/download_count_offset.json`
- 사이트 최근 배포: 사이트 저장소 커밋에 Workers Builds check run이 붙었는지(`gh api repos/rhyskim/roastlink/commits/<sha>/check-runs`).
  2026-10~12에 Cloudflare↔GitHub 연결이 끊겨 조용히 배포가 멈춘 전례 있음. 대시보드 Settings → Builds가 `rhyskim/roastlink`를 가리키는지 확인 필요.
- 로그: `~/.sandbox_bridge/logs/sandbox_bridge.log` 끝부분(현재 실행분인지 시각 확인).

## 2. 새 버전 릴리스 (태그 신규 발행, 에셋 교체 금지)
1. 사전: `py -m pytest -q` 통과, 실기 검증 결과 확인. 빌드는 `dist/`가 아닌 `build/` 하위로
   (`pyinstaller build.spec --distpath build/<이름>/dist --workpath build/<이름>/work`). 사용자가 `dist/RoastLink.exe`로 로스팅 중일 수 있음.
2. 현재 latest 에셋의 `download_count` 조회(위 1번 명령).
3. ★ 사이트 저장소 `assets/download_count_offset.json`의 `offset` += 위에서 조회한 값. 다운로드 페이지(ko/en/zh)의
   날짜 있는 수정 노트(`_build/content/*/download/index.html`)도 갱신. 커밋·푸시는 승인 후.
4. ★ 새 태그로 draft 릴리스 생성, `RoastLink-windows.zip` 업로드 → latest로 발행.
5. ★ 사이트 변경 머지 후 Workers Builds check run과 실제 사이트의 offset/노트 반영 확인.
6. 이 저장소에 `HANDOFF.md`/`docs/STATUS.md` 기록(`/handoff`).

## 3. 에셋 재업로드가 불가피할 때
GitHub는 에셋을 삭제 후 재업로드하면 `download_count`를 0으로 초기화한다. ★ 재업로드 **전에** 현재 count를
offset에 더해 푸시한다. 순서를 어기면 표시 횟수가 떨어진다.

## 4. 롤백
- ★ 이전 릴리스(예: v1.0.0-beta)를 latest로 다시 지정하고, offset을 직전 값으로 되돌린다
  (v1.0.0-beta→v1.0.1-beta 시 offset 40→42, 롤백 시 40).
- 사이트 롤백은 사이트 저장소에서 해당 커밋 revert 후 푸시(★), Workers Builds 반영 확인.
- 이전 zip 백업 위치: `build/release-backup-2026-09-01/` (gitignore됨).
- 릴리스 zip 구성: `RoastLink-v<버전>/`(README.txt, RoastLink.exe, RoastLink_Artisan_Preset.aset=`docs/`의 .aset). 버전은 `version_info.txt`·`pyproject.toml`·`CHANGELOG.md`를 함께 갱신.

## 알려진 약점
- 다운로드 횟수는 방문자 브라우저가 GitHub 비로그인 API(IP당 시간당 60회)를 직접 호출해 표시한다. 한도 초과 시 조용히 숨겨진다
  (`docs/STATUS.md` 열린 이슈).
