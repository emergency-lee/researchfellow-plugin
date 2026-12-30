# Plain Science

[스킬 ZIP 다운로드](https://raw.githubusercontent.com/emergency-lee/researchfellow-plugin/plain-science/dist/plain-science.zip) · [편집 지침](SKILL.md) · [ResearchFellow](https://github.com/emergency-lee/researchfellow-plugin/tree/main)

Claude Code와 Codex에서 연구계획서, 논문, 초록, 리뷰 답변을 쓰고 다듬는 독립 스킬입니다. 한국어로 요청하거나 메모를 건네도 원고는 영어로 작성합니다. 다른 언어가 필요하면 요청에 언어를 지정하세요.

ZIP에 담긴 스킬 지침과 참조 문서 네 파일은 모두 영어로 작성했습니다. 연구 플러그인이나 추가 실행 환경은 필요하지 않습니다.

## 개정판에서 다루는 예시

- 68단어의 결과 문단을 56단어로 줄이면서 분모와 비교 방향을 유지하는 방법
- 서론 두 문단을 재배열한 뒤 초고에 없던 주장이 들어갔는지 다시 읽는 방법
- 한 근거표로 구조화 초록과 80단어 이내 요약을 쓰는 방법

[검토 사례 12개](review-cases.md)로 편집 전후의 의미를 비교할 수 있습니다.

## 이렇게 씁니다

> 영어 초록을 200단어로 줄여 주세요. 주 결과의 비교군, 추적 기간, 보정 여부, 신뢰구간은 유지하고 교정본만 주세요.

> 표와 결과 문단을 비교해 분모가 바뀌거나 연관성을 인과로 표현한 곳만 짚어 주세요.

> 서론에 연구 질문이 늦게 나옵니다. 독자가 기존 연구의 공백을 이해하도록 문단을 재배열하고 바꾼 이유를 설명해 주세요.

## 어떤 표현을 지키나요?

**원문**
It is worth noting that, among the 60 respondents who completed follow-up, there were 15 respondents who reported fewer headaches after the schedule change.

**교정본**
Of the 60 respondents who completed follow-up, 15 reported fewer headaches after the schedule change.

추적 조사를 마친 60명이라는 분모를 유지했습니다. *reported*는 자기보고임을 밝히고, *after*는 일정 변경과 증상 변화의 시간 순서를 나타냅니다. 이 결과만으로 일정 변경이 두통을 줄였다고 쓸 수는 없습니다.

## 구성

| 파일 | 편집 범위 |
| --- | --- |
| [SKILL.md](SKILL.md) | 초안, 교정, 리뷰, 축약·번역 사이에서 작업 범위 결정 |
| [wording.md](references/wording.md) | 용어 선택, 주어와 동사, 간결성, 병렬 구조 |
| [structure.md](references/structure.md) | 독자, 논문 유형, 문장과 문단의 흐름 |
| [evidence.md](references/evidence.md) | 수치, 비교 방향, 인과, 불확실성 및 인용 대조 |

## 설치 위치

압축을 풀어 나온 `plain-science` 폴더 전체가 설치 단위입니다.

| 환경 | 설치된 지침 경로 | 호출 |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/plain-science/SKILL.md` | `/plain-science` |
| Codex | `~/.agents/skills/plain-science/SKILL.md` | `$plain-science` |

독립 스킬은 제공된 원고와 근거를 대조합니다. 통계 분석을 실행하거나 인용한 논문의 원문을 자동으로 검증하지 않습니다. 연구 단계별 검토와 분석 결과 연결은 ResearchFellow에서 지원합니다.

Anne E. Greene의 [*Writing Science in Plain English*](https://books.google.com/books?id=l6pBR29W7isC) (University of Chicago Press, 2013)의 공개 목차와 소개를 참고했습니다. 예문과 과학적 의미를 검수하는 절차는 이 스킬을 위해 작성했습니다.
