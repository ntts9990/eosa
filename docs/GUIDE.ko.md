# eosa 사용 안내서

[English](GUIDE.md) · **한국어**

이 안내서는 [README](../README.ko.md)의 세부 내용을 담습니다. 설치 방법, 빠른 시작
결과 전체, 지원 프로필, 로컬 기록, 결과가 의미하는 것을 다룹니다. 대상은
`eosa==0.0.7`입니다. 사용하는 실행 파일의 `eosa capabilities --json`으로 경로를
확인하세요. 패키지 버전만으로는 지원 경로를 판단할 수 없습니다. 도움말에
`--schema-version`이 있으면 `eosa capabilities --schema-version v2 --json`으로 설치된 명령
전체를 확인하세요. 기본값과 `v1`은 호환용 목록을 반환합니다.

## 설치

eosa에는 **Python 3.12 이상**이 필요합니다. 파일 기반 CLI 작업은 Linux와 macOS의
CPython 3.12에서 테스트합니다. CI는 모든 PR과 `main` push마다 Ubuntu 26.04(x64)와
macOS 26(arm64)에서 전체 검사를 돌립니다. 일반 아티팩트 읽기를 포함해 Unix/POSIX
파일 API가 필요합니다.

### CLI

```sh
uv tool install 'eosa==0.0.7'
eosa --help
eosa capabilities --json
```

앱만 설치해도 호환되는 `eosa-core`가 함께 설치됩니다. 같은 `uv tool install` 명령으로
uv가 설치한 이전 `eosa` 도구도 `--force` 없이 갱신됩니다. 셸에서 `eosa`를 찾지 못하면
`uv tool update-shell`을 실행하고 새 셸을 여세요. 설치 없이 명령 하나만 실행하려면
`uvx eosa@0.0.7 <command>`를 사용하세요.

### Python API

같은 앱 버전을 Python 3.12 환경에 설치합니다.

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python 'eosa==0.0.7'
.venv/bin/python - <<'PY'
from pathlib import Path
from eosa.instrument.ingest.deepeval_accounting import audit_deepeval_file

result = audit_deepeval_file(Path("/path/to/test_run.json"))
print(result["next_actions"])
PY
```

자동 입력은 입력 구조에서 지원되는 reader를 고르므로 생성 도구 버전을 추측하지 않고,
현재 결과 계약을 반환합니다.

설치된 배포물에는 실행 코드, JSON 스키마, 그리고 패키지된 `eosa-review` 에이전트
스킬(`eosa skill install`로 배치)이 들어 있습니다. 이 안내서, 합성 fixture, 기여
도구는 GitHub 저장소에 있으며 실행하려면 체크아웃이 필요합니다.

### 개발 체크아웃

소스를 개발하거나 저장소 예제를 실행할 때 체크아웃을 사용하세요. 설치한 도구와
구분되도록 해당 디렉터리 안에서 `uv run`으로 실행합니다.

```sh
git clone https://github.com/ntts9990/eosa.git
cd eosa
uv sync --frozen --all-groups
uv run --frozen --no-sync eosa capabilities --json
uv run --frozen --no-sync eosa audit-deepeval \
  fixtures/examples/deepeval-auto-4.3.1/ordinary.json --json
```

README 빠른 시작과 같은 DeepEval 파일을 읽습니다. 자동 reader는
`deepeval_accounting.v3`를 만들고, 파일에 DeepEval 버전 선언이 없으므로 생성 도구
버전을 추측하지 않고 알 수 없는 상태로 둡니다. 버전 옵션, 생성 도구 설치, Goppi,
제공자 호출은 필요하지 않습니다. 체크아웃 명령에는 항상
`uv run --frozen --no-sync eosa` 접두사를 사용하세요.

## 빠른 시작 결과 읽기

README 빠른 시작은 합성 DeepEval TestRun을 검사합니다. 이 파일은 고정 지표로 DeepEval을
실행해 나온 출력을 그대로 둔 것이며 모델은 호출하지 않았습니다. README에 보인 필드 외에도
결과에는 해석 한계가 나열됩니다.

```json
{
  "limitations": [
    "SOURCE_CLAIMS_UNVERIFIED",
    "PLANNED_INVENTORY_UNKNOWN",
    "METRIC_AGGREGATES_NOT_CHECKED",
    "NO_CAUSAL_FAILURE_ATTRIBUTION",
    "NO_STATISTICAL_OR_APPROVAL_AUTHORITY",
    "FLAKY_DECLARATIONS_NOT_CI_OUTCOMES",
    "SOURCE_VERSION_UNKNOWN",
    "SERIALIZED_METRICS_ONLY",
    "EXPECTATION_POPULATION_UNKNOWN",
    "READER_PROFILE_NOT_PRODUCER_VERSION",
    "DATASET_VERSION_NOT_ANALYZED"
  ]
}
```

`0`점을 곧바로 작업 실패로 읽지 않습니다. 그 지표로 결론을 내리기 전에 평가기 오류를
살피고, 빠진 사례가 없다고 말하기 전에 계획된 사례 목록과 파일을 대조하세요.
`INSPECT_EVALUATOR_ERRORS`, `PLANNED_INVENTORY_UNKNOWN`,
`NO_CAUSAL_FAILURE_ATTRIBUTION`이 이 한계를 드러냅니다. 종료 코드 `0`은 보고서가
생성됐다는 뜻이지 실행이 통과했거나 원천 판정이 검증됐다는 뜻이 아닙니다.

직접 만든 완료된 DeepEval TestRun 파일에는 경로를 바꾸고
[지원되는 입력 형식](#지원-프로필)을 사용하세요. 입력과 분석을 함께 보관하려면
[로컬 기록으로 저장하세요](#다시-찾아볼-수-있는-결과-보관).

## 지원 프로필

지원 범위는 선택된 로컬 페이로드이며, 각 도구의 모든 API·내보내기·버전을 뜻하지
않습니다.

| 입력 | 지원 프로필 | 시작 경로 |
| --- | --- | --- |
| **Goppi** | paired 결과 exchange v4; 완료된 baseline exchange manifest v2; 채택된 paired trajectory(v1 또는 v2 형식) | [`check-result`](../AGENT_USAGE.md#check-the-recorded-result-of-a-goppi-test) · [`audit-baseline`](../AGENT_USAGE.md#audit-a-completed-goppi-baseline-as-common-evidence) · [`project-baseline`](../AGENT_USAGE.md#project-a-completed-goppi-baseline-into-event-observations) · [`audit-trajectory`](../AGENT_USAGE.md#compare-a-goppi-paired-trajectory) |
| **Langfuse** | 호환 blob 배열 또는 공식 CLI 목록 캡처; 파일 쌍 자동 선택 | [`audit-langfuse`](../AGENT_USAGE.md#account-for-langfuse-score-kinds-and-associations) |
| **DeepEval** | 호환 TestRun 자동 집계; 선택형 trace 보기와 의미 바인딩 | [`audit-deepeval`](../AGENT_USAGE.md#account-for-deepeval-scores-and-evaluator-errors) |
| **외부 공통 결과** | `evidence_result.v1` 또는 `evidence_result.v2` | [`inspect-result`](../AGENT_USAGE.md#inspect-an-external-common-result) |
| **네이티브 근거** | `eosa.evidence-bundle` / `v1` (0.0.2는 `underwrite.evidence-bundle` / `v1`) | [`ingest` → `measure` → `accept`](#네이티브-측정-흐름) |
| **Inspect AI** | `inspect.eval-log` / `0.3.263` | `ingest` |
| **OpenInference** | `openinference.traces` / `0.1.38` | `ingest` |
| **OTLP JSON** | `otlp-json.traces` / `0.160.0` | `ingest` |

eosa는 0.0.3부터 페이로드 스키마 `eosa.evidence-bundle.v1`을 요구하며, 0.0.2 네이티브 입력
(`underwrite.evidence-bundle.v1`)을 읽거나 0.0.2 네이티브 수락 봉인을 검증할 수 없습니다.
`eosa.evidence-bundle.v1` 스키마로 네이티브 입력을 내보낸 뒤 관측, 해시, 봉인, 영수증,
사례 ID를 다시 생성하세요.
[계약 마이그레이션](../CONTRACT_MIGRATION.md#003-native-identity-break)을 참고하세요.

### 포함된 작업 흐름

- **자동 입력:** 호환되는 DeepEval TestRun과 Langfuse blob 배열 또는
  [공식 CLI 목록 캡처](../AGENT_USAGE.md#read-official-langfuse-cli-captures-offline)를
  생성 도구 버전·프로필 선택 없이 읽습니다. 페이로드에서 실제 배포 버전을 확인할 수
  없으면 알 수 없는 상태로 두며, 이전 계약 재현용 선택자는 유지합니다.
- **목적별 보기와 저장:** 선택된 DeepEval trace 구조, 생성 도구 버전에 독립적인
  `deepeval_metric_bindings.v2` 팩, Langfuse 행 인덱스 저장을 제공합니다. 각 계약과
  한계는 위 생성 도구별 안내를 따르세요.
- **공통 결과:** `inspect-result`가 `evidence_result.v2`도 받습니다.
- **Goppi 단계:** [`audit-trajectory`](../AGENT_USAGE.md#compare-a-goppi-paired-trajectory)는
  조기 중단된 실행을 포함해 paired+trajectory 내보내기의 도구 상태와 평가 결과를
  비교합니다. 평가 실행과 외부 패치의 로컬 수용은 Goppi 소유이며, 이 선택형 경로는
  `run verify-paired`를 지원하는 Goppi 설치본의 오프라인 검증 보고를 읽을 뿐
  설정된 실행 파일의 신원, 실제 결속 검사, 선언된 모델·공급자 출처를 독립적으로
  인증하지 않습니다. npm의 Goppi 0.0.7에 이 명령이 들어 있습니다:
  `npm install -g @ntts9990/goppi@0.0.7` (Node.js 24.x 또는 26.15.1 이상의
  26.x). Goppi 0.0.7은 스스로 고치는 에이전트의 관문 실행만 이 형식으로 내보냅니다. 다른 실행은
  [goppi가 기록한 결과 확인하기](#goppi가-기록한-결과-확인하기)를 참고하세요.
  eosa는 자체 작업이나 제공자를 실행하지 않고, 인과관계를 확립하거나 재시도 효과를 측정하지 않습니다.
  [`records audit-trajectory`](../STORAGE.md#retain-a-goppi-paired-trajectory)로 같은
  입력과 결과를 보관하고, `records read-trajectory`로 원본 내보내기와 Goppi 없이 다시
  확인할 수 있습니다.

eosa 0.0.7은 v1 내보내기에는 `goppi_trajectory_review.v3`을, `execution.v2`
내보내기에는 `goppi_trajectory_review.v4`를 반환하며, 내보내기의 cycle 상태, 단계
판정 상태, 선언된 실행기·공급자·모델 필드를 고정 공급자·모델 요구 없이 미검증 생산자
주장으로 드러내고 `--view outcome-actions`도 제공합니다. 보기 선택과 검증기 상태 해석
전에는 사용 중인 실행 파일의 `capabilities --json`을 확인하세요.

`0.0.x` 버전은 과거 버전과의 호환성을 유지하지 않습니다. 표에는 각 Goppi와
함께 나온 eosa가 있습니다. 앞 두 자리가 같으면 다른 짝도 될 수 있습니다.
[버전과 호환성](../README.ko.md#버전과-호환성)을 참고하세요.

| Goppi | eosa | 참고 |
| --- | --- | --- |
| 0.0.7 | 0.0.7 | 2027-01-02 배포. goppi 비교에 기록된 결과를 다시 계산하는 `check-result`와, 두 에이전트 설정을 비교한 주장의 약한 곳을 표시하는 `review-claim`을 추가합니다. `statistics-ledger`는 이제 빠진 결과가 있어도 새 버전이 허용할 손실보다 더 나빠졌는지 답합니다. 0.0.6의 일부 형식은 더 이상 읽지 않습니다. [변경 기록](../CHANGELOG.md#007)을 참고하세요. |
| 0.0.6 | 0.0.6 | 2026-12-24 배포. 결과가 나오기 전에 통계 방법을 고르는 `statistics-select`와, 결과를 기록하고 전체 결론 하나를 내는 `statistics-ledger`를 추가합니다. 결론은 `reject` 또는 `needs_human_review`이며 승인은 없습니다. [변경 기록](../CHANGELOG.md#006)을 참고하세요. |
| 0.0.5 | 0.0.5 | 2026-12-18 배포. Goppi, `eosa`, `eosa-core`는 같은 버전을 씁니다. `statistics-paired`, `statistics-bounds`, `statistics-rare`를 추가합니다. `eosa`는 이제 `scipy==1.18.1`이 필요합니다. `claude_code_2_1_341_native` 실행 프로필을 받습니다. stderr 오류 출력은 `evidence_error.v2`를 씁니다. `ingest`와 `project` 오류는 `instrument_error.v2`를 씁니다. [변경 기록](../CHANGELOG.md#005)을 참고하세요. |
| 0.0.4 | 0.0.4 | Goppi 공개 evalset authoring 교환을 검사하는 `audit-authoring`을 추가합니다. `eosa-core` 0.0.4가 `eosa` 0.0.4와 함께 배포됩니다. |
| 0.0.3 | 0.0.3 | `pi_1_8_0` / `native_pi_1_8_lifecycle.v1` trajectory 검토·기록 검증을 추가하며 `eosa-core` 0.0.3이 함께 배포됩니다. |
| 0.0.2 | 0.0.2 | 이전 짝 배포본입니다. 이후 버전은 이 버전의 네이티브 입력을 거부합니다. |

범용 `ingest` / `project`는 지원되는 내보내기를 정규화하며, 외부 관측은 현재 `measure`
경로로 이어지지 않습니다. Goppi `audit-baseline`은 설명용 공통 근거를,
`project-baseline`은 네이티브 사건 관측을 만들 수 있습니다. `inspect-result`는 설치된
공통 결과 계약과 항목 수를 검사할 뿐, 원천의 진위를 검증하거나 측정·수락 경로로 연결하지
않습니다. 조치 보기는 실행된 도구가 아닌 기록된 다음 확인 작업을 셉니다.

fixture 출처와 검사 범위는
[아티팩트 요구사항](../AGENT_USAGE.md#get-the-right-producer-artifact)과
[생성 도구 검증](../EVIDENCE_REVIEW.md)에 있습니다. 통제된 fixture는 실제 서버와의
상호 운용성이나 내보내기 완전성을 증명하지 않습니다.

## 네이티브 측정 흐름

[개발 체크아웃](#개발-체크아웃)의 루트에서 실행하세요. 이 예제는 0.0.3
네이티브 입력 선택자, 정책, fixture를 사용합니다.

```sh
mkdir -p output
uv run --frozen --no-sync eosa ingest \
  --format eosa.evidence-bundle --version v1 \
  --file fixtures/examples/event-measurement/bundle.json --json \
  > output/observation.json

uv run --frozen --no-sync eosa measure \
  --observation output/observation.json \
  --policy fixtures/examples/event-acceptance/policy.json --json \
  > output/read-event.json

uv run --frozen --no-sync eosa accept \
  --candidate fixtures/examples/event-acceptance/candidate-single.json \
  --claims fixtures/examples/event-acceptance/claims.json \
  --read output/read-event.json --json
```

이 예제는 합성 이진 사건의 비율을 측정하며, 일반 품질이나 지연 시간을 측정하지 않습니다.
`read.v2`는 명시적인 `measurement_policy.v3`을 사용하고, 보정 진단값은 판정에 투표하지
않습니다. 최종 분류는 `screened`이며, 사람의 검토가 필요하고 `merge_authorized`는 false로
유지됩니다. 필요한 주장마다 `--read`를 반복해 전달하세요.
[측정의 의미](../AGENT_USAGE.md#measurement-meaning-and-migration)를 참고하세요.

## 두 버전을 통계로 비교하기

eosa는 이 질문에 답할 수 있습니다. 후보가 기준보다 허용한 만큼을 넘어 나빠졌나요? 허용할 가장
큰 손실은 사용자가 정합니다. 이 값이 `harm_margin`입니다. 결과를 보기 전에 정하세요.

**`harm_margin`은 결과 값 1이 맞음일 때만 쓰세요.** 입력과 정책은 둘 다 `one_means`에 이 뜻을
적습니다. 값은 `pass`나 `bad_event`입니다. 비밀 유출처럼 1이 나쁜 일이면(`bad_event`) eosa는
`harm_margin`을 거절합니다. 이런 시험에는 `max_violations`를 쓰고, `statistics-rare` 정책에 `"violation_value": 1`을 적으세요. 이
기준이 답하는 물음은 다릅니다. 후보의 나쁜 일 건수가 한도를 넘었는지 봅니다. 후보가 기준보다
나빠졌는지는 판단하지 않습니다.

답에는 판단(finding)과 결론(conclusion)이 있습니다. 이 비교의 판단은 다음과 같습니다.

| 판단 | 뜻 | 결론 |
| --- | --- | --- |
| `harm_established` | 후보가 허용한 값을 넘어 나빠졌다는 근거가 있습니다. | `reject` |
| `harm_with_blanks` | 빠진 결과를 후보에게 불리하게 세면 허용한 값을 넘어 나빠졌습니다. | `reject` |
| `no_harm_found` | 손실이 허용한 값을 넘지 않는다는 근거가 있습니다. 후보가 더 좋다는 뜻은 아닙니다. | `needs_human_review` |
| `undetermined` | 후보가 허용한 값을 넘어 나빠졌는지 이 근거로는 정해지지 않습니다. | `needs_human_review` |

어떤 결론도 변경을 승인하지 않습니다. 결정은 사람이 합니다.

`needs_human_review`가 나오는 까닭은 하나가 아닙니다. `evidence_state` 필드가 그 까닭을 나눕니다.
출력의 첫 줄에 그 문장이 나옵니다.

| `evidence_state` | 첫 줄의 문장 | 뜻 | 결론 |
| --- | --- | --- | --- |
| `criteria_not_met` | At least one registered criterion is not met. | 등록한 기준 중 하나 이상을 지키지 못했습니다. | `reject` |
| `evidence_insufficient` | The evidence does not decide at least one registered criterion. | 등록한 기준 중 하나 이상을 이 근거로는 정할 수 없습니다. | `needs_human_review` |
| `criteria_met` | Every registered criterion is met. A person makes the decision now. | 등록한 기준을 모두 지켰습니다. 이제 사람이 결정합니다. | `needs_human_review` |
| `no_criterion_registered` | No goal has a registered criterion, so eosa makes no finding. | 기준을 등록한 목표가 없어서 eosa는 판단하지 않습니다. | `needs_human_review` |

`criteria_met`은 승인이 아닙니다. 같은 줄에 지킨 목표와 계획 사례 수도 나옵니다. 예를 들면
`Met: violation_rate (not above the limit, 1 planned case).`입니다.
`reject`일 때는 지키지 못한 목표가 나옵니다. 예를 들면
`Failed: violation_rate (above the limit).`입니다.

목표에는 시험 전에 등록하는 한도도 둘 수 있습니다. 허용하는 가장 큰 위반 건수(`max_violations`)가
그 예입니다. 이때 판단은 `limit_exceeded`와 `limit_not_exceeded`입니다. 후보의 위반 건수가 한도보다
많으면 결론은 `reject`입니다. 기준 버전의 건수가 같거나 더 많아도 `reject`입니다. 출력은 두 버전의
건수를 한도 옆에 함께 보여 줍니다. `limit_not_exceeded`는 건수가 한도 안에 있다는 뜻일 뿐입니다.
위반율이 낮다는 뜻이 아닙니다. 한도는 계획 사례 수보다 작게 등록하세요. 한도가 계획 사례 수와
같거나 그보다 크면 어떤 결과도 한도를 넘을 수 없어서, 판단은
`undetermined`이고 까닭은 `LIMIT_CANNOT_BE_EXCEEDED`입니다.

**빈칸을 이 한도에 어떻게 셀지는 직접 고릅니다.** 빈칸은 계획했지만
얻지 못한 결과입니다. 정책 버전 `statistics_synthesis_policy.v4`(eosa 0.0.6
다음 버전)에는 `max_violations` 옆에 `blanks` 필드가 있습니다.

- `count_as_failures`: 관측한 실패와 빈칸을 더한 수가 한도를 넘으면 `reject`입니다.
- `person_decides`: 관측한 실패만으로 한도를 넘을 때만 `reject`입니다. 빈칸까지 세면 한도를 넘는
  경우에는 결론 바로 아래에 그 사실이 나옵니다.

시간 초과가 있었으면 같은 줄에 건수가 나옵니다. 예를 들면 `agent_timeout 3`입니다. 장부에 위반
결과가 없으면 줄이 나오지 않습니다.

이 선택은 한도에만 적용됩니다. 두 버전의 비교에서 빈칸을 어떻게 셀지는 `missing_outcomes`가 정합니다.

기본값은 없습니다. 이 필드가 없으면 eosa는 멈추고 고를 수 있는 두 값을 보여 줍니다. 시험 전에 고르고,
정책 파일의 SHA-256을 따로 적어 두세요. eosa는 정책을 언제 썼는지 확인할 수 없습니다. 짝 입력 버전 2를 쓰면 `statistics-rare`는 실패와 빈칸을 늘 따로 셉니다. 값 1이 맞음이면(`violation_value`가 0) 시간 초과, 비용 초과, 빌드 실패, 받을 수 있는
답이 없는 경우를 빈칸이 아니라 관측한 실패로 셉니다. 값 1이 나쁜 일이면(`violation_value`가 1) 시간 초과, 비용 초과, 빌드 실패, 받을 수 있는 답이 없는 경우를 빈칸으로 셉니다.
[빈칸과 한도](contract/STATISTICS_BLANKS_V1.md)에 자세한 규칙이 있습니다.

### 기록된 결과로 비교하기

새 시험은 모두 이 길을 씁니다. 규칙은
[비교 질문](contract/COMPARISON_QUESTION_V1.md#harm-margin-in-eosa-alone)에 있습니다. 시험을 돌리기
전에 다음 값을 적으세요.

| 적는 곳 | 필드 | 값 |
| --- | --- | --- |
| 짝 입력 버전 2와 정책 버전 4 | `one_means` | `pass`: 기록한 값 1이 맞음입니다. `bad_event`: 1이 나쁜 일입니다. |
| 정책 버전 4 | `harm_margin` | 허용할 손실입니다. `"0"`부터 `"0.2"`까지 글자로 적습니다. `"0.1"`은 10퍼센트포인트입니다. |
| 정책 버전 4 | `missing_outcomes` | `count_against_candidate`: 빠진 결과를 후보에게 불리하게 셉니다. `refuse`: 하나라도 빠지면 `reject`입니다. |

짝 입력에서 시간 초과, 예산 초과, 빌드 실패, 쓸 수 있는 답이 없는 경우는 `endpoint_failure`입니다.
1이 맞음인 이 비교(`one_means`가 `pass`)에서는 빠진 결과가 아니라 그 버전의 실패로 셉니다. 1이 나쁜 일인
위반 건수 집계(`violation_value`가 1)에서는 빈칸으로 셉니다. 다른 까닭은 모두 빠진 결과입니다. 기준 버전이 멈춘
사례 때문에 후보가 더 좋아 보이는 일은 없습니다. `mixed_order_kept`와 각 칸의 `run`은 모르면
`null`로 적으세요.

**서로 독립인 사례가 충분히 필요합니다.** 바뀐 사례가 하나도 없을 때 `no_harm_found`에는 허용값
0.05에서 63개, 0.1에서 31개, 0.2에서 15개의 사례가 필요합니다. 한 사례가 통과에서 실패로 바뀌고
실패에서 통과로 바뀐 사례가 없으면 각각 97개, 47개, 23개가 필요합니다. 사례 30개에 허용값 0.1이면,
나빠진 사례가 8개일 때 `reject`이고 7개일 때는 아닙니다. 한 사례를 여러 번 실행해도 사례 수는 늘지
않습니다. 서로 의존하는 사례 묶음도 판단이 나옵니다. 이때는 묶음끼리 독립이어야 하고, eosa는 사례가
아니라 묶음을 셉니다.

아래 예제는 [개발 체크아웃](#개발-체크아웃)의 루트에서 실행하세요. 그곳에서는 각 `eosa` 명령 앞에
`uv run --frozen --no-sync`를 붙이세요. 예제 파일은 합성 자료입니다. 사례 30개 중 새 버전에 시간 초과가
둘, 빠진 결과가 하나 있습니다.

```sh
work=$(mktemp -d)
examples=fixtures/examples/statistics
cat > "$work/plan.json" <<'JSON'
{"schema": "statistics_selection_input.v1", "goals": ["compare_versions"],
 "measurement": {"kind": "binary", "levels": null},
 "structure": {"arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
  "independent_units": true, "planned_inventory": true},
 "counts": {"planned_cases": 30, "complete_cases": 30, "unavailable_slots": 0,
  "runs": 1, "judges": 1, "dimensions": 1, "agent_configs": 2}}
JSON
cat > "$work/criteria.json" <<'JSON'
{"schema": "statistics_synthesis_policy.v4", "one_means": "pass",
 "compare_versions": {"harm_margin": "0.1", "missing_outcomes": "count_against_candidate"},
 "violation_rate": null}
JSON
eosa statistics-paired --make-policy --input "$examples/comparison-input.json" \
  --seed-from-declaration "$work/plan.json" --independent-units \
  --sign-flip-invariance --pre-outcome-uniform-sampling \
  --json > "$work/new-paired-policy.json"
eosa statistics-paired --input "$examples/comparison-input.json" \
  --policy "$work/new-paired-policy.json" --json > "$work/new-paired.json"
eosa statistics-bounds --input "$examples/comparison-input.json" \
  --json > "$work/new-bounds.json"
eosa statistics-ledger --declaration "$work/plan.json" \
  --result "$work/new-paired.json" --result "$work/new-bounds.json" \
  --json > "$work/new-ledger.json"
eosa statistics-ledger --ledger "$work/new-ledger.json" \
  --policy "$work/criteria.json" --view summary
```

출력은 두 버전이 멈춘 수와 빠진 결과로 시작합니다. 이 수에 따라 답이 달라질 수 있기 때문입니다.

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  Time limits: new version 2, old version 0. No usable answer: old version 1.
  Missing outcomes: new version 1 (infra).
  Question: is the new version worse by more than the margin? Margin: 10 percentage points. Planned cases: 30. Rule: single cases (30). A missing outcome counts against the new version.
  A failure without a reason can be a time limit. The programs cannot see this.
```

허용값을 넘었다는 근거도, 넘지 않았다는 근거도 모자랍니다. 그래서 판단은 `undetermined`이고 코드는
`MARGIN_NOT_MET`이며, 사람이 결정합니다.

goppi 밖에서 돌린 시험이면 짝 입력에 `"source": "external"`을 적으세요. 계산은 바뀌지 않습니다. 대신
모든 화면에 봉인된 결과가 없는 시험이고 비교의 결과가 아니라는 문장이 나옵니다.

단위가 서로 독립이고 그 수를 미리 정했다면, 두 가지 틀린 판단이 나올 확률은 각각 5% 이하입니다.
`--independent-units`는 근거가 있을 때만 쓰세요. 이 옵션이 없으면 판단은 `undetermined`이고 코드는
`PRECONDITION_FAILED`입니다. 나머지 옵션은 `statistics-paired` 결과에 나오는 구간을 설명할 뿐, 이
판단을 바꾸지 않습니다.

### 옛 규칙: 스스로 고치는 에이전트의 관문에만 씁니다

정책 버전 1은 짝 입력 버전 1만 읽습니다. `--for-self-improvement-gate`를 더해야 eosa가 이 정책으로
계산합니다. 그 말이 사실인지는 eosa가 볼 수 없습니다. 이 옵션이 없으면 정책을 거절하고 무엇을 적어야
하는지 알려 줍니다. 이 절의 나머지는 이 규칙과, 두 규칙이 함께 쓰는 명령을 설명합니다.

**서로 독립인 사례가 충분히 필요합니다.** 한 사례를 여러 번 실행해도 사례 수는 늘지 않습니다. 두
버전에서 결과가 바뀐 사례가 하나도 없을 때, `no_harm_found`에는 허용값 0.05에서 86개, 0.1에서
42개, 0.2에서 20개의 사례가 필요합니다. 바뀐 사례가 하나도 없을 때 사례가 이보다 적으면 판단은
`undetermined`입니다. 나빠진 사례가 하나라도 있으면 더 많이 필요합니다. 한 사례가 통과에서
실패로 바뀌고 실패에서 통과로 바뀐 사례가 없으면, `no_harm_found`에는 허용값 0.05에서 126개, 0.1에서
62개의 사례가 필요합니다. 허용값이 0이면, 바뀐 사례가 없을 때는 사례가 아무리 많아도
`no_harm_found`가 나오지 않습니다.

**결과가 하나만 빠져도 판단이 나오지 않습니다.** 다른 사례가 나빠졌더라도 `undetermined`입니다.
묶음이 있는 짝 입력 버전 1은 더 이상 읽지 않습니다(`VERSION_NOT_READ`). 묶음 비교에는 짝 입력 버전 2와
`statistics_synthesis_policy.v4`를 쓰세요.

`statistics-select`로 시작하세요. 이 명령은 데이터의 모양을 읽고 실행할 명령을 알려 줍니다. 결과는
읽지 않습니다. 아래 예제는 [개발 체크아웃](#개발-체크아웃)의 루트에서 실행하세요. 그곳에서는 각 `eosa`
명령 앞에 `uv run --frozen --no-sync`를 붙이세요. `statistics-select`와 `statistics-ledger`
명령, `--make-policy` 옵션은 eosa 0.0.6에서 새로 생겼습니다. 예제 파일은 합성 자료입니다.

```sh
work=$(mktemp -d)
examples=fixtures/examples/statistics
cat > "$work/declaration.json" <<'JSON'
{"schema": "statistics_selection_input.v1", "goals": ["compare_versions"],
 "measurement": {"kind": "binary", "levels": null},
 "structure": {"arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
  "independent_units": true, "planned_inventory": true},
 "counts": {"planned_cases": 6, "complete_cases": 6, "unavailable_slots": 0,
  "runs": 1, "judges": 1, "dimensions": 1, "agent_configs": 2}}
JSON
cat > "$work/harm-policy.json" <<'JSON'
{"schema": "statistics_synthesis_policy.v1",
 "compare_versions": {"harm_margin": 0.1}, "violation_rate": null}
JSON
eosa statistics-select --input "$work/declaration.json" --human
eosa statistics-paired --make-policy --input "$examples/report-paired-input.json" \
  --seed-from-declaration "$work/declaration.json" --independent-units \
  --sign-flip-invariance --fixed-sample --pre-outcome-uniform-sampling \
  --json > "$work/paired-policy.json"
eosa statistics-paired --input "$examples/report-paired-input.json" \
  --policy "$work/paired-policy.json" --json > "$work/paired.json"
eosa statistics-bounds --input "$examples/report-paired-input.json" \
  --json > "$work/bounds.json"
eosa statistics-ledger --declaration "$work/declaration.json" \
  --result "$work/paired.json" --result "$work/bounds.json" \
  --json > "$work/ledger.json"
eosa statistics-ledger --ledger "$work/ledger.json" \
  --for-self-improvement-gate --policy "$work/harm-policy.json" --view summary
```

`statistics-select`는 이 사례 수로 어디까지 말할 수 있는지도 시험을 돌리기 전에 알려 줍니다. 출력의
마지막 부분은 이렇습니다.

```text
Before the run, compare_versions (information only):
  Declared independent pairs: 6.
  If no pair changes and no outcome is missing, eosa can say at most: not worse by more than 52 percentage points.
  This limit is rounded up. Each pair that changes from pass to fail makes it larger.
  Smallest number of pairs that the rule of eosa needs for a margin in percentage points, if no pair changes: 86 for 5, 42 for 10, 20 for 20, 13 for 30.
  For a margin of 0, no number of unchanged pairs is enough.
  If pairs change from pass to fail, you need more pairs, for example 126 for 5 with one such pair.
  The margin is the loss that you accept. Do not take it from this limit. Register it before the run as compare_versions.harm_margin in the policy for statistics-ledger. Use harm_margin only if outcome value 1 means correct (one_means "pass"); if 1 means a bad event (one_means "bad_event"), use violation_rate.max_violations instead.
```

바뀐 짝도 없고 빠진 결과도 없으면, 짝 여섯 개로는 "52퍼센트포인트 넘게 나빠지지는 않았다"까지만
말할 수 있다는 뜻입니다. 이때 허용값 0.05(5퍼센트포인트)에는 짝 86개가 필요하고, 허용값 0에는 짝이
몇 개여도 모자랍니다. 통과에서 실패로 바뀐 짝이 있으면 더 많이 필요합니다. 그런 짝이 하나면 허용값
0.05에 126개가 필요합니다.

허용값은 받아들일 수 있는 가장 큰 손실입니다. 이 숫자를 보고 정하지 마세요. 이 숫자는 틀린 판단의
확률을 각각 2.5%로 두는 옛 규칙에서 나옵니다. 정책 버전 4에서는 위에 적은 더 적은 수로 충분합니다. Goppi는 자기 규칙을 쓰므로 필요한 짝의 수가 다릅니다.
이 명령은 알려 주기만 하고, 짝이 적다고 막지 않습니다. JSON 출력에서는 `no_change_preview`에 같은
숫자가 있습니다.

이 예제에서는 여섯 사례 중 둘이 실패에서 통과로 바뀌고 넷은 그대로입니다. 이 결과로는 허용한 값을
넘어 나빠졌는지 정해지지 않습니다. 그래서 판단은 `undetermined`이고 코드는
`INSUFFICIENT_INDEPENDENT_UNITS`입니다. 마지막 명령의 출력은 이렇게 시작합니다.

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  This is the old rule of the self-improvement gate. For another test, use statistics_synthesis_policy.v4.
compare_versions: evidence leaves the finding undetermined (harm_margin)
  Registered margin: 10 percentage points. A loss up to this margin is not called harm.
```

계획을 지켰는지, 바뀐 코드가 몇 번 실행됐는지는 eosa가 볼 수 없습니다. 두 가지를 파일에 적어 원장을
만드는 명령에 `--run-statement "$examples/run-statement.json"`으로 더할 수 있습니다. 그러면 종합의
첫 줄 다음에 적은 내용이 나옵니다.

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  This is the old rule of the self-improvement gate. For another test, use statistics_synthesis_policy.v4.
Stated by the operator. eosa did not check it.
  Changed code executions: 0 of 6. The changed code did not run. These results say nothing about the effect of the change.
  Plan followed: no. If the deviation changed which cases ran or when the run stopped, the stated coverage and error limits may not apply. Plan deviations: 1.
  Plan deviation 1: The run did not stop after the third failure, as the plan said.
  The statement does not name the declaration of this run.
```

적은 내용은 판단, 결론, 이유, 종료 코드를 바꾸지 않습니다. 모르는 값은 `null`로 쓰세요. 0은 바뀐 코드가
실행되지 않았다는 것을 알 때만 쓰세요. eosa가 말하는 틀릴 확률의 한도는 사례 수를 미리 정했을 때만
맞습니다. 결과를 보고 실행을 멈췄다면 이 한도는 적용되지 않습니다.
[실행 진술](contract/STATISTICS_RUN_STATEMENT_V1.md)을 참고하세요.

선언은 시험을 돌리기 전에 잠그세요. 계획한 사례가 모두 온전하고 `unavailable_slots`가 0이라고 적은 뒤
그 파일을 보관하세요. 시험을 돌린 뒤에는 고치지 마세요. 시간이 다 되는 것처럼 어떤 결과는 빈칸으로 남을
수 있습니다. 그래도 eosa는 원장을 만들고, 선언한 수와 실제로 센 수를 나란히 보여 줍니다. eosa 0.0.6은 이런
결과를 `DECLARATION_COUNTS_MISMATCH`로 거절했고, 그다음 버전부터 받습니다. 이 예제에서는 열두 사례 중
하나의 두 결과가 모두 빠졌습니다. 사례 수를 미리 정했다고 아무도 말하지 않았으므로 첫 명령에
`--fixed-sample`이 없습니다.

```sh
missing="$examples/common-missing-input.json"
sed 's/"planned_cases": 6, "complete_cases": 6/"planned_cases": 12, "complete_cases": 12/' \
  "$work/declaration.json" > "$work/locked-declaration.json"
eosa statistics-paired --make-policy --input "$missing" \
  --seed-from-declaration "$work/locked-declaration.json" --independent-units \
  --sign-flip-invariance --pre-outcome-uniform-sampling \
  --json > "$work/blank-policy.json"
eosa statistics-paired --input "$missing" --policy "$work/blank-policy.json" \
  --json > "$work/blank-paired.json"
eosa statistics-bounds --input "$missing" --json > "$work/blank-bounds.json"
eosa statistics-ledger --declaration "$work/locked-declaration.json" \
  --result "$work/blank-paired.json" --result "$work/blank-bounds.json" \
  --json > "$work/blank-ledger.json"
eosa statistics-ledger --ledger "$work/blank-ledger.json" \
  --for-self-improvement-gate --policy "$work/harm-policy.json" --view summary
```

출력은 이렇게 시작합니다.

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  This is the old rule of the self-improvement gate. For another test, use statistics_synthesis_policy.v4.
  Complete cases: 12 declared, 11 counted. Unavailable outcomes: 0 declared, 2 counted. All findings use the counted numbers.
```

모든 답은 실제로 센 수를 씁니다. 실제로 센 수가 같으면, 잠근 선언의 답이 그 수를 적은 선언의 답보다
좋아지는 일은 없습니다. 빈칸 때문에 한도나 여유 폭을 지킨 것처럼 보이는 일도 없습니다. 빈칸이 하나라도 있으면
`compare_versions`에는 판단이 나오지 않습니다. 다만 실패가 나올 자리가 빈칸이면 `reject`가
`needs_human_review`로 바뀔 수 있습니다. 계획한 사례 수처럼 미리 정한 다른 수는 그대로 맞아야
합니다. 계획한 모든 사례의 양쪽 결과를 센 파일이 없으면, 센 수를 알 수 없다고 나옵니다.
`statistics-paired` 줄에는 결과를 막은 이유가 모두 나옵니다. 그래서 빈칸이 있어도 말하지 않은 조건이
가려지지 않습니다.

```text
statistics-paired: not_measured (primary_unavailable, fixed_sample_unasserted)
```

기본 옵션을 쓰면 `--make-policy`는 사례가 100개를 넘을 때 `COMPUTATION_LIMIT_EXCEEDED`로 멈춥니다.
사례가 더 많으면 그 명령에 `--replicates 200 --sign-iterations 200`처럼 더 작은 값을 주세요. 이 두 옵션은
판단을 바꾸지 않습니다.

`--independent-units`, `--sign-flip-invariance`, `--fixed-sample`,
`--pre-outcome-uniform-sampling` 옵션은 데이터에 대한 사용자의 선언입니다. eosa는 이 선언을 확인할
수 없습니다. 근거가 있는 옵션만 쓰세요. 판단이 나오려면 네 옵션이 모두 필요합니다. 하나라도 빠지면
판단은 `undetermined`이고 코드는 `PRECONDITION_FAILED`입니다. 사례가 서로 독립이고 사례 수를 미리 정했다면, 두 가지 틀린
판단이 나올 확률은 각각 2.5% 이하입니다.

전체 규칙은 [통계 원장](contract/STATISTICS_LEDGER_V1.md)과
[방법 선택](contract/STATISTICS_SELECTION_V1.md)에 있습니다. 모든 옵션과 다른 예제는
[에이전트 사용 안내](../AGENT_USAGE.md#optional-common-paired-statistics)를 참고하세요.

## goppi가 기록한 결과 확인하기

goppi가 끝난 비교를 결과와 함께 내보냈다면, `check-result`는 기록된 성공·실패로 결과를
다시 계산해 기록된 결과와 비교합니다. goppi는 필요하지 않습니다.

```sh
eosa check-result --exchange DIR --expected-manifest-sha256 SHA256
```

첫 줄이 결론입니다. 거부이거나, 사람이 변경을 검토해야 한다는 뜻입니다. 이 확인은 실행이
실제로 있었음을 보여 주지 않으며 어떤 변경도 승인하지 않습니다. goppi 0.0.6과
그 이전 버전은 이 형식을 내보내지 않습니다.
[자세한 설명](../AGENT_USAGE.md#check-the-recorded-result-of-a-goppi-test)을 참고하세요.

## 다시 찾아볼 수 있는 결과 보관

분석과 선택한 원본 바이트를 함께 보관하려면 `records`를 사용하세요. 설치한 CLI와
완료된 로컬 DeepEval TestRun 파일로 저장하는 예제입니다.

```sh
eosa records audit-deepeval /path/to/test_run.json \
  --root ./review-store --id review-001 --json

eosa records read-json \
  --root ./review-store --id review-001 \
  --name analysis/accounting.json --json
```

자동 입력에는 생성 도구 버전 옵션이 필요하지 않습니다. 체크아웃에서는 두 명령 앞에
`uv run --frozen --no-sync`를 붙이세요. 캡처할 때마다 새 ID를 사용하며 기존 기록은
덮어쓰지 않습니다. `records verify`는 저장된 데이터의 무결성을 검사합니다.
`records measure`는 네이티브 측정을 캡처하고, `records replay-measure`는 검증된 저장
입력을 현재 엔진으로 다시 계산합니다. 원래 생성 도구를 실행하지 않습니다. `match`는
두 e값과 Brier 점수가 상대 차이 1e-9 이내로 일치하고, 나머지는 모두 같다는 뜻입니다. 완료된 Goppi
baseline v2 디렉터리는 `records audit-baseline`으로 다섯 파일과 설명용 결과를 함께
보관할 수 있습니다. [Goppi 기록 안내](../STORAGE.md#retain-a-completed-goppi-baseline)를
참고하세요.

기록에는 비공개 내용이 담길 수 있는 원본 입력이 보관됩니다. 비공개 로컬 POSIX
파일시스템과 백업 전략을 선택하세요. `./review-store`는 시연용 위치이며 백업이
아닙니다. [저장 계약과 복구](../STORAGE.md)를 참고하세요.

## 결과가 의미하는 것

eosa는 서로 다른 종류의 근거를 구분합니다.

| 결과 | 확인할 수 있는 것 |
| --- | --- |
| 원천 집계 검사 | 제공된 행, 점수, 선언 요약 사이의 관계 |
| 바이트 해시와 기록 검증 | 선택한 바이트의 동일성과 무결성. 독립적인 출처 증명은 아님 |
| 네이티브 측정 | 제공된 사건 정의, 모집단, 통계 가정 아래의 결과 |
| 수락 분류 | 선언된 주장과 read에 따른 정책 결과. 병합이나 배포 권한은 없음 |

`not_measured`, `indeterminate`, `abstained`는 서로 다른 상태로 유지됩니다. 빠진 정보는
명시적으로 드러납니다. 원천 점수가 자동으로 보정된 확률이 되는 것은 아니며, 명령 실행에
성공했다고 배포가 승인되는 것도 아닙니다.

## 에이전트와 MCP

코딩 에이전트에 완료된 로컬 내보내기 파일과 선택한 사용 경로를 알려주세요. 배포판은
`eosa`, 체크아웃은 해당 디렉터리의 `uv run --frozen --no-sync eosa`로
`capabilities --json`과 명령의 `--help`를 확인하게 하세요.

`eosa-mcp`는 클라이언트가 필요할 때 시작하는 선택형 로컬 stdio MCP 서버입니다. 읽기 전용
도구가 CLI의 JSON 결과를 그대로 돌려줍니다. capabilities, DeepEval·Langfuse 집계, 공통
결과 검사, Goppi baseline 검사, 짝지은 검토, 아티팩트 manifest 검사, 로컬 기록의 제한된
읽기 등을 다룹니다. 검사·저장 기록 요약은 결과를 측정하지 않으며, 어떤 도구도 승인 권한을
주지 않습니다. 패키지는 상주 프로세스나 클라이언트 설정을 설치하지 않습니다. 전체 도구와
각 도구의 한계는 [에이전트 사용 안내](../AGENT_USAGE.md)에 있습니다.

에이전트 사용 안내는 단일 파일 집계 밖의 작업 흐름도 다룹니다. 항목 대응을 주장하지 않고
[두 공통 결과의 주변분포를 비교](../AGENT_USAGE.md#compare-two-common-result-marginals)하는
방법과 [선언·짝지은 근거·생성 도구 인계를 비교](../AGENT_USAGE.md#compare-declarations)하는
방법을 참고하세요.

터미널을 쓸 수 있는 에이전트에게 맡길 수 있는 좀 더 자세한 요청입니다.

> 선택한 eosa 사용 경로로
> `/absolute/path/to/completed-deepeval-test-run.json`을 검토하세요.
> capabilities와 도움말을 확인하고 지원되는 집계 경로를 사용하세요.
> 자동 입력이 지원되면 그 경로를 사용하고, 그렇지 않으면 버전을 추측하지 말고
> 배포판이 지원하는 프로필임을 확인할 근거를 요구하세요.
> 평가기 오류, 점수 없는 지표, 입력 식별 정보, 부족한 근거, 해석 한계와
> 다음 확인 작업을 보고하세요.
> 생성 도구를 다시 실행하거나 종료 코드 `0`을 일치 또는 승인으로 해석하지 마세요.

선택형 [eosa-review 스킬](../skills/eosa-review/SKILL.md)은 PyPI 패키지에 함께
들어 있으므로 저장소를 클론하지 않고도 설치된 CLI로 프로젝트에 배치할 수 있습니다.

```sh
# Codex, Antigravity, OpenCode 공용 (.agents/skills/eosa-review)
eosa skill install --target agents --project /path/to/your-project

# Claude Code (.claude/skills/eosa-review)
eosa skill install --target claude --project /path/to/your-project
```

두 위치 모두에 배치하려면 `--target all`, 기존 지정 폴더에 내보내려면 `--dest DIR`,
파일 해시 확인은 `eosa skill list --json`, 안전한 제거는 `eosa skill remove`를
사용하세요. `eosa skill`은 심볼릭 링크, 경로 탈출, `--force` 없는 기존 파일
덮어쓰기를 차단하며 `AGENTS.md`, `CLAUDE.md`나 MCP 클라이언트 설정을 수정하지
않습니다.

`eosa-mcp` 클라이언트 설정은 Claude Code(`.mcp.json`)와 Antigravity(`mcp_config.json`)에서는
JSON `mcpServers`, Codex(`.codex/config.toml` 또는 `~/.codex/config.toml`)에서는 TOML
`[mcp_servers.eosa]`(`command = "eosa-mcp"`), OpenCode(`opencode.json`)에서는
`"mcp": {"eosa": {"type": "local", "command": ["eosa-mcp"], "enabled": true}}` 형식을
사용합니다. 자세한 내용은 [설정과 사용 안내](../AGENT_USAGE.md#optional-artifact-review-skill)를
참고하세요. 이 저장소의 자동 테스트는 `eosa-mcp` stdio 프로토콜과 `eosa skill` CLI를
로컬에서 검증하며, 각 클라이언트 앱의 실제 자동 로드 동작은 검증 범위에 포함되지 않습니다.

## CLI

각 옵션은 `eosa <command> --help`로, 설치된 버전과 [코드 번호](#설치된-코드-번호)는
`eosa --version`으로 확인하세요.
위 작업 흐름 외에도 `inspect`는 아티팩트 매니페스트를 검사하고, `check`는 릴리스 근거의
연결을, `absence`는 모집단의 존재 여부를, `boundary scan`은 설정된 판정 어휘를 검사합니다.
`drift check` / `pins refresh`는 제공된 핀 등록부를 다룹니다. 각 명령 계열의 결과와 오류는
[JSON 계약](../contracts/)에 정의되어 있습니다. 스캔과 핀의 자원 한도, 파일시스템 선택
주의 사항은 [스캔과 핀 한도](../AGENT_USAGE.md#scan-and-pin-limits)를 참고하세요.

### 설치된 코드 번호

버전이 같아도 코드는 다를 수 있습니다. `eosa --version`은 버전과 설치된 코드의 번호를
출력합니다. 예:

```text
eosa 0.0.7 (code 3f9a1c2b7d04)
eosa 0.0.7 (code unknown)
```

PyPI의 0.0.6과 그 이전 릴리스는 버전만 출력합니다.

두 설치의 번호가 같으면 패키지 파일이 같다고 봐도 됩니다. 보안 검사는 아닙니다.

- **포함하는 것:** `eosa`와 `eosa_core` 패키지의 모든 파일(JSON 스키마 포함). 두 패키지 중
  한 파일만 바뀌어도 번호가 달라집니다.
- **포함하지 않는 것:** Python, 다른 의존성, 버전 같은 패키지 메타데이터. `__pycache__`의
  컴파일된 파일도 포함하지 않으므로, `.pyc` 파일만 고치면 번호는 그대로입니다.
  반대의 경우도 있습니다. `.py` 파일을 크기와 시각을 그대로 두고 고치면 Python이 옛
  `.pyc`를 실행할 수 있습니다. 이때 번호는 고친 파일을 가리키지만 실행되는 것은 옛 코드입니다.
- **설치 후 바뀐 파일:** eosa는 지금 있는 파일을 읽습니다. 파일을 고치면 번호가
  달라집니다. 파일을 지우거나 추가하면 `unknown`입니다. 예를 들어 macOS의 Finder가
  패키지 폴더에 `.DS_Store` 파일을 넣을 수 있습니다.
- **만드는 방법:** 파일마다 `<파일의 SHA-256>  <경로>` 한 줄을 만들어 경로순으로 정렬하고,
  그 전체의 SHA-256에서 앞 16진수 12자리를 씁니다. 어떤 파일이 있어야 하는지는 설치
  기록(`RECORD`)에서 확인합니다.
- **`unknown`인 경우:** editable 설치나 소스 폴더에서 실행할 때, 설치 기록이 없거나
  손상되었거나 SHA-256 해시가 없을 때, 패키지 파일이 없거나 추가되었거나 읽을 수 없거나
  이름에 제어 문자가 있을 때, 읽는 동안 파일이 바뀔 때, 패키지 파일이 모두 합쳐 64 MiB를 넘을 때입니다.

번호에 해당하는 커밋을 찾으려면 최신 상태의 클론에서 다음을 실행하고 번호를 찾으세요.
`main`에서 패키지를 바꾼 최근 커밋 20개의 버전 줄을 출력합니다.

```sh
for commit in $(git log -20 --format=%H origin/main -- src/eosa contracts packages/eosa-core/src); do
  echo "$commit $(uvx --from "git+file://$PWD@$commit" eosa --version)"
done
```

다른 브랜치의 코드는 `origin/main`을 그 브랜치로 바꾸세요. 이후 문서나 테스트만 바꾼
커밋은 번호가 같습니다. 이 기능보다 앞선 커밋은 번호를 출력하지 않습니다. 설치된
파일을 고쳤다면 그 번호에 해당하는 커밋은 없습니다. `pip install git+https://...`는
`eosa-core`를 PyPI에서 가져오므로 이때도 해당하는 커밋이 없을 수 있습니다.
