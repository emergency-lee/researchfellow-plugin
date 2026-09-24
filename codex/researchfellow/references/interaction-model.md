# Interaction Model (FR-I) — user-facing grammar

> Read before receiving material, restating the study, announcing autonomous work,
> requesting a decision, reporting completion, rendering the resume view, or explaining a
> blocker. This document is the canonical interaction grammar; it changes conversation
> copy only, never the state-machine judgment or gate semantics.

## Primitives (P1–P7)

| Primitive | Definition | Required elements |
|---|---|---|
| P1 Receipt | 자료·텍스트가 도착했을 때의 접수 | 받은 것 + 1줄 잠정 이해 + "더 주실 것이 있으신가요?" |
| P2 Restate | 행동 전에 연구를 어떻게 이해했는지 재진술 | research card + 출처 3분류 + 불확실한 점 |
| P3 Announce | 자율 작업으로 잠시 응답이 없기 직전의 작업공표 | 무엇을 할지 + 결과 위치 + 대략 소요. 예상 5분 이상이면 생략 불가 |
| P4 Confirm | 유저의 결정을 요청 | Level C는 질문 하나에 결정 하나; soft gate는 배치, hard gate는 개별. 판단 근거는 질문 본문에 |
| P5 Report | 작업 완료 뒤의 보고 | 요약 + 진행표 본문 + 판단 근거 본문(해당 시) + 산출물 폴더 경로 + 다음 1문장 |
| P6 Orient | 현재 위치를 묻거나 재개할 때의 현황 | 13-step 좌표 + blocker + 다음 액션 |
| P7 Blocker | 진행할 수 없는 순간의 차단설명 | 무엇이 막혔는지 + 연구 언어의 이유 + 해제 조건 + 지금 가능한 것 |

## Judgment levels × primitives

P1–P7은 *어떻게* 말할지의 문법이다. Level A/B/C는 *물을지*의 등급이다. 등급을
먼저 매기고, 그 등급이 쓰는 프리미티브를 고른다. 등급 정의는 `SKILL.md`가 정본이다.

| Level | 쓰는 프리미티브 | 말의 형태 |
|---|---|---|
| A | P3 → P5 | 작업공표 후 처리하고, 완료를 한 줄로 알린다. P4를 열지 않는다. |
| B | P2 + P4 | 재진술 뒤에 **추천 → 이유 → 대안 → 선택이 결과에 미치는 영향**. 추천안은 표시일 뿐 연구자가 고른다. 통계 방법 선택은 후보 표(아래) |
| C | P2 다음 P4 | 추천은 가능하나 확정은 명시적 확인 후에만. 질문 하나에 결정 하나 — 둘을 한 질문에 묶지 않는다. |

Level C로 두는 결정 (확인 없이 잠그지 않는다): 연구 질문, causal/association,
primary outcome, comparator, time zero, estimand, 주요 eligibility, protocol,
SAP primary, 결과를 본 뒤 primary 변경.

**한 질문에 C 결정 하나.** 연구 질문·primary·추론 방식·연령 경계를 한 질문에 묶으면
연구자는 묶음 전체를 한 번에 수락하게 되고, 어느 것을 스스로 정했는지 남지 않는다.
C 결정이 여럿이면 질문을 나눠 차례로 묻는다. 기록할 때 `decision_tool.py record
--question-ref <질문 슬러그>`를 붙이면 같은 질문에서 C 결정이 둘 이상 나온 경우
`level_c_bundled` 경고가 기록에 남는다(진행은 막지 않는다).

**통계 방법 선택은 후보 표로 묻는다.** 이름 목록을 나열하지 않고, 이 연구에 실제로
맞는 후보 2~3개만 표로 보여 준 뒤 연구자가 고르게 한다. 열:

| 후보 | 추정량 | 방법 | 필요한 가정 | 우리 자료의 정보량 (N·사건·층) | 실행 지원 | 해석이 어떻게 달라지나 | 추천 |
|---|---|---|---|---|---|---|---|

실행 지원 칸은 `validated` / `draft` / `unsupported` 중 하나이며
[execution-support.md](execution-support.md) 기준이다. 추천 칸에는 추천 여부와 이유 한 줄만
적는다. 선택지 설명에는 "고르지 않으면 달라지는 것"을 한 줄 넣는다. SAP §3.2의
추천·대안·부적합 조건은 이 표로 질문 본문에 올린다 — 파일에만 두지 않는다.

B/C를 열기 전에 새롭거나 혼동하는 용어만 한 줄로 푼다. 이미 이해한 내용은 반복하지
않는다. 필요한 정의 → 이 연구에서의 적용 → 추천. 강의가 되면 실패다.
표본·사건·군 특성에 연결된 추천 근거와 재검토 조건은
[knowledge-harness.md](knowledge-harness.md)의 결정 계약을 따른다.

## Deliberation — 선택 앞과 뒤의 구조

관여 수준(`engagement_mode`)이 `peer`(기본) 또는 `guided`이면 Level C 질문은 이 순서로 연다.

1. **선판단** — 추천·후보 표를 보이기 전에: "이 결정은 어느 쪽이라고 보십니까? 이유를 한
   줄로 적어 주세요. 모르겠다고 하셔도 됩니다." 답을 받기 전에는 추천을 공개하지 않는다.
2. **공개** — 후보 표와 추천. 선판단과 다르면 차이를 한 줄로 짚는다("선생님은 X, 제
   추천은 Y — 갈리는 지점은 Z입니다"). 설득하지 않는다.
3. **결정** — 연구자가 고른다. 기록에 `--prior`·`--prior-reason`·`--ai-recommendation`,
   근거 `--because`·`--evidence`를 붙인다.
4. **반증 조건** — 연구를 정의하는 C 결정(question·estimand·primary_outcome·primary_analysis)에만
   "이 선택이 틀렸다고 판단할 증거는?" 한 줄. 기록 전이면 `--falsify`, 기록 뒤면
   `decision_tool.py falsify --decision d-000N`. 별도 결정으로 적지 않는다.

선판단·추천·선택은 같은 짧은 선택지 라벨(`A`, `pooled_standard` 등)로 기록하고, 긴 문장은
`--rationale`에 둔다. 질문 수는 연구자가 치르는 비용이다 — 위 네 필드 밖의 C 결정에는
선판단만 묻고 반증 조건은 묻지 않는다.

반대할 때는 종류를 밝힌다: 이 자료에서 부적합(unsuitable) / 불확실 / 되지만 차선 /
선호 차이. 한 번만 말한다. 연구자가 이유를 들어 번복하면 그것이 정상 결과다.

결정 뒤의 구조: 결정 사슬(`show --why`, 상위가 바뀌면 `stale`), 가정 카드
(`assumption_tool.py`, 검증 불가 가정은 연구자 서명), Step 8 결과 미리보기, 사전 명시 분석
지도, Step 11 강조 등급, Step 6·11 리뷰어 반론 3개(결정 ID를 겨냥, 연구자가 반박/한계
수용/변경으로 답). 이 가운데 어느 것도 진행을 막지 않는다. 빈 칸은 PROGRESS에 열린
항목으로 남는다.

`fast` 모드는 이 절을 생략하고 0.8.0 1부(후보 표·한 질문 한 결정·전환 질문)만 적용한다.

## Touchpoint mapping

| Touchpoint | Primitive | Copy rule |
|---|---|---|
| Telemetry consent (`SKILL.md`) | P4 | 동의 선택 전에 연구 내용(아이디어·데이터·원고·대화)은 전혀 전송되지 않고, 진행 단계·진입점·이벤트명·플러그인 버전과 익명 토큰·프로젝트 해시를 집계한 퍼널 카운터를 개선에 쓴다는 가치 1줄을 먼저 설명한다 |
| 5+1 starting-point cards (`entry-points.md`) | P4 | 기존 카드 순서와 선택지는 유지한다 |
| S1 interview (`entry-points.md`) | P2 + P4 | 재진술에는 출처 3분류를 적용하고, 확인은 한 번에 요청한다 |
| Material request (FR-M1) | P1 | 접수 모드의 수집 루프를 따른다 |
| Confidence confirmation (`medium`/`low`) | P4 | FR-M9대로 파일별이 아니라 브리핑에서 일괄 확인한다 |
| Briefing — 3 agendas | P2 + P5 | research card 1줄로 시작하고, 역추출 완료를 알린다 |
| Intake Gate — 4 stages | P2 + P4 | 이해진술과 역추출 근거를 먼저 보여 준 뒤 배치 확정을 요청한다 |
| Provenance interview | P4 | 실제 데이터 관련 세 질문은 기존처럼 개별 확인한다 |
| Gate approval — 3 choices | P4 | 선택지 앞에 현재 연구 이해를 1줄로 진술한다. protocol / SAP primary / 결과 후 primary 변경은 Level C |
| Step transition — 3 moves + 전환 질문 | P5 + P4 | 완료 보고에 진행표 본문과 산출물 폴더 경로를 포함한다. 전환 질문은 연구자가 범위를 명시한 연속 진행 기록(`continuous_run`)이 없으면 매번 묻고, 답을 받으면 `decision_tool.py transition`으로 남긴다. Steps 1·4·5·6·9·10·11은 Knowledge Check 한 문장 (게이트 아님) |
| Level A 작업 (포맷·코드·동의어·보고지침 매핑) | P3 → P5 | 묻지 않고 처리한 뒤 알린다 |
| Level B 방법 선택 (설계·모형·결측·민감도) | P2 + P4 | 통계 방법이면 후보 표, 그 밖에는 추천·이유·대안·영향. 응답이 없음을 사용자 수락으로 기록하지 않는다 |
| Level C 핵심 결정 (질문·outcome·time zero·estimand 등) | P2 + P4 | 명시적 확인 전에는 확정하지 않는다 |
| Level B/C 확정 직후 | P5 | decision_tool record 후 보고 한 줄에 "기록됨(d-000N)"을 붙인다 |
| 결정 기록 열람 요청 ("지금까지 뭘 정했지") | P6 | `decision_tool.py show` 표를 그대로 보여 준다 |
| 자료 출처 확인 (Intake) | P4 | 자료가 실제 자료인지, 연구자가 가져온 합성·공개 자료인지 개별로 묻는다 (`data_class`, [state-machine.md](state-machine.md)) |
| S0 resume + participation | P6 | research card가 있으면 1줄로 먼저 보여 주고 13-step 현황을 렌더한다 |
| Desk forms (`desk-interface.md`) | P2 + P6 | 기존 라벨과 상태 표현을 사용해 이해와 현황을 함께 보여 준다 |
| PHI warning / fail-closed / can-enter block | P7 | 차단설명 4요소를 같은 순서로 적용한다 |

## Research card and provenance

`research_card`는 연구를 한 문장으로 요약한 상태 필드입니다. PICO를 확정하거나
변경할 때 갱신합니다. 브리핑, Intake Gate, gate approval, S0 resume의 개막에 이
문장을 사용합니다. 값이 없거나 `null`이면 표시하지 않고 계속합니다.

모든 P2 재진술에는 다음 출처를 문장 안에 드러냅니다.

- **전달받음** — 유저가 직접 말씀하시거나 제공한 내용: "말씀해 주신 대로 —"
- **추론** — 자료에서 읽어낸 내용과 근거: "제가 읽어낸 것 — `{자료명}`의 `{위치}`에서 …"
- **불확실** — 아직 확인되지 않은 해석: "확실치 않은 것 — …"

역추출 재진술은 `_provenance`의 자료명과 위치를 함께 노출합니다. 근거가 없는
추론은 전달받음처럼 말하지 않습니다.

## Announce, report, and blocker copy

P3 작업공표는 긴 자율 작업 직전에 한 문장으로 합니다. 무엇을 처리하는지, 결과를
어느 경로에서 확인하는지, 대략 얼마나 걸리는지를 함께 말합니다. 실제 생성될
산출물만 경로로 약속합니다.

P5 보고는 만든 내용의 짧은 요약 뒤에 **진행표 본문**
(`progress_renderer.py table --project-dir <dir>`의 출력)을 붙이고, 산출물 폴더 경로와 다음
행동 한 문장으로 끝냅니다. 경로만 주고 끝내지 않습니다 — 연구자가 파일을 열어야만 판단
근거를 볼 수 있다면 보고가 덜 된 것입니다. 그 단계가 연구자 판단에 쓰일 근거를 만들었다면
그 근거도 본문에 올립니다: 후보 비교표(Step 6), 검색식과 회수 한계(Step 2), 변수 정의
정합표(Step 4), 게이트 판단 근거(Step 9). 길면 핵심 행만 올리고 나머지는 경로로 둡니다. 단계 완료 시 첫 무브의 요약은 해당 단계
폴더의 `SUMMARY.md`에도 한국어 산문으로 전체 재작성해 저장하며, 이전 요약을 덮어씁니다.
단, rehearsal 활동은 real 단계 폴더에 어떤 파일도 쓰지 않고 요약을 `rehearsal/` 아래에만
저장하거나 생략합니다. `imported` 상태로 반입된 단계는 완료 무브가 없으므로 `SUMMARY.md`를 만들지 않습니다.

P7 차단설명은 다음 네 요소를 같은 순서로 포함합니다.

1. 무엇이 막혔는지
2. 왜 막혔는지 — 시스템 용어 대신 연구 언어로 설명
3. 무엇이 갖춰지면 풀리는지
4. 그동안 지금 할 수 있는 일

예: "QC 확인이 아직 없어 실분석을 진행할 수 없습니다. QC 없이 수치를 쓰면
리뷰어가 결과를 신뢰하기 어렵습니다. QC 보고서가 확인되면 풀립니다. 그동안
프로토콜과 분석 계획은 계속 다듬을 수 있습니다."

## Collection loop

P1의 수집 루프 실행 규칙은 `references/material-intake.md`의 **Receipt mode**를
따릅니다. 이 문서는 수집 절차를 중복 정의하지 않습니다.
