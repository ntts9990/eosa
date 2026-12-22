# 통계 기법 자동 선택, 독립 실행, 종합 해석 보고서 설계

검토일: 2026-12-18. 상태: 설계 문서다. 이 문서는 제품 계약, CLI, 의존성을 바꾸지 않는다.
P0의 선택 단계는 `eosa statistics-select`로 구현한다. 계약 문서는 `docs/contract/STATISTICS_SELECTION_V1.md`다.
P0의 결과 원장과 종합 보고서는 `eosa statistics-ledger`로 구현한다. 계약 문서는 `docs/contract/STATISTICS_LEDGER_V1.md`다.
구현과 이 문서가 다르면 계약 문서를 따른다.
유지관리자 결정(2026-12-18): 0.1.0의 목표는 "어떤 에이전트의 결과든 받아 봉인된 판정기로 판정한다"이다.
관문은 `거부` 또는 `사람 확인 필요`만 내고 자동 승인은 하지 않는다.
기본 설치에 AI 공급자 의존(SDK, API 키, 직접 모델 호출)을 더하지 않는다(유지관리자 결정, 2026-12-18 재확인).

이 문서는 [Eosa 통계 범위 조사](STATISTICS_EOSA_SCOPE.ko.md)와 [공통 통계 정책 v1](../contract/STATISTICS_COMMON_POLICY_V1.md) 위에 놓인다.
이 문서가 인용하는 모의실험 수치는 [재현 스크립트](statistics-method-demos/README.md)로 다시 만들 수 있다. 이 문서는 Eosa가 맡을 세 단계를 다룬다.

1. 입력 자료의 형태와 분석 목적으로 기법을 고르는 규칙
2. 고른 기법을 서로 결과를 보지 않고 각각 돌리는 구조
3. 모든 결과를 함께 읽고 `거부` 또는 `사람 확인 필요`를 내는 종합 해석 보고서

앙상블(결과 결합과 판정자 결합)은 3단계 안에서 다룬다.

## 1. 왜 규칙이 먼저인가

기법이 늘면 잘못 적용할 길도 는다. 사례 40개로 6개 순서형 차원의 편상관 네트워크(EBICglasso)를 추정하면, 모의실험에서 Pearson 상관으로는 88%, polychoric 상관으로는 69%가 빈 그래프였다.
판정자 2명으로 판정자 분산을 추정하면 10–90% 범위가 0에서 참값의 2.2–2.8배까지 퍼졌다.
이런 결과도 숫자로 나오므로, 숫자가 나왔다는 사실만으로는 쓸 만한지 알 수 없다.
그래서 Eosa는 기법을 돌리기 전에 **그 기법을 고르지 않는 이유**를 먼저 판단하고 기록한다.

## 2. 입력 선언

선택 규칙은 결과 값을 보지 않는다. 결과를 본 뒤 기법을 고르면 원하는 결론이 나오는 기법을 고르게 된다.
규칙이 읽는 것은 아래의 형태 정보뿐이다. 이 정보는 Goppi 계획이나 외부 생산자 파일에서 결과 값 없이 계산할 수 있다.

입력 계약은 `statistics_selection_input.v1`이다. 모든 단계의 객체는 닫혀 있고, 모르는 필드는 거부한다.

| 필드 | 하위 키 | 값 | 예 |
| --- | --- | --- | --- |
| `goals` | — | 아래 목적 중 하나 이상. 중복은 거부한다 | `["compare_versions"]` |
| `measurement` | `kind`, `levels` | `kind`는 `binary`, `ordinal`, `continuous`, `cost_time`. `levels`는 `ordinal`일 때 2–100, 그 밖에는 `null` | 결정적 검증기는 `binary` |
| `structure` | `arms`, `pairing`, `unit_of_analysis`, `independent_units`, `planned_inventory` | 팔 수(1–64), `paired_by_case` 또는 `unpaired`, `case`(사례마다 반복 0) 또는 `repeat`, 독립 선언, 계획 사례 목록이 있는지 | Goppi 짝 비교는 2, `paired_by_case`, `case` |
| `counts` | `planned_cases`, `complete_cases`, `unavailable_slots`, `runs`, `judges`, `dimensions`, `agent_configs` | 정수. 완전 사례는 모든 팔이 관측된 사례다. `agent_configs`는 같은 사례를 푼 서로 다른 구성 수다 | 12, 11, 2, 3, 1, 1, 2 |

결과 값을 담는 키(`cases`, `rows`, `outcome`, `value`, `score`, `effect`, `interval`, `p_value` 등)가 어느 깊이에든 있으면
Eosa는 스키마 검사 전에 `RESULT_VALUES_NOT_ALLOWED`로 입력을 거부한다.
사람 label(수, 뽑기 방법, 판정기 봉인 시각), 공변량(이름, 측정 시점, 등록 여부), 결측 사유는 v1에 없다.
이 필드는 이를 쓰는 P1 기법과 함께 다음 버전에서 더한다.

분석 목적은 다음 여덟 가지다.
`compare_versions`(두 버전 비교), `violation_rate`(드문 위반 비율), `judge_reliability`(판정자·반복 신뢰도), `dimension_structure`(지표 구조와 중복),
`case_difficulty`(사례 난이도), `adjusted_effect`(공변량 보정 효과), `judge_validity`(사람 label 대비 판정기 타당성),
`review_routing`(사람 확인으로 보낼 문턱).

## 3. 자동 기법 선택 규칙

### 결정 순서

```text
목적(`goals`의 항목) 하나마다
  ├─ 등록된 기법이 있는가? ──아니오→ NO_REGISTERED_METHOD
  ├─ 측정 유형이 기법과 맞는가? ──아니오→ MEASUREMENT_TYPE_MISMATCH
  ├─ 설계(팔 수와 짝)가 기법과 맞는가? ──아니오→ DESIGN_MISMATCH
  ├─ 계획된 사례 목록이 있는가? ──아니오→ NO_PLANNED_INVENTORY (결측 경계와 분모를 만들 수 없음)
  ├─ 분석 단위가 사례인가? ──아니오→ UNIT_OF_ANALYSIS_MISMATCH (반복을 사례로 세지 않음)
  ├─ 단위가 독립이라고 선언했는가? ──아니오→ NOT_INDEPENDENT_UNITS
  ├─ 크기 조건을 넘는가? ──아니오→ INSUFFICIENT_<축>
  ├─ 기법별 전제(아래 표)가 맞는가? ──아니오→ 해당 거부 코드
  └─ 모두 예 → 선택. 실행 뒤 안정성 조건을 못 넘으면 결과를 "보고 불가"로 표시
```

거부는 실패가 아니다. 거부한 기법과 이유는 보고서에 그대로 남는다. 기법이 하나도 남지 않으면 결론은 `사람 확인 필요`다.
P0 구현은 실패한 검사를 하나만 적지 않고, 기법마다 실패한 검사를 표 순서대로 모두 적는다.

### P0 결정 표

P0 결정 표 `eosa.statistics_decision_table.v1`은 Eosa에 이미 있는 기법 세 개만 등록한다. 결과에는 표의 digest가 들어간다.

| 규칙 | 목적 | 명령 | 검사 |
| --- | --- | --- | --- |
| `compare_versions.paired_common.v1` | `compare_versions` | `statistics-paired`(사례 평균 차이, 백분위 부트스트랩 구간, 부호 반전 검정) | `binary`, 짝지은 팔 2개, 계획 사례 목록, 사례 단위, 독립 선언, 완전 짝 2개 이상 |
| `compare_versions.missingness_bounds.v1` | `compare_versions` | `statistics-bounds`(결측 식별 경계) | `binary`, 짝지은 팔 2개, 계획 사례 목록, 사례 단위 |
| `violation_rate.rare_upper.v1` | `violation_rate` | `statistics-rare`(정확 단측 상한) | `binary`, 짝지은 팔 2개, 계획 사례 목록, 사례 단위, 독립 선언 |

`statistics-rare`는 다른 두 명령과 같은 짝 입력을 읽는다. 그래서 짝지은 팔 2개가 필요하다.
나머지 목적은 `NO_REGISTERED_METHOD`로 거부한다.

### 후속 결정 표(제안)

아래 표는 후속 단계의 제안이다. P0에는 등록하지 않는다.
크기 조건 중 "제안"은 모의실험에서 나온 값이고, 채택 전에 실제 자료로 다시 정한다.
`multi_arm(m≥3)`은 `structure.arms`가 3 이상인 설계, `runs`와 `judges`는 `counts`의 같은 이름 필드를 뜻한다.

| 목적 | 측정·구조 | 후보 기법 | 크기 조건 | 전제 | 거부 코드 |
| --- | --- | --- | --- | --- | --- |
| `compare_versions` | `binary`, 짝지은 팔 2개 | 방향성 McNemar, Tango 비열등성(P0 등록 기법에 더함) | 정책의 `minimum_pairs` | 계획 사례 목록, 반복 0 | `INSUFFICIENT_PAIRS`, `NO_PLANNED_INVENTORY` |
| `compare_versions` | `ordinal`·`continuous`, 짝지은 팔 2개 | 사례 차이의 부호 반전 검정, 사례 부트스트랩 | 완전 짝 12개 이상(짝 n개의 부호 반전 검정이 낼 수 있는 가장 작은 단측 p는 2^-n이다. 12개면 약 0.00024로, 보정한 유의수준보다 작을 수 있다) | 판정자가 여럿이면 사례별로 먼저 평균 | `INSUFFICIENT_PAIRS` |
| `compare_versions` | `multi_arm(m≥3)` 또는 언어·범주 층 | 혼합효과 로지스틱(사례 무작위 효과) | 사례 40개 이상(제안), 모든 사례가 모든 팔에 있음 | 모형식을 계획에 등록 | `INSUFFICIENT_CASES`, `UNBALANCED_DESIGN` |
| `adjusted_effect` | 모든 측정, 사전 공변량 | 회귀 보정(ANCOVA, 처치×공변량 교호작용 포함), CUPED | 사례 40개 이상(제안) | 공변량을 결과 전 등록, 처치 전 측정 | `COVARIATE_NOT_PREDECLARED`, `COVARIATE_POST_TREATMENT` |
| `judge_reliability` | `runs ≥ 2` | 사례×반복 G-이론(균형 분산분석) | 사례 12개 이상, 반복 2회 이상 | 균형 설계 | `INSUFFICIENT_RUNS`, `UNBALANCED_DESIGN` |
| `judge_reliability` | `judges = 2` | Gwet AC1·AC2(Eosa에 아직 구현 없음. [범위 조사](STATISTICS_EOSA_SCOPE.ko.md)의 후보) | 사례 2개 이상 | 원점수, 범주, 가중치 | `JUDGE_FACET_UNDERIDENTIFIED`(G-이론 판정자 분산은 고르지 않음) |
| `judge_reliability` | `judges ≥ 3` | 판정자 축 G-이론, AC1·AC2 | 판정자 3명 이상(바람직 5명), 사례 40개 이상(제안) | 판정자 ID·버전 | `INSUFFICIENT_JUDGES` |
| `dimension_structure` | `ordinal`·`continuous`, `dimensions ≥ 5` | EBICglasso(순서형이면 polychoric), 사례 제거 부트스트랩, EGA | 완전 사례 200개 이상(제안) | 실행 뒤 CS 계수 0.5 이상일 때만 간선 보고 | `INSUFFICIENT_CASES_FOR_NETWORK`, 실행 뒤 `NETWORK_UNSTABLE` |
| `dimension_structure` | 위 조건 미달 | 상관 행렬과 구간(기술 통계) | 사례 3개 이상 | 없음 | — |
| `case_difficulty` | `agent_configs`가 수백 | IRT 2PL, DIF | 서로 다른 구성 수백 개 | 같은 구성의 반복은 응답자가 아님 | `INSUFFICIENT_RESPONDENTS_FOR_IRT` |
| `case_difficulty` | 위 조건 미달 | 사례별 통과율과 구간(기술 통계) | 반복 2회 이상 | 없음 | — |
| `judge_validity` | LLM 판정 + 사람 label | 예측 기반 추론(PPI), 사람 대비 일치도·혼동 행렬 | label 50개 이상(제안). 모의실험에서 n=50일 때 PPI 90% 구간의 포함률은 0.878로 명목 0.90보다 조금 낮았고, n=100에서 0.910이었다 | 무작위 뽑기와 시드 기록, label 전에 판정기 봉인 | `LABELS_NOT_RANDOM`, `JUDGE_NOT_SEALED_BEFORE_LABELS` |
| `review_routing` | 판정기 점수 + 사람 label | 위험 통제 문턱(Learn then Test, conformal risk control) | 보정 label 100개 이상(제안) | 보정 자료와 대상의 교환가능성 | `INSUFFICIENT_CALIBRATION`, `CALIBRATION_SHIFT` |
| 모든 목적 | 관찰 로그(무작위·짝 배정 없음) | DAG 보정 집합, 미측정 교란 민감도 | 기법별 | DAG를 계획에 등록 | `NO_DECLARED_DAG` |
| 모든 목적 | — | 인과 구조 탐색 | — | 자동 선택하지 않음 | `EXPLORATORY_ONLY` |

## 4. 독립 실행

### 분석 계획 등록

평가 전에 분석 계획을 등록한다. Goppi 실행이라면 Goppi 계획을 봉인할 때 함께 봉인하고, 외부 생산자 파일이라면 Eosa 입력과 함께 해시를 고정한다.
계획에는 다음이 들어간다. P0는 입력 선언(`statistics_selection_input.v1`)과 판단 기준(`statistics_synthesis_policy.v1`: 해로움 기준과 위반 한도)만 계약으로 만든다.
검정군, 주 명세, 멀티버스 선택지, 결합 규칙은 후속 단계에서 더한다.

- 목적과 입력 선언(2절)
- 선택 규칙의 버전과 그 결과: 고른 기법, 거부한 기법과 거부 코드
- 기법마다 기법 ID와 버전, 읽을 입력 보기(어떤 열과 행), 시드, 유의수준·한계값, 속한 검정군
- 주 명세 하나와 멀티버스 선택지 목록
- 결합 규칙과 가중치(5절). 결과를 본 뒤 바꾸지 않는다

### 실행 규칙

- 기법은 각자의 명령으로 따로 실행하고 읽기 전용 입력만 받는다. 다른 기법의 출력은 받지 않는다.
- 결과 원장(`statistics_ledger.v1`)은 고른 기법마다 항목 하나를 둔다. 항목에는 규칙, 기법 ID(버전 포함), 결과 계약, 입력 해시, 정책 해시, 무작위성 종류와 시드, 결과 파일 해시, 결과 digest, 결과 원문이 들어간다.
- P0 기법은 시드를 쓰지 않는다. `statistics-paired`는 정책 파일의 재표집 인덱스를 쓰고, 나머지 둘은 결정적이다. 그래서 시드는 `null`이다.
- 실행 환경(패키지 버전)은 P0 원장에 없다. 결과 파일만으로는 그 결과를 만든 버전을 알 수 없기 때문이다.
- 원장은 결과의 입력 해시가 모두 같은지, 단계와 분할이 같은지, 선언한 사례 수와 결과의 사례 수가 같은지 검사한다. 다르면 원장을 만들지 않는다.
- 종합 단계는 원장에 적힌 결과만 읽는다. 읽기 전에 선택을 다시 계산하고 결과 digest를 다시 확인한다.
- 결과를 받지 못한 기법은 원장에 `not_measured`와 `result_not_supplied`로 남는다. 다른 기법의 결과로 메우지 않는다.
- R 검산이 필요하면 지금처럼 선택형 검산 경로에서 같은 입력과 같은 재표집 인덱스로 돌린다. 제품 실행 경로에는 R을 넣지 않는다.

### 멀티버스

미리 정한 분석 선택지를 모두 돌려 결과가 선택에 얼마나 흔들리는지 보인다.
Goppi·Eosa에서 의미 있는 선택지는 결측 처리(완전 사례, 최악, 최선), 반복 0 대 반복 평균, 분할(`held_in`, `held_out`),
기반 시설 실패를 결측으로 볼지 여부, 순서형 점수의 이진화 문턱이다.
멀티버스는 기술 결과다. 가장 좋아 보이는 명세를 고르는 데 쓰지 않는다. 주 명세는 계획에서 정한다.

## 5. 종합 해석 보고서

보고서는 결정적 규칙과 고정 틀로 만든 JSON 결과 계약이다. 같은 원장과 같은 기준(`statistics_synthesis_policy.v1`) 바이트이면 같은 바이트의 보고서가 나온다.
서술형 보고서는 호출한 에이전트가 쓴다는 [저장소 원칙](../../AGENTS.md)과 같다.
LLM 서술이 필요하면 사용자가 가진 에이전트가 보고서 JSON을 읽고 쓰는 선택 단계로 둔다. 그 서술은 결론 필드를 바꾸지 못하고, 보고서에 "비권위 서술"로 따로 붙는다.

### 구성

P0 보고서 계약은 `statistics_synthesis.v1`이다. P0 보고서에는 1, 2, 3, 4번 항목의 일부가 있다. 5–9번은 후속 단계에서 더한다.
9번의 다음 행동은 P0에서 보고서가 아니라 선택 결과(`statistics_selection.v1`의 `next_actions`)에 있다.
P0의 세 기법은 서로 다른 추정 대상을 잰다. 그래서 P0 보고서는 일치·불일치를 비교하지 않고 검정값을 결합하지 않는다.

1. **결론:** `reject` 또는 `needs_human_review`와 사유 코드. `approve`는 없다.
2. **입력과 계획:** 입력 해시, 계획 해시, 선택 규칙 버전, 원장 해시
3. **기법별 결과 표:** 기법, 추정 대상, 효과 크기와 구간, 검정값 또는 e-value, 전제 확인, 주장할 수 없는 것
4. **거부한 기법:** 기법과 거부 코드
5. **일치·불일치:** 같은 추정 대상을 잰 기법끼리 방향과 구간을 비교한다. 서로 다른 대상을 잰 기법은 비교하지 않는다
6. **다중 비교:** 계획한 검정군마다 Holm 보정. 군의 크기는 계획에서 고정하고, 거부되거나 실패한 검정은 p=1로 센다
7. **결합:** 아래 앙상블 규칙에 맞는 경우만
8. **멀티버스 요약:** 선택지별 결과와 주 명세의 위치
9. **다음 확인 작업:** 거부 코드와 전제 실패에서 나온 다음 행동

### 결론 규칙

- `reject`: 계획에 등록한 기준이 전제를 모두 만족한 기법에서 성립하고, "견고성 필요"로 표시한 멀티버스 선택지 모두에서도 성립할 때.
  P0 기준은 두 가지다. 첫째, 짝 개수로 계산한 판단 구간의 상한이 `-harm_margin` 아래일 때(`HARM_PAIRED_DIFFERENCE_BELOW_MARGIN`). 부트스트랩 구간은 판단에 쓰지 않는다. 규칙은 [원장 계약](../contract/STATISTICS_LEDGER_V1.md#paired-decision-interval)에 있다.
  둘째, 후보 판에서 관측한 위반 수가 `max_violations`를 넘을 때(`VIOLATIONS_ABOVE_LIMIT`). 이것은 한도를 넘은 것이며 "해로움"이라고 부르지 않는다. 결측은 위반을 늘리기만 하므로 이 판단은 결측에 흔들리지 않는다.
  결측이 있으면 짝 결과가 `not_measured`이므로 첫째 기준은 성립하지 않는다.
- 나머지는 모두 `needs_human_review`다. 사유 코드는 다음 중 하나 이상이다.
  - `NO_METHOD_SELECTED`: 고를 기법이 없음
  - `PRECONDITION_FAILED`: 필요한 기법이 선택에서 거부됐거나, 결과가 선언되지 않은 전제를 적음
  - `METHOD_NOT_MEASURED`: 필요한 기법의 결과가 없거나 `not_measured`임
  - `INTERVAL_CROSSES_MARGIN`: 구간이 판정 한계를 걸침
  - `INSUFFICIENT_INDEPENDENT_UNITS`: 독립 단위가 적어 두 판단 중 하나 이상에 이를 수 없음
  - `VIOLATION_ARM_NOT_CANDIDATE`: 위반 건수가 후보 판의 것이 아님
  - `MISSINGNESS_CAN_FLIP`: 결측 최악·최선 경계가 결론을 뒤집을 수 있음
  - `NO_CRITERION_REGISTERED`: 목적에 등록한 기준이 없음
  - `HUMAN_DECISION_REQUIRED`: 모든 결과가 일관되게 좋아도 승인은 사람이 한다. `needs_human_review`에는 항상 들어간다
  - 후속 단계 코드: `METHODS_DISAGREE`(같은 추정 대상에서 방향이 다름), `MULTIVERSE_UNSTABLE`(멀티버스 선택지에 따라 결론이 바뀜)
- 입력 무결성 오류는 보고서를 만들지 않고 지금처럼 오류로 끝낸다.

### 앙상블: 결과 결합

| 상황 | 방법 | 쓰는 조건 | 쓰지 않는 경우 |
| --- | --- | --- | --- |
| 같은 귀무가설, 같은 사례를 공유한 검정 여러 개 | Cauchy 결합([Liu·Xie 2020](https://doi.org/10.1080/01621459.2018.1554485)) 또는 Bonferroni | 결합할 검정과 규칙을 계획에 등록. Cauchy 결합은 근사다. 모의실험에서 상관 0.5와 0.9일 때 명목 5%가 5.8%와 5.3%였다. 정확한 상한이 필요하면 Bonferroni를 쓴다 | Fisher·Stouffer는 독립을 가정한다. 모의실험에서 상관 0.9일 때 명목 5%가 15.4%·22.2%가 됐다 |
| 같은 대상, 독립된 단계·언어·배치 | 메타분석식 통합(고정효과, 묶음이 많으면 무작위효과) | 사례가 겹치지 않음 | 같은 사례를 공유한 단계 |
| 순차 배치의 e-value | 독립 순차 배치는 곱, 임의 의존은 평균([Vovk·Wang 2021](https://doi.org/10.1214/20-AOS2020)) | 기존 e-process와 같은 귀무가설 | p값을 e-value로 바꾸면 검정력이 크게 준다(모의실험 3–4%) |
| 서로 다른 질문에 답한 기법 | 결합하지 않음 | — | 비교 효과, 판정자 신뢰도, 차원 구조를 하나의 점수로 평균하지 않는다 |
| 같은 결과를 예측하는 후보 모형 | 베이즈 모형 평균([Hoeting 외 1999](https://doi.org/10.1214/ss/1009212519)), 스태킹([Yao 외 2018](https://doi.org/10.1214/17-BA1091)) | 예측 분포를 합칠 때만 | 판정 결론의 가중치로 쓰지 않는다. 지금 Eosa에는 해당 경우가 없다 |

### 앙상블: 판정자 결합

| 방법 | 쓰는 조건 | 주장할 수 없는 것 |
| --- | --- | --- |
| 다수결 | 판정자 3명 이상, 이진 또는 범주 판정 | 판정자 오류가 상관되면 이득이 사라진다. 정확도 0.80 판정자 5명의 다수결은 오류 독립이면 0.944, 오류 상관 0.82이면 0.791이었다(모의실험) |
| 가중 평균 | 가중치를 판정 대상과 분리된 보정 label에서 계획 전에 정함 | 가중치는 보정 자료의 분포에서만 의미가 있다 |
| 잠재 클래스(Dawid–Skene, [Dawid·Skene 1979](https://doi.org/10.2307/2346806)) | 사례마다 판정자 3명 이상, 사례 수백 개, 조건부 독립을 사람 label로 먼저 점검 | 모든 판정자가 같은 방향으로 틀리면 그 오류를 정답으로 배운다 |

판정자 앙상블을 쓰기 전에 사람 label이 있는 사례에서 **판정자 오류 상관**을 먼저 보고한다([Kuncheva·Whitaker 2003](https://doi.org/10.1023/A:1022859003006)).
상관이 높으면 판정자를 늘려도 신뢰도가 오르지 않는다고 적는다. 서로 다른 모델 계열을 섞는 패널은 이 상관을 낮추려는 시도다([Verga 외 2024](https://arxiv.org/abs/2404.18796)).

### 독립 실행과 앙상블이 부딪히지 않게

- 가중치, 결합 규칙, 검정군, 견고성 필요 선택지는 결과를 보기 전에 계획에 넣는다.
- 가중치를 자료로 정해야 하면 판정 대상과 겹치지 않는 보정 자료로 정하고, 그 자료의 해시를 계획에 넣는다.
- 결합은 원장에 봉인된 결과만 읽는다. 결합 결과는 원래 결과를 대신하지 않고 옆에 붙는다.

## 6. 앱 역할

| 단계 | Goppi | Eosa | 사용자 에이전트(선택) |
| --- | --- | --- | --- |
| 자료 수집 | 봉인 계획 안에서 판정자 ID·버전, 차원별 점수, 사례 메타데이터, 이전 기준선 연결, 사람 label 뽑기 기록을 모은다 | 외부 생산자 파일에서 같은 형태 정보를 읽는다 | — |
| 분석 계획 등록 | Goppi 계획과 함께 봉인 | 외부 입력이면 입력 해시와 함께 고정 | — |
| 기법 선택 | — | 결정 표 실행, 거부 코드 기록 | — |
| 독립 실행 | — | 기법별 별도 프로세스, 결과 원장 | — |
| 종합 보고서 | 기존 관문은 그대로 | 결정적 보고서와 결론(`reject`/`needs_human_review`) | 보고서 JSON을 읽고 비권위 서술 작성 |
| 검산 | R 기준 fixture(선택형) | R 기준 fixture(선택형) | — |

Eosa의 새 계산은 기존처럼 SciPy와 표준 라이브러리로 시작한다. G-이론의 균형 설계는 분산분석 기대평균제곱으로 계산할 수 있어 새 의존성이 필요 없다.
네트워크, 혼합효과, 위험 통제처럼 새 패키지가 필요한 기법은 선택형 추가 설치로 두고, 기본 설치에 넣을지는 기법마다 따로 정한다.

## 7. 단계

| 단계 | 내용 | 필요한 입력 |
| --- | --- | --- |
| P0(구현) | 입력 선언과 결정 표(기존 기법만), 결과 원장, 종합 보고서 틀과 결론 규칙 | 입력 선언, 기존 통계 명령의 결과, 판단 기준 |
| 다음(아직 구현 안 됨) | 사례×반복 G-이론과 Holm 검정군을 결정 표와 원장에 연결, 좁은 멀티버스 표. main에는 G-이론과 Holm의 순수 함수만 있고 명령과 계약은 없다 | Goppi 반복 자료(있음), 분석 계획의 검정군·멀티버스 필드(새로) |
| P1 | PPI, 위험 통제 문턱, 판정자 축 G-이론과 판정자 앙상블, 차원 네트워크, 사전 등록 공변량 보정, 결과 결합 | 무작위 사람 label, 판정자별 원점수, 차원 점수, 사례 메타데이터 |
| P2 | IRT·DIF, CFA·불변성, 관찰 로그의 인과 보정 | 서로 다른 에이전트 구성 수백 개, 집단당 수백 사례, 관찰 로그와 DAG |

## 8. 미확인

- 크기 조건의 "제안" 값은 모의 자료에서 나왔다. 실제 판정자 오류 상관과 반복 분산을 재면 다시 정한다.
- 결론 규칙의 "견고성 필요" 선택지를 무엇으로 둘지는 기법별로 정해야 한다.
- 비권위 서술이 결론과 어긋날 때의 표시 방법은 설계하지 않았다.
- 모의실험의 재현 스크립트는 [statistics-method-demos](statistics-method-demos/README.md)에 있다. 이 스크립트는 제품 실행 경로가 아니고, 실행 결과는 고정 fixture로 쓰지 않는다.
- 판단 기준이 결과보다 먼저 등록됐는지는 Eosa가 증명하지 못한다. 보고서는 이 한계를 `criteria_registration_time_not_verified`로 적는다.
