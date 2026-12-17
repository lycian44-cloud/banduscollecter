# Changelog

이 프로젝트의 변경 사항을 기록합니다.

## v0.1.10

- Band 페이지가 느리게 뜰 때 **피드/상세 콘텐츠 준비 전 수집이 종료되던 문제** 수정
- 개발 실행 시 로컬 `.cache/playwright-browsers`를 자동 사용하도록 개선(로그인 브라우저 실패 방지)
- UI **GitHub Release 기반 업데이트 확인/다운로드/설치** 기능 추가
- Windows 설치본 빌드 스크립트 정리 (`build/windows/build_release.ps1`)

## v0.1.1

- Band 페이지가 느리게 뜰 때(약 10초) **피드/상세 콘텐츠 준비 전 수집이 종료되던 문제** 수정  
  - 피드 카드·상세 본문이 보일 때까지 대기 (`BAND_FEED_READY_TIMEOUT_SECONDS` 등)
  - 네비게이션 타임아웃 기본값 상향(`BAND_NAVIGATION_TIMEOUT_MS`, 기본 30초)
- post_id 상세 페이지가 삭제/비공개 등으로 **다른 글로 리다이렉트**될 때 잘못된 글이 붙는 것을 방지(가드 추가)
- 수집 사전 경고에서 **저장된 세션(`BAND_SESSION_STATE_PATH`)** 경로를 고려하도록 개선(운영 환경에서 이메일/비밀번호 저장 대신 세션 저장 권장)
- 웹 대시보드에서 텔레그램 설정 저장 시 **`.env` 파일 쓰기 기능을 기본 OFF**로 변경  
  - `DASHBOARD_ALLOW_ENV_WRITE=true`일 때만 `.env`에 영구 저장
  - 영구 저장을 켤 때는 `DASHBOARD_SECRET` 설정을 요구/권장하도록 강화
- `POST_ID_DECREMENT_TIME_BUDGET_SECONDS` 자동 계산(기간 기반)에서 **일(day)당 시간 예산을 상향**하고, **최대 시간 예산 상한도 확대**
  - 웹 UI의 자동 힌트 값도 서버 기본값과 동일하게 동기화

## v0.1

- 초기 공개 버전
- 네이버 Band 게시글 수집(기간/작성자/키워드 필터)
- 결과 엑셀 저장 및 이미지 로컬 다운로드
- PyQt6 UI 및 로컬 웹 대시보드(로그 SSE)

