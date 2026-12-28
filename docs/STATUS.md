# 현재 상태 (STATUS)

갱신: 2026-12-28 · 갱신은 `/handoff`로. 현재 상태만 유지하고 작업 기록은 git에 맡긴다.

## 배포 상태
- 최신 릴리스: `v1.1.0-beta` (2026-12-28). 롤백용 `v1.0.1-beta` 유지(롤백 시 offset 42). 버전 내역은 `CHANGELOG.md`.
- 사이트: https://roastlink.rhyskim.workers.dev (별도 저장소 `rhyskim/roastlink`, Cloudflare Workers Builds)
- 다운로드 카운트 offset: 52 (릴리스 시 갱신 절차는 `HANDOFF.md` §2.1, `/site-ops`)
- 릴리스 zip 생성 스크립트: `build/v1.1.0/pack.py` (gitignore 폴더)

## 최근 한 일
- v1.1.0-beta 릴리스·사이트 반영. 실기 테스트 정상(사용자 확인, `docs/REALTEST_CHECKLIST.md`)
- 앱 저장소 브랜치 `feat/preheat-alerts-link-icon`은 **미푸시**

## 열린 이슈 (우선순위 순)
1. **다운로드 횟수가 사이트에서 안 보임** (2026-12-07 조사): 방문자 브라우저가 GitHub 비로그인 API(IP당 시간당 60회)를
   직접 호출하는데 한도 초과 시 조용히 숨겨짐(`catch`가 에러를 삼킴). 이 PC에서 한도 소진 확인됨.
   근본 해결안: Worker 프록시+캐시(토큰은 Cloudflare 시크릿). 미착수, 사용자 결정 대기. 코드 위치: 사이트 저장소 다운로드 페이지 스크립트.
2. **연결 전 큐잉된 Artisan 명령이 연결 시 한꺼번에 실행됨** (2026-12-04 관찰): `PREHEAT`만 큐에 있고 `OFF`가 없으면
   연결 즉시 가열 시작 가능. 미수정. 안전 관련이므로 수정 시 `core/` 규칙 적용.
3. 최소 창 높이 745: 개발자 PC(1920×1200)는 정상, 1366×768 저해상도 화면은 **확인 필요**
4. 12-02 글꼴 수정이 제보자 PC에서 해결됐는지 **확인 필요**.

## 의도적 보류 (수정 안 함, 사유는 `docs/DECISIONS.md`)
- 활성 세션 중 "쿨링 정지"가 냉각을 시작함(FAQ로 문서화). 예열 도달 알림의 잔열 오발동은 이미 가드가 있어 더는 해당 없음

## 주의점
- 정리 대상 미추적 파일: 복사본 zip, `.aset` 중복(루트·docs), mp3 중복, `images/use.png`·mp4 — 사용자 판단 대기.
- `pyproject.toml` 버전이 0.1.0(실제 1.0.1-beta와 불일치), 코드 수정 금지 범위라 그대로 둠.
- 사용자가 `dist/RoastLink.exe`로 로스팅할 수 있음: `dist/`에 빌드 금지, GUI 테스트·실제 홈 디렉터리 사용 주의.
- 테스트 개수는 낡기 쉬워 적지 않음. `py -m pytest -q`로 확인.
