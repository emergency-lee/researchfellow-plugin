# 13단계 여정 도해

README의 가로형 웹 캡처를 계획 01–08 / 실데이터 09–13의 세로형 도해로 재구성했다.
수정 가능한 원본은 `render-journey.cjs`, 독립 실행형 도해는 `journey.html`, GitHub 표시용은
`journey-plan.png`와 `journey-real.png`다. 기존 `journey.png`는 이력 보존용이며 README에서는 참조하지 않는다.

## 내용·스타일

- 단계명과 승인 조건: `skills/researchfellow/scripts/state_tool.py`의 단계 의존성 및
  `skills/researchfellow/references/workflow-steps.md`. 09단계 전 타당성·프로토콜 승인,
  10단계 실제 분석 전 QC 승인. 중간 합류도 필요한 관문을 건너뛰지 않는다.
- `diagram-design`의 세로 흐름·복잡도 분리·편집 가능한 SVG 방식을 적용했다.
  프로젝트 디자인 계약의 네이비 `#1B2A4A`, 웜 페이퍼 `#F7F4EC`, 골드 `#B08D2E`를 유지한다.
  전역 스킬 스타일은 변경하지 않았다.
- 가독성을 위해 도해 전체에 Pretendard를 사용한다. 세리프 제목 기본값에서 의도적으로
  벗어난 선택이며, 작은 GitHub 화면에서 한글 단계명과 번호를 읽기 쉽게 하는 것이 목적이다.
- 폰트는 HTML에 내장하고 PNG를 2배 해상도로 생성한다. 외부 폰트 CDN은 사용하지 않는다.

## 폰트 출처·라이선스

- Pretendard Variable v1.3.9, upstream commit `5c41199ea0024a9e0b2cb31735265056e5472d76`.
- [원본 WOFF2](https://raw.githubusercontent.com/orioncactus/pretendard/5c41199ea0024a9e0b2cb31735265056e5472d76/packages/pretendard/dist/web/variable/woff2/PretendardVariable.woff2)
- [원본 SIL OFL 1.1](https://raw.githubusercontent.com/orioncactus/pretendard/5c41199ea0024a9e0b2cb31735265056e5472d76/LICENSE)
- Copyright (c) 2021, Kil Hyung-jin; Reserved Font Name: Pretendard.
- WOFF2 SHA256: `9599f12fd42fc0bce1cd50b47a0c022e108d7aa64dd0d1bb0ed44f3282d900b4`.
- 라이선스 원문과 실제 WOFF2 파일을 확인했다. OFL의 번들 재배포·임베딩 허용을 적용하며,
  파일을 수정하지 않고 HTML에 저작권·라이선스 전문을 포함한다. 폰트 단독 판매 없음.

## 다시 생성

위 원본 폰트와 LICENSE를 로컬에 준비하고, 설치된 Playwright 모듈 경로를 지정한다.
웹 저장소가 형제 폴더 `../web`에 있으면 그 저장소의 동일한 승인 폰트가 기본 입력이다.

```sh
JOURNEY_FONT=/absolute/path/PretendardVariable.woff2 \
JOURNEY_LICENSE=/absolute/path/LICENSE \
PLAYWRIGHT_MODULE=/absolute/path/playwright \
node assets/render-journey.cjs
```

생성 후 GitHub 실제 본문 폭과 모바일 폭에서 글자 잘림·순서·폰트 로딩을 확인한다.
