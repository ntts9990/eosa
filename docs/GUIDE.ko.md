# eosa 사용 안내서

[English](GUIDE.md) · **한국어**

이 안내서는 [README](../README.ko.md)의 세부 내용을 담습니다. 설치 방법, 빠른 시작
결과 전체, 지원 프로필, 로컬 기록, 결과가 의미하는 것을 다룹니다. 대상은
`eosa==0.0.5`입니다. 사용하는 실행 파일의 `eosa capabilities --json`으로 경로를
확인하세요. 패키지 버전만으로는 지원 경로를 판단할 수 없습니다.

## 설치

eosa에는 **Python 3.12 이상**이 필요합니다. 파일 기반 CLI 작업은 Linux와 macOS의
CPython 3.12에서 테스트합니다. CI는 모든 PR과 `main` push마다 Ubuntu 26.04(x64)와
macOS 26(arm64)에서 전체 검사를 돌립니다. 일반 아티팩트 읽기를 포함해 Unix/POSIX
파일 API가 필요합니다.

### CLI

```sh
uv tool install 'eosa==0.0.5'
eosa --help
eosa capabilities --json
```

앱만 설치해도 호환되는 `eosa-core`가 함께 설치됩니다. 같은 `uv tool install` 명령으로
uv가 설치한 이전 `eosa` 도구도 `--force` 없이 갱신됩니다. 셸에서 `eosa`를 찾지 못하면
`uv tool update-shell`을 실행하고 새 셸을 여세요. 설치 없이 명령 하나만 실행하려면
`uvx eosa@0.0.5 <command>`를 사용하세요.

### Python API

같은 앱 버전을 Python 3.12 환경에 설치합니다.

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python 'eosa==0.0.5'
.venv/bin/python - <<'PY'
from pathlib import Path
from eosa.instrument.ingest.deepeval_accounting import audit_deepeval_file

result = audit_deepeval_file(Path("/path/to/test_run.json"))
print(result["next_actions"])
PY
```

자동 입력은 입력 구조에서 지원되는 reader를 고르므로 생성 도구 버전을 추측하지 않고,
현재 결과 계약을 반환합니다.

설치된 배포물에는 실행 코드와 스키마가 들어 있습니다. 이 안내서, 합성 fixture,
선택형 에이전트 스킬, 기여 도구는 GitHub 저장소에 있으며 실행하려면 체크아웃이
필요합니다.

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
| **Goppi** | 완료된 baseline exchange manifest v2; 채택된 paired trajectory | [`audit-baseline`](../AGENT_USAGE.md#audit-a-completed-goppi-baseline-as-common-evidence) · [`project-baseline`](../AGENT_USAGE.md#project-a-completed-goppi-baseline-into-event-observations) · [`audit-trajectory`](../AGENT_USAGE.md#compare-a-goppi-paired-trajectory) |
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
  인증하지 않습니다. npm의 Goppi 0.0.5에 이 명령이 들어 있습니다:
  `npm install -g @ntts9990/goppi@0.0.5` (Node.js 24 또는 26). eosa는 자체 작업이나
  제공자를 실행하지 않고, 인과관계를 확립하거나 재시도 효과를 측정하지 않습니다.
  [`records audit-trajectory`](../STORAGE.md#retain-a-goppi-paired-trajectory)로 같은
  입력과 결과를 보관하고, `records read-trajectory`로 원본 내보내기와 Goppi 없이 다시
  확인할 수 있습니다.

eosa 0.0.5는 v1 내보내기에는 `goppi_trajectory_review.v3`을, `execution.v2`
내보내기에는 `goppi_trajectory_review.v4`를 반환하며, 내보내기의 cycle 상태, 단계
판정 상태, 선언된 실행기·공급자·모델 필드를 고정 공급자·모델 요구 없이 미검증 생산자
주장으로 드러내고 `--view outcome-actions`도 제공합니다. 보기 선택과 검증기 상태 해석
전에는 사용 중인 실행 파일의 `capabilities --json`을 확인하세요.

| Goppi | eosa | 참고 |
| --- | --- | --- |
| 0.0.5 | 0.0.5 | 2026-12-18 배포. Goppi, `eosa`, `eosa-core`는 같은 버전을 씁니다. `statistics-paired`, `statistics-bounds`, `statistics-rare`를 추가합니다. `eosa`는 이제 `scipy==1.18.1`이 필요합니다. `claude_code_2_1_341_native` 실행 프로필을 받습니다. stderr 오류 출력은 `evidence_error.v2`를 씁니다. `ingest`와 `project` 오류는 `instrument_error.v2`를 씁니다. [변경 기록](../CHANGELOG.md#005)을 참고하세요. |
| 0.0.4 | 0.0.4 | Goppi 공개 evalset authoring 교환을 검사하는 `audit-authoring`을 추가합니다. `eosa-core` 0.0.4가 `eosa` 0.0.4와 함께 배포됩니다. |
| 0.0.3 | 0.0.3 | 앞으로 호환성을 유지할 최초 기준선(유지관리자 결정(2026-12-14))이며, 0.0.2와 Pi 1.5.0 기록을 포함한 이전 사양·기록의 호환성 및 마이그레이션은 보장 범위 밖입니다. `pi_1_8_0` / `native_pi_1_8_lifecycle.v1` trajectory 검토·기록 검증을 추가하며 `eosa-core` 0.0.3이 함께 배포됩니다. |
| 0.0.2 | 0.0.2 | 이전 짝 배포본이며 0.0.3 전방 호환성 보장 대상이 아닙니다. |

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
입력을 현재 엔진으로 다시 계산합니다. 원래 생성 도구를 실행하지 않습니다. 완료된 Goppi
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

선택형 [eosa-review 스킬](../skills/eosa-review/SKILL.md)은 스킬 지원 에이전트
(예: Codex, Claude Code)에서 재사용할 수 있는 지침을 제공하며, 터미널이나 MCP
클라이언트를 쓰는 모든 에이전트(Claude Code, Codex, agy, Pi 등)는 LLM 의존성이나
인증 정보 없이 `eosa`와 `eosa-mcp`를 직접 호출할 수 있습니다. [설정과 사용
안내](../AGENT_USAGE.md#optional-artifact-review-skill)에 따라 사용하며, 스킬은 PyPI
패키지가 아니라 저장소에 있습니다. 스킬이 CLI를 설치하거나 백그라운드 서비스를 추가하지는
않습니다.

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
eosa 0.0.6 (code 3f9a1c2b7d04)
eosa 0.0.6 (code unknown)
```

두 설치의 번호가 같으면 설치된 패키지 파일이 같습니다.

- **포함하는 것:** `eosa`와 `eosa_core` 패키지의 모든 파일(JSON 스키마 포함). 두 패키지 중
  한 파일만 바뀌어도 번호가 달라집니다.
- **포함하지 않는 것:** Python, 다른 의존성, 버전 같은 패키지 메타데이터. 번호는 설치된
  코드를 가리킵니다. 설치 후 파일이 바뀌지 않았다는 증명은 아닙니다.
- **만드는 방법:** 파일마다 `<파일의 SHA-256>  <경로>` 한 줄을 만들어 경로순으로 정렬하고,
  그 전체의 SHA-256에서 앞 16진수 12자리를 씁니다. 파일 해시는 설치 기록(`RECORD`)에서
  가져오며, eosa는 파일을 다시 읽지 않습니다.
- **`unknown`인 경우:** editable 설치나 소스 폴더에서 실행할 때, 또는 설치 기록이 없거나
  손상되었거나 불완전하거나 SHA-256 해시가 없을 때입니다.

번호에 해당하는 커밋을 찾으려면 최신 상태의 클론에서 다음을 실행하고 번호를 찾으세요.
`main`에서 패키지를 바꾼 최근 커밋 20개의 버전 줄을 출력합니다.

```sh
for commit in $(git log -20 --format=%H origin/main -- src/eosa contracts packages/eosa-core/src); do
  echo "$commit $(uvx --from "git+file://$PWD@$commit" eosa --version)"
done
```

다른 브랜치의 코드는 `origin/main`을 그 브랜치로 바꾸세요. 이후 문서나 테스트만 바꾼
커밋은 번호가 같습니다. `pip install git+https://...`는 `eosa-core`를 PyPI에서 가져오므로
그 번호에 해당하는 커밋이 없을 수 있습니다.
