# Eosa 통계 적용 범위 조사

유지관리자 결정(2026-12-15): 이 문서는 공통 통계 명세를 확정하기 전의 조사 결과다. 이 문서는 제품 계약을 바꾸지 않는다.

## 확인한 기준

원격 `main`은 `f702dad0220aec7eb2e5c0cc6ea7a3172fd4a966`이다. Eosa 0.0.4 후보 `verify/eosa-004-integrate`는 `1051bfc87ed176a815d07f12670f89d0d777af18`이다. 두 참조의 병합 기준은 원격 `main`이다. 후보는 Goppi 고정 자료와 패키지 버전을 바꾼다. 후보는 `paired_binary` 구현과 해당 계약을 바꾸지 않는다.

현행 설치 CLI의 `pair-binary`는 `paired_binary_input.v1`과 `paired_binary_policy.v1`을 받는다. `review-pair`는 여기에 `paired_review_context.v1`을 더 받는다. 두 명령은 Goppi 집계 결과에서 대응 사례를 만들지 않는다. 명시한 사례 목록, 계획 슬롯, 사례별 결과가 필요하다.

`pair-binary`의 사례 단위는 기본 반복 0의 대응 사례다. 효과크기는 `candidate - baseline`의 평균이다. 구간은 사례 단위 재표집 평균의 양측 선형 백분위 구간이다. 검정은 차이의 절댓값 합을 쓰는 양측 부호 반전 검정이다. 표본이 12개 이하면 모든 부호 조합을 검사한다. 더 많으면 Python `random.Random(seed)`로 표본을 뽑는다. 극단값과 같은 통계량은 검정 꼬리에 포함한다. 몬테카를로 검정값은 `(극단값 수 + 1) / (반복 수 + 1)`이다.

완전한 기본 대응 사례가 하나라도 없으면 현행 추정 상태는 `not_measured`다. 기본 사례가 2개 미만이어도 같다. 정책의 `independent_units`, `sign_flip_invariance`, `fixed_sample` 중 하나가 `false`여도 같다. 추가 반복은 기본 표본 수에 넣지 않는다. `outcome: 0`은 관측값이다. `abstained`, `infra`, `verifier`, `not_started`, `unknown`은 누락 사유다. 중복된 `(case_id, arm, repeat)`는 입력 오류다. 결과는 승인이나 병합 권한을 주지 않는다.

## Goppi 교환의 입력 경계

설치 경로는 `goppi run export-paired` 다음 `eosa audit-trajectory`다. Eosa는 완전한 `paired/` 및 `trajectory/` 묶음을 요구한다. Eosa는 파일 크기, 해시, manifest 연결, 고정 스냅샷을 검사한다. Eosa는 선택한 Goppi 실행 파일로 `run verify-paired`를 호출한다. 검증기 보고와 같은 바이트를 해석한다. 이 절차는 원천 인증이나 평가 진실성을 독립적으로 증명하지 않는다.

`execution.v2`의 평가 완료 단계에는 계획 사례 수와 인증된 반복 수가 있다. 각 `row.v2`에는 사례 ID, 팔, 반복 번호, 계획 여부, 기본 추론 여부와 결과 상태가 있다. Eosa는 대응 팔과 단계별 행 수를 검사한다. Eosa는 반복마다 사례 ID 집합이 같고 계획 사례 수와 일치하는지도 검사한다. 검사가 성공한 평가 완료 단계에서만 행으로 사례 목록과 계획 슬롯을 만들 수 있다. 닫힌 단계와 실행하지 않은 단계에는 계획 사례 ID가 없다. 이 단계의 계획 건수로 슬롯을 만들 수 없다.

`audit-trajectory`의 현재 JSON은 원본 행 전체를 내보내지 않는다. JSON 보고서만으로 새 `pair-binary` 입력을 복원할 수 없다. 연결 기능은 동일한 고정 캡처와 검증 결과를 내부에서 재사용해야 한다. 원본 `result.status`가 `observed`이고 `value_kind`가 `binary`인 행만 이진 관측값이 될 수 있다. `endpoint_failure`와 `missing`은 관측 0이 아니다. 결과의 긍정 의미는 별도 선언이 필요하다. 단계, 분할, 반복을 섞지 않는다.

### 설치본 교환 검산

Goppi 후보 소스는 `c7041d5eb220ea3d797236c66efd76fbd28f2e4c`이다. 해당 소스의 tarball SHA-256은 `1b0bbf02e59c83fcdd310f7f16c2ca2687346d35ae98eaacae75b3e5e5a338fa`이다. tarball의 표시 버전은 0.0.3이다. Node 26.14.0으로 tarball을 임시 경로에 설치했다. Eosa 후보 `1051bfc`의 archive에서 0.0.4 wheel을 빌드해 별도 임시 경로에 설치했다. 두 설치본으로 `audit-trajectory`를 실행했다. 검증기 보고는 수락됐고 캡처 후 바이트는 불변이었다. 교환 원본 7개 파일의 해시도 명령 전후 같았다.

설치 CLI는 `goppi_trajectory_review.v4`를 출력했다. CLI는 `human_review: required`와 `merge_authorized: false`를 출력했다. 세 단계의 계획 사례 수는 각각 12다. 각 단계에는 기본 대응 쌍 12개와 행 24개가 있다. `same_batch`와 `held_in`은 `explore` 분할이다. `held_out`은 `confirm` 분할이며 원천 분류가 `indeterminate`다. 세 단계의 판정은 모두 `digest_only`다. CLI의 `capture_counts.unsupported`는 trajectory 캡처 상태다. 이 값은 이진 결과의 결측 건수가 아니다.

검증된 `comparisons`와 원본 행을 별도로 집계했다. 행 72개 중 관측 false는 35개다. 관측 true도 35개다. `verifier_infra` 결측은 2개다. 두 결측은 `held_out`의 같은 사례에서 양팔에 발생했다. 완전한 기본 대응 쌍은 단계 순서대로 12/12, 12/12, 11/12다. CLI의 원천 고유 사례 ID 수는 24다. 단계 세 개의 기본 쌍 36개를 독립 사례 36개로 합치지 않는다. CLI는 이진 결과의 35/35/2 총계를 직접 출력하지 않는다. 검증된 행의 별도 집계와 CLI 출력 필드를 구별해야 한다.

## 기법별 적용 조건

| 기법 | 현행 입력으로 가능한 범위 | 추가 조건 또는 후속 범위 |
| --- | --- | --- |
| 누락 최악·최선 경계 | 명시한 기본 대응 사례와 양팔 계획 슬롯이 있으면 산술 경계를 계산할 수 있다. 관측한 팔의 값은 유지한다. | 두 목록이 없으면 분모와 누락을 추정하지 않는다. 공통 출력 계약과 판정 의미가 먼저 필요하다. |
| 드문 위반의 정확한 단측 상한 | 명시한 독립 기회와 이진 사건 극성이 있으면 계산할 수 있다. | 현행 `positive_means`는 자유 문장이다. `1=위반`을 보장하는 형식 필드가 필요하다. 결측의 처리와 계획 분모를 명시해야 한다. |
| 채점자 AC1·가중 AC2 | 현행 대응 팔은 채점자 행렬이 아니다. | 사례별 채점자 ID, 원점수, 전체 범주, 순서, 가중치, 결측 규칙이 필요하다. |
| 확률 보정 | 기존 순수 `brier`와 `ece`를 재사용할 수 있다. | 현행 Goppi 이진 결과에는 사건 전 확률 예측이 없다. 예측 시각, 라벨, 분할, 최소 빈 수가 필요하다. |
| Holm | 명시된 검정값 목록이 있으면 산술 조정이 가능하다. | 같은 검정군, 전체 가설 수, 누락 검정값, 판정 문턱을 사전에 선언해야 한다. 현행 단일 대응쌍 검정만으로 군을 만들지 않는다. |
| 중간 분석 | 현행 `fixed_sample` 정책은 고정 표본을 요구한다. | 계획한 확인 시점, 정보 비율, 오류 예산, 지출 함수, 중단 규칙과 누적 자료가 필요하다. |
| 수시 확인 | 기존 `measurement.eprocess`는 순서가 있는 이진 관측을 처리한다. | 원천 순서, 단순 영가설, 사전분포, 예산, 중단 기준을 선언해야 한다. 다른 패키지의 기본 e-value와 같다고 볼 수 없다. |
| McNemar·Tango·비열등성 | 기본 전이 건수는 `zero_to_one`과 `one_to_zero`를 보존한다. | 검정 방향, 비열등성 한계, 정확 검정 규칙과 판정 문턱의 공통 명세가 필요하다. 기존 부호 반전 검정은 같은 검정이 아니다. |
| 사례 단위 부트스트랩 | `pair-binary`가 이미 사례 차이의 재표집 구간을 계산한다. | 교차 언어 검산에는 같은 재표집 인덱스나 같은 생성 알고리즘이 필요하다. Python RNG 시드만 공유하면 부족하다. |
| 독립 사례 수 산정 | 기본 대응 사례 수를 세고 추가 반복을 분리한다. | 목표 효과, 검정력, 오류율, 상관 구조와 모집 계획이 필요하다. 관측 반복 수는 독립 사례 수가 아니다. |
| 계층모형 | 현행 요약·대응 입력만으로 적합할 수 없다. | 계층 ID, 반복 구조, 모형 식, 사전분포 또는 적합 기준과 수렴 진단이 필요하다. |
| 첫 성공까지 시간 | 현행 대응 입력에는 시간과 검열 정보가 없다. | 사례별 시작점, 시각, 사건, 검열, 관찰 종료와 순서가 필요하다. |

누락 경계의 분모 `N`은 선택한 단계의 계획된 기본 대응 사례 수다. 양팔이 관측되면 사례 차이 범위는 `[c-b,c-b]`다. 기준안만 누락이면 `[c-1,c]`이다. 후보안만 누락이면 `[-b,1-b]`이다. 두 팔이 누락이면 `[-1,1]`이다. 각 끝값의 합을 `N`으로 나눈다. 이 경계는 현행 `not_measured` 추정을 측정됨으로 바꾸지 않는다.

드문 위반의 상한에는 계획한 독립 기회 `N`과 관측 위반 `k`가 필요하다. 완전 관측이면 `k/N`의 단측 Clopper-Pearson 상한을 계산한다. 누락이 `m`개면 `k+m`을 위반으로 놓은 민감도 상한을 별도로 계산할 수 있다. 관측 수만 분모로 쓰면 계획 모집단의 상한이 아니다. `k=0`일 때 신뢰수준 `1-alpha`의 상한은 `1-alpha^(1/N)`이다. `N=0`이면 상한은 정의하지 않는다.

## 라이브러리 검토와 설치 영향

| 선택 | 확인한 버전·라이선스 | Eosa 설치 영향과 용도 |
| --- | --- | --- |
| [SciPy](https://pypi.org/project/scipy/) | 1.18.1, BSD, Python 3.12 이상 | Eosa 실행 의존성으로 고정했다. `numpy>=2.0.0,<2.8`을 설치한다. Python 3.12 macOS arm64 휠은 약 20.5 MB 또는 28.7 MB다. Linux x86-64 휠은 약 35.3 MB다. [`binomtest`](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binomtest.html)의 단측 대립가설과 [`proportion_ci(method="exact")`](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats._result_classes.BinomTestResult.proportion_ci.html)의 상한을 사용한다. |
| [NumPy](https://pypi.org/project/numpy/2.5.5/) | 잠금 파일에서 2.5.5, BSD-3-Clause 등 | SciPy의 전이 의존성이다. 현재 macOS arm64 Python 3.12 휠은 약 5.5 MB다. |
| [scipy-stubs](https://pypi.org/project/scipy-stubs/1.18.1.1/) | 1.18.1.1, BSD-3-Clause | 엄격한 Pyright 검사를 위해 개발 의존성으로 고정했다. 실행 wheel에는 넣지 않는다. |
| [statsmodels](https://pypi.org/project/statsmodels/) | 0.15.0, BSD-3-Clause, Python 3.10 이상 | 현재 필요한 정확 이항 상한은 SciPy로 계산할 수 있다. 이 후보를 추가하면 또 다른 수치 패키지와 의존성을 설치한다. 현행 경로에는 추가하지 않는다. |
| [R `irrCAC`](https://cran.r-project.org/package=irrCAC) | 1.4, GPL 2 이상 | AC1·AC2의 R 검산 후보다. R 실행과 여러 R 패키지가 필요하다. 현행 Eosa 입력에는 채점자 행렬이 없다. |
| [R `attrition`](https://cran.r-project.org/package=attrition) | 1.0.0, GPL-3 | 누락 경계의 개념 참고 자료다. 대응 쌍에서 관측값을 보존하는 위 산술 경계와 같은 계약으로 쓰지 않는다. |
| [R `probably`](https://cran.r-project.org/package=probably) | 1.2.0, MIT | 확률 보정의 검산 후보다. Eosa의 현행 순수 Brier/ECE 함수를 먼저 재사용한다. |
| [R `gsDesign`](https://cran.r-project.org/package=gsDesign) | 3.11.0, GPL 3 이상 | 중간 분석 설계의 후속 후보다. R과 추가 패키지가 필요하다. |
| [R `safestats`](https://cran.r-project.org/package=safestats) | 0.8.9, LGPL 3 이상, R 4.5 이상 | 현행 Eosa e-process와 다른 방법일 수 있다. 공통 수학 명세가 없으면 수치를 섞지 않는다. |

[R `stats::binom.test`](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/binom.test.html)는 정확 이항 상한의 독립 검산 기준이다. [`stats::p.adjust(method="holm")`](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html)는 Holm 검산 기준이다. 현재 작업 환경에는 `Rscript`가 없다. 따라서 R 수치는 아직 실행해서 검산하지 않았다.

임시 환경의 SciPy 1.18.1로 `k=0, N=10, alpha=0.05`를 계산했다. 단측 정확 상한은 `0.25886555089305224`였다. `1-0.05^(1/10)`의 값과 절대오차 `1e-12` 이내에서 같았다. Eosa의 새 실행 경로도 같은 SciPy 함수를 호출한다.

SciPy 1.18.1은 R 기준 fixture의 `k=0, N=20`에서 `0.1391083406682652`를 냈다. `k=4, N=20`에서는 `0.4010281173319746`을 냈다. 기록된 R 값과 각각 절대오차 `1e-16` 이내다.

### 공통 재표집 기준 대조

고정한 [공통 v1 명세](../contract/STATISTICS_COMMON_POLICY_V1.md)의 SHA-256은 `97c0a3a41c8ae66a94cf9fab108cce9257ee777c75b0384f78460d8eff8542b6`이다. 12사례 fixture SHA-256은 `b6339b80629d8aa98432aa1e8db3c7393a337d2a401624ddae237cc2f8daf88b`이다. 13사례 fixture는 `7418a8ddee829616007a14520bb17f05a58b869bacb7248591df3d2fa2be8c94`이다. 결측 fixture는 `789ee98da45bf4323aacad0a4fd7e73eb77c9dc414650eed46009a2b1b8ac813`이다.

12사례 fixture에는 64×12 재표집 인덱스 행렬이 있다. Eosa 0.0.4 후보 설치본의 기존 `pair-binary`는 효과 `1/6`과 양측 전수 부호 반전 p값 `0.625`를 냈다. 이는 R 4.5.2 기준과 같다. 기존 정책은 Python RNG와 최소 1000회 재표집을 사용한다. seed 42와 1000회 구간은 `[-1/6, 0.4166666666666667]`이다. 따라서 64회 공통 구간과 다르다.

새 `statistics-paired` CLI는 고정 인덱스 행렬로 `[-0.08333333333333333, 0.5]`를 냈다. 효과는 `1/6`이고 p값은 `0.625`다. 이 수치는 R 기준과 같다. `statistics-paired`는 선택형 정책과 별도 결과 식별자를 쓴다. 기존 `pair-binary`의 seed 경로와 결과 식별자는 유지했다.

새 결과의 방향은 `fail_pass - pass_fail` 정수의 부호로 정한다. 완전한 표본이 없으면 방향은 null이다. 음의 방향 fixture는 효과 `-0.5`, 구간 `[-1,0]`, p값 `1`을 낸다. 이 fixture의 SHA-256은 `1824e4c8811fb6f43fae3a0dcb9b6d30a9f30ddf6a749811100602e5b10d43a1`이다. 극소 `alpha`가 구간 수준을 1로 반올림하면 공통 정책은 입력을 거부한다.

### 설치본 교차 검증

최종 Goppi 구현 소스 SHA는 `01920437f6da68747b63beea3864595ab30d62fb`이다. 설치 tarball SHA-256은 `cd9d20730bef61c4d843bb828bd0fdedba7c904683004e9a801987c9c2555a71`이다. 이 Eosa 작업 트리의 설치 wheel SHA-256은 `913ffce7d68a607d2d0fdb53fe817432f238ad7f4db468582b720ee6c095b4c2`이다. 패키지 버전은 올리지 않았다.

두 설치 CLI는 같은 직접 입력 fixture 9개의 report JSON 값 전체를 정확히 일치시켰다. 13사례 Monte Carlo의 문턱 동등과 1 ULP 아래에서 판정도 정확히 같았다. 무효 입력 fixture 9개는 양쪽 모두 거부했다. Goppi 종료 코드는 3이고 Eosa 종료 코드는 2다. CI는 이 두 오류를 `invalid_input`으로 분류해야 한다.

두 설치 CLI는 같은 Goppi 7파일 교환과 같은 정책 파일에서도 report JSON 값 전체를 정확히 일치시켰다. 원천 identity는 `sha256:21554bc51894411763aa53f0cba245ad0b7eb70c5bb186ccf955be6804c883e2`였다. `held_out`의 계획 사례는 12개다. 완전 사례는 11개이고 결측 슬롯은 2개다. 결과는 `not_measured`이며 사람 확인이 필요하다. 병합 권한은 false다. 교환 7파일의 해시는 명령 전후 같았다. 이 검증은 로컬 설치본 결과다. GitHub CI의 완료 결과는 별도로 확인해야 한다.

## 0.0.4 후보와 후속 범위

0.0.4 후보는 기존 Goppi 교환과 사람 검토 경로를 고정하는 별도 작업이다. 새 통계 CLI와 SciPy 의존성은 이 후보에 없다. 이 변경은 0.0.4 후보와 별도의 PR이다. 채점자 원자료, 확률 예측, 순차 확인 계획과 시간 자료가 필요한 기능은 후속 입력 계약으로 분리한다. 새 PR의 두 설치본 교차 CI는 별도 검증 결과로 기록해야 한다.
