# Codex 설치와 대화형 테스트

ResearchFellow는 Claude Code 플러그인과 Codex 스킬을 함께 제공한다.
두 호스트는 같은 연구 지침·Python/R 실행 코드를 사용한다. Codex용 복사본은
`scripts/build_codex_skill.py`로 생성하며 직접 수정하지 않는다.

## 설치

Codex CLI를 설치하고 로그인한 환경에서 이 저장소를 내려받는다.
아래는 새 설치용 명령이다. 기존 대상이 있으면 중단하므로 먼저 이전 스킬을
별도 경로에 보관하고, 사용 환경의 스킬 설치 기록 절차에 따라 갱신한다.
`CODEX_HOME`을 별도로 사용하는 경우 그 아래 `skills`를 대상으로 지정한다.

```sh
git clone https://github.com/emergency-lee/researchfellow-plugin.git
cd researchfellow-plugin
python3 scripts/build_codex_skill.py --check
```

저장소 루트에서 실행한다:

```sh
set -e
rf_skill_dir="${CODEX_HOME:-$HOME/.codex}/skills"
test ! -e "$rf_skill_dir/researchfellow"
test ! -L "$rf_skill_dir/researchfellow"
test ! -e "$rf_skill_dir/skill-dialogue-test"
test ! -L "$rf_skill_dir/skill-dialogue-test"
mkdir -p "$rf_skill_dir"
cp -R codex/researchfellow "$rf_skill_dir/researchfellow"
cp -R codex/skill-dialogue-test "$rf_skill_dir/skill-dialogue-test"
```

새 Codex 대화에서 `$researchfellow`로 시작한다. 테스트 스킬은 연구 진행에 필수가
아니며, 대화형 검증을 할 때만 `$skill-dialogue-test`로 사용한다.
설치는 모델·로그인·Python/R 의존성·자동 스킬 발견까지 검증하지 않는다.

기존 분석 환경을 먼저 확인하고, 필요한 경우에만 설치된 연구 스킬의
`scripts/setup_runtime.py` 안내를 따른다. Python3.10-3.13을 지원하며, R 분석은
해당 환경의 `R_LIBS_USER`를 명시한다. 설치나 환경 점검은 동의·연구 승인 관문을
대신 통과시키지 않는다. 원격 MCP와 Desk 브라우저 UI는 필수 조건이 아니다.

## 원본 수정과 빌드

- 연구 규칙과 실행 도구: `skills/researchfellow/`
- Codex 호스트 연결 지침: `adapters/codex/SKILL.md`
- 독립 테스트 스킬: `codex/skill-dialogue-test/`

```sh
python3 scripts/build_codex_skill.py
python3 scripts/build_codex_skill.py --check
python3 -m pytest tests/test_codex_adapter.py tests/test_dialogue_runner.py -q
```

`BUILD-PROVENANCE.json`의 schema2는 원본 파일별 해시와 내용 기반 digest를 기록한다.
생성기를 포함한 입력 내용이 같으면 별도 Git 커밋이나 소스 ZIP에서도 같은 결과가
나온다. 이 digest가 특정 커밋에 반영됐음을 뜻하지는 않는다. Git 배포 커밋은 별도로
확인한다. 예전 schema1의 `canonical_git_head`는 빌드 당시 HEAD였고, 미커밋 변경까지
그 커밋에 포함됐다는 보증이 아니었다.

## 실제 CLI 대화 시험

빈 연습 작업 폴더와 그 밖의 실행 기록 폴더를 쓴다. 시나리오와 합격 기준을 먼저
정하되, 정답·독립 계산값을 대상 모델의 프롬프트에 넣지 않는다. 다음은 예시이며
모델 사용 권한과 현재 호스트의 라우팅 정책을 확인한 뒤 실행한다.

```sh
python3 codex/skill-dialogue-test/scripts/dialogue.py init \
  --run-dir /absolute/test/run \
  --workspace /absolute/test/workspace \
  --skill /absolute/installed/researchfellow/SKILL.md \
  --model gpt-5.6-luna --effort medium \
  --max-turns 3 --timeout 600 --max-seconds 1800 --max-total-tokens 1000000

python3 codex/skill-dialogue-test/scripts/dialogue.py turn \
  --run-dir /absolute/test/run --prompt-file /absolute/prompts/first.md

python3 codex/skill-dialogue-test/scripts/dialogue.py inspect \
  --run-dir /absolute/test/run
```

응답을 읽고 실제 질문에 짧게 답하는 새 프롬프트 파일을 준다. 같은 run-dir의
다음 `turn`은 저장된 UUID를 resume한다. `--last`, 묵시적 모델 교체, 자동 동의,
실패를 숨기는 세션 교체는 사용하지 않는다. 파일만으로 복원하는 시험은 별도
fresh-context 사례로 명시한다.

각 실행은 테스트용 텔레메트리 비활성화와 작업 폴더 내부 TMPDIR를 사용한다.
HOME/CODEX_HOME과 Codex 인증 저장소를 격리한 별도 OS 계정은 아니다.
run.json의 실제 route·완료 상태·usage를 확인한다. 토큰·시간 한도는 다음 호출의
진입 한도이며 진행 중 호출을 정확히 제한하는 하드캡이 아니다. 일부/타임아웃
출력은 성공으로 표시하지 않으며, 사용량을 확인한 후 추가 호출 여부를 결정한다.

판정은 수치·원고·표·실제 렌더링·상태·diff로 한다. 합성자료 연구의 완주가 실제
환자 연구나 투고 준비 완료를 의미하지 않는다. 이번 사례는
[검증 기록](acceptance-0.6.0.md)에 정리했다.
