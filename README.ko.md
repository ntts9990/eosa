<div align="center">

<h1>eosa</h1>

**goppi holds the reins. eosa audits the ride.**

*eosa*(어사, "EO-sa"): 조선의 암행어사. 보고를 그대로 믿지 않고 직접 살피는 관리에서
따왔습니다.

### 평가는 끝났습니다. 그 결과로 어디까지 말할 수 있나요?

지원하는 평가 파일에서 확인된 사실, 빠진 근거, 다음 확인 과제를 살펴보세요.

**에이전트용 로컬 CLI · 구조화된 JSON · 네트워크 서버나 모델 호출 없이**

[![CI](https://github.com/ntts9990/eosa/actions/workflows/ci.yml/badge.svg)](https://github.com/ntts9990/eosa/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/eosa)](https://pypi.org/project/eosa/)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue)](https://pypi.org/project/eosa/)
[![라이선스: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/ntts9990/eosa/blob/main/LICENSE)

**[직접 실행하기](#빠른-시작)** · [에이전트와 사용하기](#에이전트-사용) · [지원 형식](#지원-형식) · [문서](#문서)

[English](https://github.com/ntts9990/eosa/blob/main/README.md) · **한국어**

</div>

**한 가지 예:** DeepEval 실행 결과에 실패한 사례 하나와 지표 세 개가 있습니다.
지표 하나는 `1`점, 하나는 `0`점이고, 나머지 하나는 평가기가 오류를 냈습니다.
eosa는 오류에 점수를 지어내지 않고 별도 상태로 세며, 계획된 사례 목록은
알 수 없는 상태로 남깁니다. 그다음 평가기 오류를 살피고 계획된 사례 목록을
제공하라는 확인 과제를 알려줍니다. 코딩 에이전트가 JSON의
집계와 한계를 이용해 조사할 수 있고,
선택한 원본과 결과를 함께 보관해 나중에 다시 확인할 수도 있습니다.

eosa는 평가 도구가 만든 지원 형식의 완료된 로컬 파일을 읽습니다.
평가를 다시 실행하거나, 생성 도구의 판정을 독립적으로 증명하거나, 여러 도구의
결과를 하나의 품질 점수로 합치지 않습니다. 지원하는 파일을 검사하는 데
Docker, 대시보드, 제공자 인증 정보는 필요하지 않습니다.

eosa는 Goppi의 **선택형 퍼스트파티 근거 검토 동반 앱**으로 개발 중입니다.
Goppi는 평가 실행·내보내기·원생 오프라인
검증을, eosa는 완료된 내보내기의 비교·누락 근거·다음 확인 과제 해석을
맡습니다. CLI 패키지는 서로 독립적이며 DeepEval·Langfuse 등의
지원도 유지합니다. 이 운영 관계가 생성 도구의 출처나 판정의 진실성을
독립적으로 증명하지는 않습니다. 현재 Goppi 인계는 호환되는 로컬 소스 빌드가
필요하며, 공개 npm `0.0.1`에는 필요한 명령이 없습니다.

> [!NOTE]
> **이 안내는 `eosa==0.0.2`를 대상으로 합니다.** [CLI를 설치하면](#설치한-패키지--002)
> 자동 입력 처리, 목적별 근거 보기와 실행 단계 검토·보관을 사용할 수 있습니다.
> [소스 체크아웃](#개발본--현재-main-체크아웃)은 저장소 예제나 개발에 필요합니다.
> `capabilities --json`으로 설치된 경로를 확인하세요.

## 빠른 시작

**Python 3.12 이상**과 [uv](https://docs.astral.sh/uv/)가 필요합니다. 아래의 선택형
합성 예제 다운로드에는 `curl`을 사용합니다.
파일 기반 CLI 작업은 Linux와 macOS의 CPython 3.12에서 테스트합니다. CI는 모든 PR과
`main` push마다 Ubuntu 26.04(x64)와 macOS 26(arm64)에서 전체 검사를 돌립니다.
일반 아티팩트 읽기를 포함해 Unix/POSIX 파일 API가 필요합니다.

### 설치한 패키지 · 0.0.2

**1. 설치하고 파일을 검사합니다.** 앱만 설치해도 호환되는 `eosa-core`가
함께 설치됩니다. 공개 합성 예제를 다운로드하세요. 체크아웃이나 API 키는 필요하지 않습니다.

```sh
uv tool install 'eosa==0.0.2'
eosa capabilities --json
example_dir=$(mktemp -d)
curl -fsSLo "$example_dir/test_run.json" \
  https://raw.githubusercontent.com/ntts9990/eosa/ad043e0a3da26b80bca134bb6ead56401b8d846b/fixtures/examples/deepeval-auto-4.3.1/ordinary.json
eosa audit-deepeval "$example_dir/test_run.json" --json
```

같은 `uv tool install` 명령으로 uv가 설치한 이전 `eosa` 도구도
`--force` 없이 갱신됩니다. 셸에서 `eosa`를 찾지 못하면
`uv tool update-shell`을 실행하고 새 셸을 여세요.

**2. 결과를 읽습니다.** 파일에는 **사례 1개**와 **지표 3개**가 있습니다. 두 지표는
점수(`1`과 `0`)가 있고 **1개는 평가기 오류**입니다. 오류에는 점수를 지어내지 않고
별도 상태를 유지하며, `0`점을 곧바로 작업 실패로 읽지 않습니다. DeepEval이 선언한
통과·실패 사례 수는 제공된 사례와 일치합니다. 다음은 실제 출력에서 고른 필드입니다.

```json
{
  "schema": "deepeval_accounting.v3",
  "counts": {
    "cases": {"source_false": 1, "source_true": 0, "total": 1},
    "metrics": {"error": 1, "observed_zero": 1, "scored": 2, "total": 3, "unscored": 0}
  },
  "declared_case_counts": {"comparison": {"failed": "matches", "passed": "matches"}},
  "source": {"format": "deepeval.test-run", "producer_version_state": "unknown"},
  "next_actions": ["INSPECT_EVALUATOR_ERRORS", "SUPPLY_PLANNED_INVENTORY_FOR_MISSINGNESS"],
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

**3. 다음을 확인합니다.** 그 지표로 결론을 내리기 전에 평가기 오류를 살피고,
빠진 사례가 없다고 말하기 전에 계획된 사례 목록과 파일을 대조하세요.
`INSPECT_EVALUATOR_ERRORS`, `PLANNED_INVENTORY_UNKNOWN`,
`NO_CAUSAL_FAILURE_ATTRIBUTION`이 이 한계를 드러냅니다.
종료 코드 `0`은 보고서가 생성됐다는 뜻이지 실행이 통과했거나 원천 판정이
검증됐다는 뜻이 아닙니다. 입력과 분석을 함께 보관하려면
[로컬 기록으로 저장하세요](#다시-찾아볼-수-있는-결과-보관).

직접 만든 완료된 DeepEval TestRun 파일에는 로컬 경로와
[지원되는 입력 형식](#지원-형식)을 사용하세요. 다운로드한 파일은 고정 지표로
합성 DeepEval 실행을 돌려 나온 출력을 그대로 둔 것이며, 모델은 호출하지 않았습니다.

### 개발본 · 현재 main 체크아웃

소스를 개발하거나 저장소 예제를 실행할 때 체크아웃을 사용하세요. 설치한 도구와
구분되도록 해당 디렉터리 안에서 `uv run`으로 실행합니다. 이미 체크아웃이 있다면
저장소 루트에서 아래 `uv sync`부터 실행하세요.

```sh
git clone https://github.com/ntts9990/eosa.git
cd eosa
uv sync --frozen --all-groups
uv run --frozen --no-sync eosa capabilities --json
uv run --frozen --no-sync eosa audit-deepeval \
  fixtures/examples/deepeval-auto-4.3.1/ordinary.json --json
```

위 배포판 예제와 같은 DeepEval 파일을 읽습니다. 자동 reader는
`deepeval_accounting.v3`를 만들고, 파일에 DeepEval 버전 선언이 없으므로 생성 도구
버전을 추측하지 않고 알 수 없는 상태로 둡니다. 이 예제에는 버전 옵션, 생성 도구
설치, Goppi, 제공자 호출이 필요하지 않습니다.
체크아웃 명령에는 항상 `uv run --frozen --no-sync eosa` 접두사를 사용하세요.
다른 경로는 [포함된 작업 흐름](#포함된-작업-흐름)에 있습니다.

<details>
<summary><strong>네이티브 측정 → 수락 분류 흐름 실행하기</strong></summary>

위에서 체크아웃을 준비했다면 저장소 루트에서 실행하세요. 이 예제의 정책과
fixture는 저장소에 있으며 설치된 패키지에는 포함되지 않습니다.

```sh
mkdir -p output
uv run --frozen --no-sync eosa ingest \
  --format underwrite.evidence-bundle --version v1 \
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
`read.v2`는 명시적인 `measurement_policy.v3`을 사용하고, 보정 진단값은 판정에
투표하지 않습니다. 최종 분류는 `screened`이며, 사람의 검토가 필요하고
`merge_authorized`는 false로 유지됩니다. 필요한 주장마다 `--read`를 반복해 전달하세요.
[측정의 의미](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#measurement-meaning-and-migration)를 참고하세요.

</details>

## 왜 eosa인가요?

| 평가 후 궁금한 점 | eosa가 제공하는 것 |
| --- | --- |
| 요약과 제공된 기록이 일치하나요? | DeepEval의 점수·평가기 오류·선언된 사례 수, Langfuse의 점수 종류와 연결 관계를 집계합니다. 지표 요약 집계까지 검증했다고 간주하지 않습니다. |
| 무엇이 아직 알려지지 않았나요? | 계획된 사례가 알려지지 않았거나 원천 주장을 검증하지 못했음을 드러냅니다. 알 수 없는 값을 0으로 세지 않습니다. |
| 이 근거로 측정할 수 있나요? | 별도의 네이티브 이진 사건 경로에서 선언한 사건과 정책에 따라 측정합니다. 외부 점수를 범용 품질 판정으로 쓰지 않습니다. |
| 나중에 결론을 다시 확인할 수 있나요? | 선택한 입력 바이트와 분석을 비공개 기록에 보관하고 나중에 검증·조회할 수 있습니다. |

## 작동 방식

- **평가 도구:** 평가를 실행하고 결과 파일을 내보냅니다.
- **eosa:** 제공된 결과를 검사하고 확인한 내용과 부족한 근거를 JSON으로
  정리하며, 선택한 원본 파일과 결과를 함께 보관할 수 있습니다.
- **사람이나 에이전트:** 부족한 근거를 확인하고 다음 작업을 결정합니다.

각 명령은 선택한 입력 프로필이 지원하는 범위만 검사합니다. 원천 판정은 여전히
원천의 주장이고, eosa는 변경을 적용하거나 병합 권한을 부여하지 않습니다.
별도의 네이티브 이진 사건 경로는 명시한 사건과 정책 아래에서만 측정하며, 임의의
외부 점수를 측정값으로 바꾸지 않습니다.

## 에이전트 사용

코딩 에이전트에 완료된 로컬 내보내기 파일과 선택한 사용 경로를 알려주세요.
배포판은 `eosa`, 체크아웃은 해당 디렉터리의
`uv run --frozen --no-sync eosa`로 `capabilities --json`과 명령의
`--help`를 확인하게 하세요. 패키지 버전만으로 지원 기능을 판단하지 않습니다.

현재 체크아웃에는 클라이언트가 필요할 때 시작하는 로컬 stdio MCP 진입점
`eosa-mcp`도 있습니다. 읽기 전용 `eosa_capabilities`는 CLI와 같은
`capabilities.v1` JSON을 돌려줍니다. `eosa_inspect_result_v1`과
`eosa_inspect_result_v2`는 각각 로컬 `evidence_result.v1`과
`evidence_result.v2` 파일의 구조 요약을 CLI와 같은 JSON으로 돌려줍니다.
`eosa_inspect_result_v1_actions`와 `eosa_inspect_result_v2_actions`는
같은 파일에서 항목별 다음 행동·선언된 의미 결합의 개수를 집계합니다.
`eosa_audit_baseline`은 완료된 로컬 Goppi baseline exchange v2 디렉터리에서
기술적 근거를 CLI와 같은 JSON으로 돌려줍니다. 이는 독립적으로 검증된 producer 결과가
아니라 원본 주장입니다.
`eosa_records_read_trajectory`는 저장된 Goppi trajectory 기록의 현재 바이트를
검사해 제한된 크기의 요약을 돌려주며 Goppi를 실행하지 않습니다. 과거 verifier 보고가 새 검증으로
바뀌지는 않습니다.
`eosa_review_pair`는 결속된 입력·정책·review context 파일을 CLI의
`review-pair --view summary --json`으로 읽어 선언된 조건 분포와 검토 한계만 돌려줍니다.
입력에서 온 조건 문장은 요약에 싣지 않으며 변경 승인 권한을 부여하지 않습니다.
`eosa_records_list`는 로컬 기록 저장소의 ID와 완료·미공개 상태를 한 페이지에
최대 50개씩 돌려줍니다. 다음 페이지에는 같은 root와 응답의 offset·catalog digest를
사용합니다. 목록이 바뀌면 첫 페이지부터 다시 읽어야 하며, label은 생략됩니다.
목록 조회는 저장 파일의 무결성이나 출처를 검증하지 않습니다.
`eosa_records_show`는 선택한 기록의 canonical manifest 정보와 정확한
파일 이름을 한 번에 최대 16개씩 돌려줍니다. 크기·해시는 manifest의 선언 값이며,
저장 바이트와 직접 링크 검사는 별도 `records verify`가 담당합니다.
`eosa_records_verify`는 그 읽기 전용 검사를 수행해 `valid`, 검사한 파일·링크
개수에 해당하는 상태 코드 배열을 돌려줍니다. 코드는 좌표와 결합하지 않으며 반복 횟수가 finding 개수입니다. `valid: false`는 도구 오류가 아니라
무결성 실패 결과이며 출처나 승인 권한은 뜻하지 않습니다.
`eosa_records_read_json`은 선택한 저장 JSON 파일의 바이트를 manifest와
대조한 뒤 전체 CLI 결과가 16KiB 이하일 때만 내용을 돌려줍니다. 큰 문서는
`records read-json` 기본 CLI 보기를 사용합니다. 보관 내용은 신뢰할 수 없는
데이터이며 eosa의 지시나 승인으로 해석하지 않습니다.
`eosa_inspect`는 `artifact_case.v1` manifest의 선택 파일 바이트와
선택적 예상 해시를 검사해 관찰 투영 상태를 돌려줍니다. `not_created`는
도구 오류나 배포 결정이 아닌 검사 결과입니다.
`eosa_audit_deepeval`은 제공된 사례·지표, 평가기 오류와 미채점
개수를 이름과 오류 원문 없이 돌려줍니다. 계획된 사례와 기대 모집단은
여전히 알 수 없습니다.
`eosa_audit_deepeval_trace`는 제공된 trace·span 상태와 부모 참조
개수를 개별 좌표 없이 돌려줍니다. 부모 연결은 인과관계나 계측 완전성을
증명하지 않습니다.
`eosa_audit_deepeval_bound`는 TestRun과 소유자 선언 binding pack을
각각 한 번 읽고 두 바이트 해시, 지표 상태·행동·semantic binding 개수를
돌려줍니다. 소유자의 선언은 독립 확인된 사실이 아닙니다.
`eosa_audit_langfuse`는 선택한 관찰·점수 파일 두 개의 score 종류,
연관 상태와 수집 정보를 행 원문 없이 돌려줍니다. 두 파일의 수집 창이
일치하는지와 export가 완전한지는 확인하지 않습니다.
`eosa_audit_langfuse_score_source`는 같은 두 파일에서 알려진·알 수
없는 score source 선언 개수를 돌려줍니다. 행위자 신원이나 평가기 실행을
검증하지는 않습니다.
파일의 결과 스키마와 필요한 보기에 맞는 검사 도구를 고르세요. 검사·저장 기록 요약은
결과를 측정하지 않습니다. `review-pair`는 제공된 입력·정책으로 짝지은 계산을 수행하지만
원본 결과를 독립 검증하거나 변경을 승인하지 않습니다. MCP 클라이언트에서 이 명령을 시작하도록 설정할
수 있지만, 패키지는 상주 프로세스나 클라이언트 설정을 설치하지 않습니다.
다른 근거 검사와 기록 읽기는 문서화한 CLI 또는 Python API를 사용합니다.
전체 도구 목록과 각 도구의 한계는
[에이전트 사용 안내](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md)에 있습니다.

Python에서는 선택한 환경의
`eosa.instrument.ingest.deepeval_accounting.audit_deepeval_file(Path(...))`를
사용할 수 있습니다. 자동 입력은 입력 구조에서 지원되는 reader를 선택하므로
생성 도구 버전을 추측할 필요가 없고, 현재 결과 계약을 반환합니다.

터미널을 사용할 수 있는 에이전트에게 다음과 같이 요청할 수 있습니다.

> 선택한 eosa 사용 경로로
> `/absolute/path/to/completed-deepeval-test-run.json`을 검토하세요.
> capabilities와 도움말을 확인하고 지원되는 집계 경로를 사용하세요.
> 자동 입력이 지원되면 그 경로를 사용하고, 그렇지 않으면 버전을 추측하지 말고
> 배포판이 지원하는 프로필임을 확인할 근거를 요구하세요.
> 평가기 오류, 점수 없는 지표, 입력 식별 정보, 부족한 근거, 해석 한계와
> 다음 확인 작업을 보고하세요.
> 생성 도구를 다시 실행하거나 종료 코드 `0`을 일치 또는 승인으로 해석하지 마세요.

선택 설치형 [eosa-review 스킬](https://github.com/ntts9990/eosa/blob/main/skills/eosa-review/SKILL.md)은 Codex와
Claude Code에서 재사용할 수 있는 지침을 제공합니다.
[설정과 사용 안내](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#optional-artifact-review-skill)에 따라 사용하며,
스킬은 PyPI 패키지가 아니라 저장소에 있습니다. 스킬이 CLI를 설치하거나
백그라운드 서비스를 추가하지는 않습니다.
직접 만든 자동화에서도 같은 CLI와 가져와 사용할 수 있는 Python API를 이용할 수 있습니다.

## 지원 형식

지원 범위는 선택된 로컬 페이로드이며, 각 도구의 모든 API·내보내기·버전을
뜻하지 않습니다. 선택한 실행 파일의 capabilities와 연결된 안내에서 정확한
입력 요구사항을 확인하세요.

### 지원 프로필 · 0.0.2

| 입력 | 지원 프로필 | 시작 경로 |
| --- | --- | --- |
| **Goppi** | 완료된 baseline exchange manifest v2; 채택된 paired trajectory | [`audit-baseline`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#audit-a-completed-goppi-baseline-as-common-evidence) · [`project-baseline`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#project-a-completed-goppi-baseline-into-event-observations) · [`audit-trajectory`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-a-goppi-paired-trajectory) |
| **Langfuse** | 호환 blob 배열 또는 공식 CLI 목록 캡처; 파일 쌍 자동 선택 | [`audit-langfuse`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#account-for-langfuse-score-kinds-and-associations) |
| **DeepEval** | 호환 TestRun 자동 집계; 선택형 trace 보기와 의미 바인딩 | [`audit-deepeval`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#account-for-deepeval-scores-and-evaluator-errors) |
| **외부 공통 결과** | `evidence_result.v1` 또는 `evidence_result.v2` | [`inspect-result`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#inspect-an-external-common-result) |
| **네이티브 근거** | `underwrite.evidence-bundle` / `v1` | `ingest` → `measure` → `accept` |
| **Inspect AI** | `inspect.eval-log` / `0.3.263` | `ingest` |
| **OpenInference** | `openinference.traces` / `0.1.38` | `ingest` |
| **OTLP JSON** | `otlp-json.traces` / `0.160.0` | `ingest` |

Promptfoo 결과도 읽을 수 있습니다. [사용 안내](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#audit-promptfoo-counts)를 참고하세요.

네이티브 입력 형식 이름 `underwrite.evidence-bundle`은 데이터 호환을 위해 유지하며
다음 버전에서 정리합니다.

링크된 궤적 안내에는 개발 체크아웃의 계약도 포함됩니다. eosa 0.0.2와 현재 개발
체크아웃은 `goppi_trajectory_review.v3`을 반환하며,
내보내기의 cycle 상태, 단계 판정 상태, 선언된 실행 모델도 생산자 주장으로
드러내고 `--view outcome-actions`도 제공합니다. 보기 선택과 검증기 상태 해석 전에는
사용 중인 실행 파일의 `capabilities --json`을 확인하세요. 설치본과 체크아웃 모두
paired 내보내기와 오프라인 검증에 호환되는 Goppi 소스 빌드가 필요합니다.

### 포함된 작업 흐름

- **자동 입력:** 호환되는 DeepEval TestRun과 Langfuse blob 배열 또는 [공식 CLI 목록 캡처](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#read-official-langfuse-cli-captures-offline)를
  생성 도구 버전·프로필 선택 없이 읽습니다. 페이로드에서 실제 배포 버전을
  확인할 수 없으면 알 수 없는 상태로 두며, 이전 계약 재현용 선택자는 유지합니다.
- **목적별 보기와 저장:** 선택된 DeepEval trace 구조, 생성 도구 버전에 독립적인
  `deepeval_metric_bindings.v2` 팩, Langfuse 행 인덱스 저장을 제공합니다.
  각 계약과 한계는 위 생성 도구별 안내를 따르세요.
- **공통 결과:** `inspect-result`가 `evidence_result.v2`도 받습니다.
- **Goppi 단계:** [`audit-trajectory`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-a-goppi-paired-trajectory)는
  조기 중단된 실행을 포함해 paired+trajectory 내보내기의 도구 상태와 평가 결과를
  비교합니다. 이 선택형 경로는 `run verify-paired`를 지원하는 Goppi 설치본이
  필요합니다. eosa는 설정된 실행 파일의 신원이나 실제 결속 검사를 독립적으로
  인증하지 않고, 그 검증 보고를 출처가 표시된 주장으로 다룹니다.
  공개 Goppi npm `0.0.1`에는 이 명령이 없어 현재는 로컬 소스
  빌드 경로입니다.
  제공자를 실행하거나 인과관계를 확립하거나 재시도 효과를 측정하지 않습니다.
  [`records audit-trajectory`](https://github.com/ntts9990/eosa/blob/main/STORAGE.md#retain-a-goppi-paired-trajectory)로
  같은 입력과 결과를 보관하고, `records read-trajectory`로 원본 내보내기와
  Goppi 없이 다시 확인할 수 있습니다.


fixture 출처와 검사 범위는
[아티팩트 요구사항](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#get-the-right-producer-artifact)과
[생성 도구 검증](https://github.com/ntts9990/eosa/blob/main/EVIDENCE_REVIEW.md)에 있습니다.
통제된 fixture는 실제 서버와의 상호 운용성이나 내보내기 완전성을 증명하지 않습니다.

| Goppi | eosa | 참고 |
| --- | --- | --- |
| 0.0.2 | 0.0.2 | 짝 도구와 번호를 맞춥니다. eosa-core 0.0.2는 eosa와 함께 배포됩니다. |

범용 `ingest` / `project`는 지원되는 내보내기를 정규화하며, 외부 관측은 현재
`measure` 경로로 이어지지 않습니다. Goppi `audit-baseline`은 설명용 공통 근거를,
`project-baseline`은 네이티브 사건 관측을 만들 수 있습니다. `inspect-result`는
설치된 공통 결과 계약과 항목 수를 검사할 뿐, 원천의 진위를 검증하거나 측정·수락
경로로 연결하지 않습니다. 조치 보기는 실행된 도구가 아닌 기록된 다음 확인 작업을 셉니다.

## 다시 찾아볼 수 있는 결과 보관

분석과 선택한 원본 바이트를 함께 보관하려면 `records`를 사용하세요.
다음은 완료된 로컬 DeepEval TestRun 파일을 **배포판**으로 저장하는 예제입니다.

```sh
eosa records audit-deepeval /path/to/test_run.json \
  --root ./review-store --id review-001 --json

eosa records read-json \
  --root ./review-store --id review-001 \
  --name analysis/accounting.json --json
```

자동 입력에는 생성 도구 버전 옵션이 필요하지 않습니다. 체크아웃에서는 두 명령
앞에 `uv run --frozen --no-sync`를 붙이세요. 캡처할 때마다 새 ID를 사용하며
기존 기록은 덮어쓰지 않습니다.
`records verify`는 저장된 데이터의 무결성을 검사합니다. `records measure`는
네이티브 측정을 캡처하고, `records replay-measure`는 검증된 저장 입력을 현재 엔진으로
다시 계산합니다. 원래 생성 도구를 실행하지 않습니다. 완료된 Goppi baseline v2 디렉터리는
`records audit-baseline`으로 다섯 파일과 설명용 결과를 함께 보관할 수 있습니다.
[Goppi 기록 안내](https://github.com/ntts9990/eosa/blob/main/STORAGE.md#retain-a-completed-goppi-baseline)를 참고하세요.

기록에는 비공개 내용이 담길 수 있는 원본 입력이 보관됩니다. 비공개 로컬 POSIX
파일시스템과 백업 전략을 선택하세요. `./review-store`는 시연용 위치이며 백업이
아닙니다. [저장 계약과 복구](https://github.com/ntts9990/eosa/blob/main/STORAGE.md)를 참고하세요.

## 결과가 의미하는 것

eosa는 서로 다른 종류의 근거를 구분합니다.

| 결과 | 확인할 수 있는 것 |
| --- | --- |
| 원천 집계 검사 | 제공된 행, 점수, 선언 요약 사이의 관계 |
| 바이트 해시와 기록 검증 | 선택한 바이트의 동일성과 무결성. 독립적인 출처 증명은 아님 |
| 네이티브 측정 | 제공된 사건 정의, 모집단, 통계 가정 아래의 결과 |
| 수락 분류 | 선언된 주장과 read에 따른 정책 결과. 병합이나 배포 권한은 없음 |

`not_measured`, `indeterminate`, `abstained`는 서로 다른 상태로 유지됩니다.
빠진 정보는 명시적으로 드러납니다. 원천 점수가 자동으로 보정된 확률이 되는 것은 아니며,
명령 실행에 성공했다고 배포가 승인되는 것도 아닙니다.

## 설치

버전을 지정해 앱을 설치하면 호환되는 코어가 의존성으로 선택됩니다. 설치된 프로필은
`eosa --help`와 `eosa capabilities --json`으로 확인하세요.

```sh
uv tool install 'eosa==0.0.2'
eosa --help
eosa capabilities --json
```

같은 `uv tool install` 명령으로 uv가 설치한 이전 도구도 `--force` 없이
갱신됩니다. 실행 파일이 `PATH`에 없다면 `uv tool update-shell`을 실행하고
새 셸을 여세요.

가져와 쓰는 Python API에는 Python 3.12 환경을 사용하세요.

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python 'eosa==0.0.2'
.venv/bin/python - <<'PY'
from pathlib import Path
from eosa.instrument.ingest.deepeval_accounting import audit_deepeval_file

result = audit_deepeval_file(Path("/path/to/test_run.json"))
print(result["next_actions"])
PY
```

설치된 배포물에는 실행 코드와 스키마가 들어 있습니다. 안내 문서, 합성 fixture,
선택형 에이전트 스킬, 기여 도구는 GitHub 저장소에 있으며 해당 예제를 실행하려면
체크아웃이 필요합니다.

## CLI

각 옵션은 `eosa <command> --help`로 확인하세요. 위 작업 흐름 외에도
`inspect`는 아티팩트 매니페스트를 검사하고, `check`는 릴리스 근거의 연결을,
`absence`는 모집단의 존재 여부를, `boundary scan`은 설정된 판정 어휘를 검사합니다.
`drift check` / `pins refresh`는 제공된 핀 등록부를 다룹니다.
각 명령 계열의 결과와 오류는 [JSON 계약](https://github.com/ntts9990/eosa/tree/main/contracts/)에 정의되어 있습니다.

<a id="개발-체크아웃의-근거-검사-파일럿"></a>

## 문서

다음 안내 문서와 예제는 실행용 wheel 바깥의 GitHub 저장소에 있습니다. 설치된
패키지에는 CLI와 Python API에 필요한 스키마가 포함됩니다.

| 알아볼 내용 | 안내 |
| --- | --- |
| 에이전트 실행, 입력 선택, JSON 해석 | [에이전트 사용](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md) |
| 두 공통 결과의 주변분포 차이와 항목 대응 부재 확인 | [주변분포 비교](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-two-common-result-marginals) |
| 선언, 쌍대 근거, 생산자 handoff 비교 | [근거 작업 흐름](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-declarations) |
| 저장, 검증, 조회, 재계산 | [로컬 기록](https://github.com/ntts9990/eosa/blob/main/STORAGE.md) |
| 생성 도구 fixture와 검증 범위 | [생성 도구 근거](https://github.com/ntts9990/eosa/blob/main/EVIDENCE_REVIEW.md) |
| CLI와 순수 계산 코어 확장 | [기여 안내](https://github.com/ntts9990/eosa/blob/main/CONTRIBUTING.md) · [아키텍처 규칙](https://github.com/ntts9990/eosa/blob/main/AGENTS.md) |

## 기여

재현 가능한 아티팩트, 구체적인 작업 흐름, 수정안을 제안해 주세요.
[이슈](https://github.com/ntts9990/eosa/issues)에 생성 도구의 버전과 기대하는
결과를 적고, 예제는 민감한 정보를 제거한 것만 공유하세요. 로컬 preflight와 PR 검사는
[CONTRIBUTING.md](https://github.com/ntts9990/eosa/blob/main/CONTRIBUTING.md), 비공개 취약점 신고는
[SECURITY.md](https://github.com/ntts9990/eosa/blob/main/SECURITY.md)를 참고하세요.

유지관리자 배포 절차는
[RELEASING.ko.md](https://github.com/ntts9990/eosa/blob/main/RELEASING.ko.md)를 따릅니다.

## 라이선스

[Apache-2.0](https://github.com/ntts9990/eosa/blob/main/LICENSE). 적용한 정책 템플릿의 CC 라이선스는
[LICENSING.md](https://github.com/ntts9990/eosa/blob/main/LICENSING.md)에 기록되어 있습니다.
