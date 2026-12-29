<div align="center">

<h1>eosa</h1>

**평가는 끝났습니다. 그 결과를 goppi의 검사기 eosa로 검사합니다.**

eosa는 완료된 평가 파일을 읽고, 그 파일로 확인된 사실, 파일만으로 알 수 없는 것,
다음에 확인할 일을 사람이나 코딩 에이전트에게 알려줍니다.

[![PyPI](https://img.shields.io/pypi/v/eosa)](https://pypi.org/project/eosa/)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](https://pypi.org/project/eosa/)
[![CI](https://github.com/ntts9990/eosa/actions/workflows/ci.yml/badge.svg)](https://github.com/ntts9990/eosa/actions/workflows/ci.yml)
[![라이선스: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/ntts9990/eosa/blob/main/LICENSE)

사람용: [goppi 설치](https://github.com/ntts9990/eosa/blob/main/README.ko.md#goppi-설치). 에이전트에게 맡겨도 됩니다. 안내 주소와 부탁할 말을 이렇게 보내세요.

</div>

```text
https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md
eosa 설치해서 내 결과 파일을 봐 줘.
```

<div align="center">

에이전트용: [AGENT_USAGE.md](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md)를 먼저 읽으세요. 일마다 쓸 명령과, 결과를 읽는 방법이 있습니다.

[**빠른 시작**](#빠른-시작) · [**지원 형식**](#지원-형식) · [**에이전트·MCP**](#에이전트와-mcp에서-쓰기) · [**문서**](#문서)

[English](https://github.com/ntts9990/eosa/blob/main/README.md) · **한국어**

</div>

## goppi가 하는 일

goppi에는 명령이 두 개 있습니다. `goppi`는 비교를 실행합니다. `eosa`는 그 결과를 검사합니다.

`goppi`는 변경 전과 변경 후를 실행합니다. 같은 사례와 같은 검증기를 씁니다. 그리고 달라진 점을 기록합니다.

`eosa`는 끝난 평가 파일을 읽고 파일에 적힌 수 가운데 일부를 실제 행과 대조합니다. 예를 들어 Promptfoo의 성공·실패·오류 수와 Langfuse CLI가 가져온 항목 수를 대조합니다. DeepEval 파일에서는 사례마다 통과 여부가 적혀 있을 때 통과·실패 사례 수를 대조합니다. 지표별 합계는 대조 범위에 들지 않습니다. 파일만으로 알 수 없는 것도 알려 줍니다. 실제로 그렇게 실행했는지는 확인하지 못합니다. 모델, 네트워크, 자격 증명은 쓰지 않습니다.

| 지금 상황 | 설치할 것 |
| --- | --- |
| 에이전트의 프롬프트나 설정을 바꿨다 | `goppi`와 `eosa` (기본) |
| 비교만 하고 싶다 | `goppi`만 |
| DeepEval, Langfuse, Promptfoo 결과 파일만 있다 | `eosa`만 |

검사는 자동으로 시작되지 않습니다. `goppi`를 쓴 다음 [eosa 사용 안내](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-a-goppi-paired-trajectory)의 명령으로 `eosa`를 실행합니다.

goppi는 병합을 승인하지 않습니다. 사람이 결정합니다.

## goppi 설치

`goppi`에는 Node.js 24.x 또는 26.x가 필요합니다. 26.x에서는 26.15.1 이상을 쓰세요. `eosa`에는 [uv](https://docs.astral.sh/uv/)가 필요합니다. Python 3.12 이상이 없으면 uv가 내려받습니다.

macOS와 Linux에서는 세 가지 방법 가운데 하나로 설치합니다.

**`goppi`와 `eosa` (기본)**

```sh
npm install -g @ntts9990/goppi@latest
uv tool install eosa@latest
```

**`goppi`만**

```sh
npm install -g @ntts9990/goppi@latest
```

**`eosa`만**

```sh
uv tool install eosa@latest
```

PATH에 uv 디렉터리가 없다는 경고가 나오면 `uv tool update-shell`을 실행하고 새 터미널을 엽니다.

파일 형식별 검사 명령은 [지원 형식](https://github.com/ntts9990/eosa/blob/main/README.ko.md#지원-형식)에 있습니다.

`goppi`를 설치했으면 나빠진 예제를 실행합니다. API 키는 필요하지 않습니다. 실행하는 데 1~3분이 걸릴 수 있습니다. 컴퓨터가 바쁘면 더 걸립니다.

```sh
goppi try --scenario worse --human
cd goppi-try
goppi gate --run try-1 --human
```

`gate`는 `rejected`를 출력하고 종료 코드 3을 냅니다.

`eosa`도 설치했으면 이 결과를 검사합니다. 첫 번째 명령은 `goppi-try` 옆에 새 디렉터리 `goppi-export`를 만듭니다.

```sh
goppi run export-paired --run try-1 --output "$(cd .. && pwd -P)/goppi-export" --json
eosa audit-trajectory --exchange "$(cd .. && pwd -P)/goppi-export" --json
```

두 명령은 JSON을 출력하고 종료 코드 0을 냅니다. `eosa`의 출력은 긴 한 줄입니다. `gate`가 출력한 수와 같은 24쌍이 나옵니다. 각 쌍의 검증기 결과는 `true`에서 `false`로 바뀝니다. `goppi`의 판정인 `rejected`는 나오지 않습니다. 종료 코드 0은 승인이 아닙니다.

24쌍의 `comparability`는 모두 `unknown`입니다. 이 예제에서는 정상이며 오류가 아닙니다. 이 예제는 모델을 부르지 않고, `goppi`는 이 예제의 모델이나 예산 같은 실행 조건을 내보내지 않습니다. 그래서 `eosa`는 두 버전의 조건이 같았는지 알 수 없습니다.

## 왜 eosa인가요?

평가 실행은 통과율, 몇 개의 점수, 때로는 오류 몇 개가 담긴 요약으로 끝납니다.
그 요약으로 무언가를 주장하기 전에, 요약이 아래의 행과 맞는지, 어떤 결과가
빠졌는지, 어떤 "점수"가 실은 평가기 오류였는지 알아야 합니다. eosa는 완료된
파일을 검사해 구조화된 JSON으로 답하고, 알 수 없는 것은 알 수 없는 상태로 두며
다음 확인 작업을 알려줍니다. 모든 작업은 로컬에서 이뤄집니다. 모델 호출, 네트워크
서버, 인증 정보가 필요하지 않습니다.

## 빠른 시작

[uv](https://docs.astral.sh/uv/)로 CLI를 설치합니다(Python 3.12 이상).

```sh
uv tool install 'eosa==0.0.6'
```

합성 DeepEval 실행 결과를 내려받아 검사합니다.

```sh
curl -fsSLo test_run.json https://raw.githubusercontent.com/ntts9990/eosa/ad043e0a3da26b80bca134bb6ead56401b8d846b/fixtures/examples/deepeval-auto-4.3.1/ordinary.json
eosa audit-deepeval test_run.json --json
```

실제 출력에서 고른 필드입니다.

```json
{
  "schema": "deepeval_accounting.v3",
  "counts": {
    "cases": {"source_false": 1, "source_true": 0, "total": 1},
    "metrics": {"error": 1, "observed_zero": 1, "scored": 2, "total": 3, "unscored": 0}
  },
  "declared_case_counts": {"comparison": {"failed": "matches", "passed": "matches"}},
  "source": {"format": "deepeval.test-run", "producer_version_state": "unknown"},
  "next_actions": ["INSPECT_EVALUATOR_ERRORS", "SUPPLY_PLANNED_INVENTORY_FOR_MISSINGNESS"]
}
```

사례 1개, 지표 3개입니다. 두 지표는 점수(`1`과 `0`)가 있고 하나는 평가기 오류인데,
오류에는 점수를 지어내지 않고 별도 상태로 남깁니다. DeepEval이 선언한 통과·실패
사례 수는 제공된 사례와 일치합니다. 계획된 사례 목록은 알 수 없으므로, 빠진 것이
없다고 말하기 전에 그 목록을 달라고 요청합니다. 종료 코드 `0`은 보고서가 만들어졌다는
뜻이지 실행이 통과했다는 뜻이 아닙니다.

설치 없이 해 보려면 `uvx eosa@0.0.6 audit-deepeval test_run.json --json`으로 같은
명령을 임시 환경에서 실행할 수 있습니다. Python API, 소스 체크아웃, 플랫폼 안내는
[사용 안내서](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.ko.md#설치)를 참고하세요.

## 주요 기능

- **새 점수가 아니라 집계 검사.** DeepEval 사례마다 통과 여부가 적혀 있으면 파일에 적힌
  통과·실패 사례 수를 제공된 행과 대조합니다. DeepEval의 점수와 평가기 오류를 집계하고,
  Langfuse의 점수 종류와 연결 관계를 보고합니다.
- **알 수 없는 것은 알 수 없는 상태로.** 빠진 계획 사례, 검증하지 않은 원천 주장,
  밝혀지지 않은 생성 도구 버전을 그대로 드러내며, 0이나 통과로 세지 않습니다.
- **다음 확인 작업을 코드로.** DeepEval·Langfuse 집계 결과에는 에이전트가 문장을
  해석하지 않고도 쓸 수 있는 `next_actions`와 `limitations`가 들어 있습니다.
- **다시 찾아볼 수 있는 기록.** `eosa records`는 선택한 입력 바이트를 분석 결과와
  함께 보관하고, 나중에 검증하고 다시 읽습니다.
- **별도의 네이티브 측정 경로.** `ingest` → `measure` → `accept`는 명시한 정책 아래에서
  선언한 이진 사건을 측정합니다. 수락 분류에는 항상 사람의 검토가 필요하며 병합 권한을
  주지 않습니다.
- **에이전트를 위한 설계.** 구조화된 JSON 계약, `eosa capabilities --json`, 가져와 쓰는
  Python API, 읽기 전용 MCP 서버를 제공합니다.

## 지원 형식

| 입력 | eosa가 읽는 것 | 시작 명령 |
| --- | --- | --- |
| **DeepEval** | 완료된 TestRun; 선택형 trace 보기와 지표 바인딩 | [`audit-deepeval`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#account-for-deepeval-scores-and-evaluator-errors) |
| **Langfuse** | blob 배열 또는 공식 CLI 목록 캡처 | [`audit-langfuse`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#account-for-langfuse-score-kinds-and-associations) |
| **Goppi** | 완료된 baseline exchange v2; paired trajectory 내보내기 | [`audit-baseline`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#audit-a-completed-goppi-baseline-as-common-evidence) · [`audit-trajectory`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-a-goppi-paired-trajectory) |
| **공통 결과** | `evidence_result.v1`과 `evidence_result.v2` | [`inspect-result`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#inspect-an-external-common-result) |
| **Inspect AI** | `inspect.eval-log` `0.3.263` | `ingest` |
| **OpenInference** | `openinference.traces` `0.1.38` | `ingest` |
| **OTLP JSON** | `otlp-json.traces` `0.160.0` | `ingest` |
| **eosa 근거 번들** | 네이티브 이진 사건 관측 | [`ingest` → `measure` → `accept`](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.ko.md#네이티브-측정-흐름) |

Promptfoo 결과도 읽을 수 있습니다. [사용 안내](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#audit-promptfoo-counts)를 참고하세요.

지원 범위는 위에서 고른 로컬 페이로드이며, 각 생성 도구의 모든 API·내보내기·버전을
뜻하지 않습니다. 사용하는 실행 파일의 정확한 프로필은 `eosa capabilities --json`으로,
프로필별 세부 사항은 [사용 안내서](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.ko.md#지원-프로필)에서 확인하세요.

## 에이전트와 MCP에서 쓰기

`eosa-mcp`는 패키지에 함께 들어 있는 읽기 전용 로컬 stdio MCP 서버입니다. MCP
클라이언트가 필요할 때 시작하며, 상주 프로세스·네트워크 리스너·클라이언트 자동 등록은
없습니다. 22개 도구는 각각 대응하는 CLI 명령의 JSON 계약을 돌려주며, 대개 그 명령의
요약·제한 보기입니다. 일반적인 클라이언트 설정은 다음과 같습니다.

```json
{
  "mcpServers": {
    "eosa": {"command": "eosa-mcp"}
  }
}
```

터미널이나 MCP 클라이언트를 쓸 수 있는 에이전트(Claude Code, Codex, agy, Pi 등)는
특정 LLM 의존성이나 공급자 인증 정보 없이 `eosa`와 `eosa-mcp`를 바로 사용할 수 있습니다.
다음과 같이 맡겨 보세요.

> eosa로 `/absolute/path/to/test_run.json`을 검토하세요. `eosa capabilities --json`과
> 명령의 `--help`를 확인한 뒤 지원되는 집계 경로를 사용하세요. 평가기 오류, 점수 없는
> 지표, 빠진 근거, 해석 한계와 다음 확인 작업을 보고하세요. 생성 도구를 다시 실행하거나
> 종료 코드 `0`을 승인으로 해석하지 마세요.

선택형 [eosa-review 스킬](https://github.com/ntts9990/eosa/blob/main/skills/eosa-review/SKILL.md)은
이 작업 흐름을 스킬 지원 에이전트(예: Codex, Claude Code)용으로 묶어 둔 것입니다. 모든 MCP
도구와 CLI 경로, 각각의 한계는 [에이전트 사용 안내](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md)에 있습니다.

## 문서

| 안내 | 다루는 내용 |
| --- | --- |
| [사용 안내서](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.ko.md) | 설치 방법, 지원 프로필, 기록, 결과의 의미, CLI 개요 |
| [에이전트 사용](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md) | 모든 작업 흐름과 MCP 도구, 입력 선택, JSON 해석 |
| [로컬 기록](https://github.com/ntts9990/eosa/blob/main/STORAGE.md) | 근거 저장, 검증, 조회, 재계산 |
| [생성 도구 근거](https://github.com/ntts9990/eosa/blob/main/EVIDENCE_REVIEW.md) | 생성 도구별 fixture 출처와 검증 범위 |
| [JSON 계약](https://github.com/ntts9990/eosa/tree/main/contracts/) | 명령 계열별 결과·오류 스키마 |
| [기여 안내](https://github.com/ntts9990/eosa/blob/main/CONTRIBUTING.md) · [아키텍처 규칙](https://github.com/ntts9990/eosa/blob/main/AGENTS.md) | CLI와 순수 계산 코어 확장 |
| [변경 기록](https://github.com/ntts9990/eosa/blob/main/CHANGELOG.md) | 배포 이력 |

## 버전과 호환성

**`0.0.x` 버전은 과거 버전과의 호환성을 유지하지 않습니다**(유지관리자 결정(2026-12-24)).
`0.0.3`을 호환성을 유지하는 첫 버전으로 정한 2026-12-14의 결정을 대신합니다.

- 이전 `0.0.x` 버전의 정책, 원장, 기록, 결과, 명령은 다음 버전에서 쓰지 못하게 될 수 있습니다.
  goppi와 eosa가 주고받는 파일도 바뀔 수 있습니다.
- 지금 버전이 옛 파일을 읽더라도 다음 버전도 읽는다는 뜻은 아닙니다. 예를 들어 `0.0.6`은
  `0.0.3`이나 `0.0.5`가 저장한 trajectory 기록을 읽습니다. 그러나 `0.0.2`의 네이티브 근거 번들은
  거부합니다.

이렇게 하세요.

- **업데이트하기 전에** 시작한 검토를 시작한 버전으로 끝내세요. 버전은 `eosa --version`으로
  확인합니다.
- **보관하세요.** 원본 입력 파일, 정책, 기록 폴더 전체를 보관하고, 사용한 버전을 적어 두세요.
- **새 버전이 옛 파일을 거부하면** 파일이나 스키마 이름을 고치지 마세요. 그 파일을 만든 버전으로
  읽으세요. 예를 들어 `uvx eosa@0.0.5`는 설치된 eosa를 바꾸지 않고 `0.0.5`를 실행합니다. 새 버전으로
  이어 가려면 원본 입력에서 결과를 다시 만드세요.
  goppi가 내보낸 파일을 옛 eosa로 읽을 때는 goppi도 그 파일을 만든 버전이어야 합니다. eosa가 `PATH`에
  있는 `goppi`로 파일을 먼저 확인하기 때문입니다. 예를 들어 goppi `0.0.4`가 내보낸 `goppi-export`가 있는
  폴더에서 이렇게 실행하세요.

  ```sh
  npx -p @ntts9990/goppi@0.0.4 -- uvx eosa@0.0.4 audit-trajectory --exchange "$(pwd -P)/goppi-export" --json
  ```

- **함께 쓸 수 있는 goppi와 eosa:** 버전의 앞 두 자리(예: `0.0`)가 같아야 합니다. 셋째 자리는 달라도
  됩니다. 예를 들어 goppi `0.0.5`와 eosa `0.0.6`은 설치한 짝의 검사를 통과했습니다. 다만 `0.0.x`에서는
  앞 두 자리가 같아도 안 될 때가 있습니다. eosa `0.0.5`는 goppi `0.0.6`이 내보낸 파일 일부를 거부합니다.
- **짝을 찾으려면** [버전 표](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.ko.md#지원-프로필)의 한 줄을 그대로 쓰세요. 표에 없는 짝에서 eosa가 파일을 거부하면,
  진행 중인 검토를 끝내고 둘 다 최신 버전으로 설치한 뒤 저장된 실행을 다시 내보내세요.
- **업데이트하기 전에 [변경 기록](https://github.com/ntts9990/eosa/blob/main/CHANGELOG.md)을 읽으세요.**

이 내용은 `0.0.x`에만 해당합니다. `0.1.0`부터 어떻게 할지는 아직 정하지 않았습니다.

## 자주 묻는 질문

**이름은 무슨 뜻인가요?** *eosa*(어사, "EO-sa")는 조선의 암행어사에서 따왔습니다.
보고를 그대로 믿지 않고 직접 살피는 관리입니다.

**Goppi와는 어떤 관계인가요?** eosa는 goppi의 검사기입니다.
*goppi holds the reins. eosa audits the ride.*
Goppi는 평가 실행, 외부 패치의 로컬 수용, paired·trajectory 내보내기를 소유하고,
eosa는 완료된 로컬 내보내기를 읽어 그것이 무엇을 뒷받침하는지 설명합니다. eosa는 자체
작업 실행, 모델 호출, 선언된 모델·공급자 출처 인증, 병합 승인을 수행하지 않습니다. 두
패키지는 버전 번호를 따로 씁니다. 앞 두 자리는 같아야 하고 셋째 자리는 달라도 됩니다. 함께 쓸 수 있는
짝은 [버전과 호환성](#버전과-호환성)에 있습니다. eosa는 다른 생성
도구도 읽습니다. Goppi 인계에는 npm의 Goppi 0.0.6을 설치하세요
(`npm install -g @ntts9990/goppi@0.0.6`). paired 내보내기와 검증 명령이 들어 있습니다.
Node.js 24.x 또는 26.x가 필요합니다. 26.x에서는 26.15.1 이상을 쓰세요.

**eosa가 평가를 다시 실행하거나 생성 도구의 판정을 검증하나요?** 아니요. 완료된
파일을 읽을 뿐입니다. 원천 판정은 원천의 주장으로 남고, 콘텐츠 해시는 출처가 아니라
바이트의 동일성을 나타냅니다.

**어떤 플랫폼을 지원하나요?** Linux와 macOS의 CPython 3.12에서 테스트합니다.
CI는 Ubuntu 26.04(x64)와 macOS 26(arm64)에서 전체 검사를 돌리며, 파일 읽기에는
Unix/POSIX API를 사용합니다.

## 기여

재현 가능한 아티팩트, 구체적인 작업 흐름, 수정안을 환영합니다.
[이슈](https://github.com/ntts9990/eosa/issues)에 생성 도구 버전과 기대한 결과를 적고,
예제는 민감한 정보를 제거한 것만 공유하세요. 로컬 preflight와 PR 검사는
[CONTRIBUTING.md](https://github.com/ntts9990/eosa/blob/main/CONTRIBUTING.md)에 있고,
유지관리자 배포 절차는 [RELEASING.ko.md](https://github.com/ntts9990/eosa/blob/main/RELEASING.ko.md)를 따릅니다.

## 보안

취약점은 [SECURITY.md](https://github.com/ntts9990/eosa/blob/main/SECURITY.md)에 따라 비공개로 신고해 주세요.

## 라이선스

[Apache-2.0](https://github.com/ntts9990/eosa/blob/main/LICENSE). 적용한 정책 템플릿의 CC 라이선스는
[LICENSING.md](https://github.com/ntts9990/eosa/blob/main/LICENSING.md)에 기록되어 있습니다.
