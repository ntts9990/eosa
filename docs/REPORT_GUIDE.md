# 통계 근거 보고서 작성 가이드

이 양식은 같은 비교 설계에서 나온 근거를 사람이 검토할 수 있게 정리한다.
다음 표의 번호와 제목을 유지한다. 확보한 근거가 없는 절에도 제목을 남기고
`미측정` 또는 적용되지 않는 이유를 적는다. 실행 없는 결정 재생은 3절과
7절에 `실행 없음`을 적는다.

## 보고서 구조

| 절 | 무엇을 쓰나 | 꼭 들어갈 것 | 종류 |
| --- | --- | --- | --- |
| 0 머리표 | 보고서의 식별 정보 | 독자, 목적, 기준 시점, 보고서 판, 비교 대상 두 판의 식별자, 도구 판, 선언과 근거 digest, 재확인 계기 | 참조 |
| 1 결론 | 판단 문장 하나, 근거 최대 셋, 해석 한계 한 줄 | 목표별 R1 어휘 | 결론 |
| 2 질문과 설계 | 무엇을 비교했나 | 목표, 짝 비교 기준 또는 허용 위반 건수와 그 모집단, 짝과 분석 단위, 계획 사례와 반복, 무작위화와 씨앗, 사전 등록과 봉인, 봉인 이후 변경과 이유 | 참조 |
| 3 흐름도 | 계획에서 분석까지 | 계획 칸, 시작, 완료, 중단·인프라·대본 결함 및 기타 누락, 시도·재시도, 같은 사례 양팔에 유효한 주 결과가 있는 완전쌍, 분석에 쓴 짝 | 참조 |
| 4 주 결과 | 목표별 결과와 해석 경계 | 판 비교의 짝 효과·구간 수준·기준선·결측 경계, 관측 위반 건수·결측 최악 건수·허용 건수와 각 모집단, 분석 선택별 결과 | 참조 |
| 5 항목별 전이 | 합격 항목별 통과→실패와 실패→통과 | 항목 관측 분모, 서술용이라는 표시 | 참조 |
| 6 비용·시간·사람 개입 | 정확도 외 관측값 | 시간 경계, 사용량 단위, 확인 요청 수, 응답 주체, 넘긴 검증 수, 직접 읽은 문서와 직접 관측한 사건의 구분 | 참조 |
| 7 실행 건강 | 측정 실행의 상태 | 비정상적으로 짧은 실행, 인프라 재시도, 판정 누락, 대본 결함, 묶음 재생성 이력 | 참조 |
| 8 거부·측정 안 된 것 | 목표별 거부와 미측정 | R6의 다섯 칸과 누락 원인 | 설명 |
| 9 말할 수 있는 것·없는 것 | 해석의 범위 | 사례 밖 일반화, 판정 범위, 반복과 독립 단위, 출처와 검증의 한계 | 설명 |
| 10 도구가 한 일 | 도구마다 맡은 역할 | goppi는 실행과 단계 근거를 제공한다. eosa는 읽은 근거에 선언된 선택·판단 규칙을 적용한다. | 설명 |
| 11 다음 행동 | 후속 확인과 판단 | 출처별 사람 검토 항목, 권한, 재확인 계기, 원장·입력 불일치 수정 | 작업 방법 |
| 12 셈법·근거·용어·점검표 | 수치를 다시 셀 수 있게 | 셈법, 근거 식별자와 digest, 용어, 점검 항목과 해당 절, 공유 출력의 비공개 이름 점검 | 참조 |

독자는 1절에서 결론과 해석 한계를 읽고, 2–3절에서 질문과 분모를
확인한 뒤 4절의 비교를 읽는다. 7절은 3절의 누락 이유를 설명하며,
8–12절은 거부 사유에서 검토와 근거까지 연결한다.

## 설명 규칙 R1–R10

**R1. 결론은 정해진 어휘로 쓴다.** 이미 기록된 목표별 `finding`을 옮긴다.

| `finding` | 결론 문장 |
| --- | --- |
| `harm_established` | 후보 판이 정한 해로움 기준을 넘어 나빠졌다고 판단했다. 두 판을 비교하는 목표에만 쓴다. 판단 구간(`decision_interval`, 포함률 95% 이상)과 독립 단위 수를 쓴다. |
| `harm_with_blanks` | 빈칸을 후보 판에 불리하게 세면 허용 폭을 넘는다. 빈칸이 없었다면 넘지 않았을 수 있다. 두 판을 비교하는 목표에만 쓴다. 이유별 빈칸 수를 함께 쓴다. |
| `no_harm_found` | 이 측정에서 해로움 기준을 넘지 않았다고 판단했다. 두 판을 비교하는 목표에만 쓴다. 판단 구간(`decision_interval`, 포함률 95% 이상)과 독립 단위 수를 쓴다. 이 결과에는 개선 판단 권한이 없다. |
| `limit_exceeded` | 등록한 한도를 넘었다. 위반 목표는 후보 판의 관측 건수, 기준 판의 건수, 등록한 허용 건수, 계획 사례 수를 함께 쓴다. 비용·시간 목표는 후보 판의 중앙값 구간이 등록한 한도보다 위에 있음을 한도, 구간, 포함률과 함께 쓴다. "해로움"이라는 말은 쓰지 않는다. |
| `limit_not_exceeded` | 등록한 한도를 넘지 않았다. 위반 목표는 결측을 모두 위반으로 세어도 후보 판의 건수가 허용 건수 안에 있다는 뜻이다. 비용·시간 목표는 등록한 한도마다 후보 판의 중앙값 구간이 한도 이하임을 한도, 구간, 포함률과 함께 쓴다. 위반율이 낮다는 뜻이 아니다. 안전하다고 쓰지 않는다. |
| `undetermined` | 이 측정으로는 판단할 수 없다. 해당 까닭을 함께 적는다. |
| `no_method_selected` | 이 목표에 맞는 통계 방법이 선택되지 않았다. 8절에서 이유를 확인한다. |
| `no_criterion` | 이 목표에는 등록한 기준이 없어 결론을 내리지 않았다. |

`needs_human_review`는 도구의 종합 결과다. 판단 권한과 제한 및 사람에게
남긴 검토를 원래 결과에 따라 함께 표시한다.

`needs_human_review`가 나오는 까닭은 하나가 아니다. 종합의 `evidence_state`가 그 까닭을
나눈다. 보고서 1절의 `Recorded conclusion` 줄은 결론 뒤에 다음 문장 가운데 하나를 쓴다.

| `evidence_state` | 보고서의 문장 | 뜻 |
| --- | --- | --- |
| `criteria_not_met` | At least one registered criterion is not met. | 등록한 기준 중 하나 이상을 지키지 못했다. 결론은 `reject`다. |
| `evidence_insufficient` | The evidence does not decide at least one registered criterion. | 등록한 기준 중 하나 이상을 이 근거로는 정할 수 없다. |
| `criteria_met` | Every registered criterion is met. A person makes the decision now. | 등록한 기준을 모두 지켰다. 승인이 아니다. 사람이 결정한다. |
| `no_criterion_registered` | No goal has a registered criterion, so eosa makes no finding. | 기준을 등록한 목표가 없어 도구는 판단하지 않는다. |

`reject`일 때는 같은 줄에 지키지 못한 목표와 그 판단의 말을 쓴다. 그래서 나빠진 것과
한도를 넘은 것이 첫 줄에서 다른 말로 보인다. 두 판 비교는
`Failed: compare_versions (harm found under the registered criterion).`이고, 한도는
`Failed: violation_rate (above the limit).`이다.
두 판 비교에 허용값을 등록했으면 1절의 그 목표 줄에
`Registered margin: 10 percentage points. A loss up to this margin is not called harm.`처럼 허용값을
쓴다. 허용값이 크면 많이 나빠져도 해롭다고 하지 않으므로, 이 수를 함께 읽는다.
`criteria_met`일 때는 같은 줄에 지킨 목표와 계획 사례 수를 쓴다. 비용·시간 한도에는 계획
실행 수를 쓴다. 사례가 하나뿐이면
`Met: violation_rate (not above the limit, 1 planned case).`이다.
기준이 없는 목표는 이 값을 정하지 않는다. 그런 목표가 있으면 같은 줄에
`Goals without a registered criterion: 1 of 3.`처럼 그 수를 쓴다.
정책에 기준이 있는데 선언에 그 목표가 없으면, 그 기준은 정해지지 않은 것이다. 이때 값은
`evidence_insufficient`이고 까닭은 `CRITERION_WITHOUT_GOAL`이다. `reject`일 때도 같은 줄에
이 사실을 쓴다.
허용 위반 건수가 계획 사례 수 이상이면 어떤 결과도 한도를 넘을 수 없다. 이때 값은
`evidence_insufficient`이고 까닭은 `LIMIT_CANNOT_BE_EXCEEDED`다. 다음 시험 전에 계획 사례
수보다 작은 한도를 등록한다.

eosa의 어떤 판단도 후보 판이 더 좋다는 뜻이 아니다. 보고서 1절은 이 뜻을 늘 한 문장으로
쓴다: `No finding of eosa says that the candidate is better.`

원장에 실행 진술(`run_statement`)이 있으면 1절의 `Recorded conclusion` 줄 바로 다음에 그
내용이 나온다. 실행 진술은 계획을 지켰는지와 바뀐 코드가 몇 번 실행됐는지를 운영자가 적은
것이다. eosa는 이것을 확인하지 않는다. `evidence_state`와 목표별 판단은 진술이 있어도 그대로다.
그래서 `criteria_met`과 바뀐 코드의 실행 0회가 함께 나올 수 있다. 이때는 두 줄을 모두 옮긴다.
바뀐 코드가 실행되지 않았으면 그 결과는 변경의 효과를 말해 주지 않는다.
계획과 달라진 점 때문에 실행한 사례나 멈춘 때가 바뀌었으면, 보고서에 적힌 포함률과 틀릴 확률의
한도는 적용되지 않을 수 있다. 분석 선택이 여럿이고 그중 일부에만 진술이 있으면, 진술이 없는 선택에는
`No statement.`가 나온다.

~~~text
- Stated by the operator. eosa did not check it.
- Operator statement. Changed code executions: 0 of 6. The changed code did not run. These results say nothing about the effect of the change.
- Operator statement. Plan followed: no. If the deviation changed which cases ran or when the run stopped, the stated coverage and error limits may not apply. Plan deviations: 1. The texts are in the statement file sha256:d6072944a68b23934f573046fb271ad0fadb208b4ca7eed9ddf3d0f84914a001.
- Operator statement. The statement does not name the declaration of this run.
~~~

계획과 달랐던 내용의 글은 비공개일 수 있어서, 공유 모드에서는 개수와 파일 digest만 나온다.
글은 `--local`을 줄 때만 나온다. 이 예는 아래 견본의 원장 명령에
`--run-statement "$sample/run-statement.json"`을 더한 결과다.

**R2. 모든 비율에 분모와 탈락 단계를 쓴다.** 계획 칸, 시도, 재시도,
완전쌍, 분석에 쓰인 짝을 따로 센다. 재시도는 시도 이력에, 완전쌍은
짝 모집단에 기록한다. 같은 사례의 양팔에 유효한 주 결과가 있을 때 한
완전쌍으로 센다. 계획쌍에서 누락 칸 수를 빼는 셈은 금지한다. 분모가
달라지는 지점을 3절에 연결한다.

**R3. 숫자마다 셈법을 붙인다.** 12절에 출처, 단위, 집계 방식과 시간의
시작·종료 사건을 적는다. 첨부에서 채점까지의 경과는 관측 가능한 두 사건
사이의 간격이며 실행 시간 집계에서 제외한다. 사건 기록이 없으면 미측정이다.

**R4. 사람 몫은 실제로 누가 답했는지 가른다.** 확인 요청 수와 응답 주체를
따로 기록한다. 실제 사람, 측정 대본, 모의 확인자, 미확인을 구별한다.

**R5. 구간 없는 효과는 쓰지 않고, 짝 차이를 먼저 쓴다.** 같은 사례의 짝
차이, 구간과 수준, 부호 있는 기준선을 함께 쓴다. 판단은 판단 구간으로만
한다. 부트스트랩 구간은 표본을 서술하는 값이다. 그 수준 옆에 작은 표본에서는
포함률이 확인되지 않았다고 적는다. 두 판의 주변 통과율은
그 뒤에 둔다. 반복 횟수는 독립 사례 분모에 더하지 않는다.
`max_violations`는 등록된 허용 건수다. 후보 판에서 관측한 위반 건수의 한도다.
위반율의 한도가 아니며, 이 판단에서 eosa는 위반율을 검정하지 않는다.
`limit_not_exceeded`는 결측을 모두 위반으로 세어도 후보 판의 위반이 허용 건수 이하라는
뜻일 뿐이다. 위반율이 낮다는 뜻이 아니다. 허용 건수가 1일 때 2건 중 1건 위반도
`limit_not_exceeded`이고, 이때 위반율의 상한은 97.5%다.
관측 건수에는 관측 기회를,
결측을 모두 위반으로 넣은 최악 건수에는 계획 기회를 붙인다. 어느 판을 세었는지와
위반으로 센 값도 함께 쓴다. 위반율과
통계 상한을 별도 값으로 표시한다. 한 층만 세었으면 층을 밝히고, 계획한 모든
사례의 값이 아니라고 쓴다. 공유본에는 `known_good`과 `known_bad` 이외의 층
이름 대신 digest를 쓴다.
기준 판의 건수는 읽는 사람이 견주어 보라고 옆에 쓴다. eosa는 두 건수의 차이를 검정하지
않는다. 그 일은 두 판을 비교하는 목표가 한다. 문장의 `Counted outcome value`는 위반으로 센
결과값이다. 1이면 결과값 1의 건수다. 후보 판의 위반이 허용 건수보다 많으면
기준 판의 건수가 같거나 더 많아도 결론은 `reject`다. 원장에 기준 판의 건수를 셀 근거가
없으면 보고서는 `Baseline: not in the ledger`라고 쓴다.
정책이 `statistics_synthesis_policy.v4`이면 빈칸을 어떻게 셀지 사용자가 정책에 적은 값을 따른다.
1절의 결론 바로 아래에 관측한 실패 수와 빈칸 수를 나누어 쓴다. 정책이 사람에게 판단을 맡겼고
빈칸을 세면 한도를 넘을 때에는 그 사실도 같은 줄에 쓴다. 4절에는 두 판의 실패 수와 빈칸 수를
이유별로 쓴다. 이 정책에서는 시간 초과, 비용 초과, 빌드 실패, 받을 수 있는 답이 없는 경우도 관측한
실패다. 위반으로 세는 값이 1이면 이런 경우를 빈칸으로 두고 그 이유를 쓴다.
규칙은 [빈칸과 한도](contract/STATISTICS_BLANKS_V1.md)에 있다.
짝 결과에는 바뀐 사례 수 옆에 두 판에서 모두 실패한 사례 수와 모두 통과한 사례 수를
쓴다. 보고서의 문장은 `Fail to pass: 2. Pass to fail: 0. Both failed: 4. Both passed: 0.`과
같다. 측정되지 않은 짝 결과에는 이 수를 쓰지 않는다. 묶음 짝 결과(`--groups`)에는 이 수가
기록되지 않는다. 그래서 효과가 0%여도 모두 실패한 것일 수 있다.

**R6. 거부는 목표 단위로, 가능한 후속 작업과 함께 쓴다.**

| 칸 | 쓸 내용 |
| --- | --- |
| 거부된 목표 | 목표와 거부된 방법 |
| 막은 조건과 코드 | 목표의 전제와 기계 판독용 사유 |
| 지금 값 | 선언·선택·측정 결과에서 확인한 값과 단위 |
| 채우려면 | 요구 기준과 해당 목표에 연결된 다음 행동 |
| 그래도 할 수 있는 것 | 같은 선언의 다른 목표와 선택 상태 |

기준과 실제 값이 확인된 조건만 적는다. 전역 다음 행동은 전역 항목으로
남긴다. 선택된 다른 목표도 결과와 판단 권한은 별도로 확인한다.

**R7. 이름은 명시적 로컬 이름표에서 가져온다.** 공유본은 digest를 쓴다.
최종 렌더링, 메타데이터, 오류와 출력 경로에서 비공개 이름을 배제한다.
로컬 이름표를 적용한 보고서는 따로 보관하고 공유본과 다른 파일명을 쓴다.

**R8. 절마다 종류를 표시한다.** 〔결론〕〔참조〕〔설명〕〔작업 방법〕을
제목에 붙인다. 수치는 참조 절에, 해석은 설명 절에 둔다.

**R9. 보고서는 시점 기록이다.** 0절에 기준 시점을 쓰고 변경된 근거로
작성할 때는 새 판을 만든다. 봉인 이후의 변경은 2절에 기록한다.

**R10. 내부 기호를 뜻으로 바꾼다.** 코드 자체는 괄호나 12절에 둔다.
알 수 없는 코드는 해석 한계 또는 입력 거부로 다루며 성공으로 읽지 않는다.

| 코드 | 뜻 |
| --- | --- |
| `HARM_PAIRED_DIFFERENCE_BELOW_MARGIN` | 짝 차이가 해로움 기준선보다 나쁘다. |
| `HARM_WITH_BLANKS_BELOW_MARGIN` | 빈칸을 후보 판에 불리하게 세면 허용 폭을 넘는다. |
| `MISSING_OUTCOME_REFUSED` | 정한 기준이 빠진 결과를 받지 않는데, 빠진 결과가 하나 이상 있다. |
| `VIOLATIONS_ABOVE_LIMIT` | 후보 판에서 관측한 위반 건수가 등록한 허용 건수보다 많다. |
| `VIOLATIONS_AND_BLANKS_ABOVE_LIMIT` | 관측한 실패만으로는 허용 건수를 넘지 않지만, 정책이 빈칸을 실패로 세기로 했고 둘을 합하면 넘는다. |
| `COST_TIME_ABOVE_LIMIT` | 비용 또는 시간 중앙값의 구간이 등록한 한도보다 위에 있다. |
| `NO_METHOD_SELECTED` | 이 목표에 고를 수 있는 통계 방법이 없었다. |
| `PRECONDITION_FAILED` | 방법이 거부됐거나 방법의 전제를 확인할 수 없었다. |
| `VIOLATION_ARM_NOT_CANDIDATE` | 위반 건수가 후보 판의 것이 아니어서 판단할 수 없다. |
| `COST_ARM_NOT_CANDIDATE` | 등록한 비용·시간 기준이 후보 판의 것이 아니어서 판단할 수 없다. |
| `GROUP_OUTCOMES_NOT_RECORDED` | 묶음별 변화가 기록되지 않아 판단할 수 없다. |
| `INSUFFICIENT_INDEPENDENT_UNITS` | 독립 단위가 적어 두 판단 중 하나 이상에 이를 수 없다. 후보 판이 등록한 기준선을 넘어 나빠졌는지는 이 근거로 정해지지 않는다. 구간이 한쪽 방향의 변화를 보일 수는 있다. |
| `INTERVAL_LEVEL_BELOW_DECISION_LEVEL` | 기록된 구간의 수준이 고정 판단 수준보다 낮다. 비용·시간 한도가 하나면 95%, 둘이면 각각 97.5%가 필요하다. |
| `METHOD_NOT_MEASURED` | 결론에 필요한 측정 결과가 없거나 미측정이다. |
| `INTERVAL_CROSSES_MARGIN` | 구간이 기준선에 걸쳐 있어 판단할 수 없다. |
| `STOPPED_BASELINE_CAN_HIDE_HARM` | 옛 판이 멈춘 사례를 옛 판의 통과로 셀 때만 허용 폭을 넘는다. 멈춤이 해로움을 가릴 수 있다. |
| `MARGIN_NOT_MET` | 후보 판이 허용 폭보다 더 나쁘다는 것도, 그렇지 않다는 것도 보이지 못했다. |
| `INTERVAL_CROSSES_LIMIT` | 비용 또는 시간 중앙값의 구간 안에 등록한 한도가 있어 판단할 수 없다. |
| `LIMIT_CANNOT_BE_EXCEEDED` | 등록한 허용 건수가 계획 사례 수 이상이라 어떤 결과도 한도를 넘을 수 없다. 다음 시험 전에 계획 사례 수보다 작은 한도를 등록한다. |
| `MISSINGNESS_CAN_FLIP` | 누락값에 따라 결론이 달라질 수 있다. |
| `BLANKS_WOULD_EXCEED_LIMIT` | 빈칸을 실패로 세면 후보 판이 허용 건수를 넘는다. 정책이 사람에게 판단을 맡겼다. |
| `MULTIVERSE_UNSTABLE` | 분석 선택에 따라 결론이 달라진다. |
| `NO_CRITERION_REGISTERED` | 이 목표에는 등록한 기준이 없다. |
| `CRITERION_WITHOUT_GOAL` | 정책에 기준이 있는데 선언에 그 목표가 없다. 그 기준은 정해지지 않았다. |
| `HUMAN_DECISION_REQUIRED` | 사람이 판단한다. |
| `INSUFFICIENT_PAIRS`, `INSUFFICIENT_RUNS`, `INSUFFICIENT_CASES` | 각각 짝, 반복, 사례 수가 최소에 못 미친다. |
| `NOT_INDEPENDENT_UNITS` | 비교 단위의 독립 조건이 충족되지 않는다. |
| `UNIT_OF_ANALYSIS_MISMATCH`, `DESIGN_MISMATCH`, `MEASUREMENT_TYPE_MISMATCH` | 각각 분석 단위, 설계, 측정 종류가 방법과 맞지 않는다. |
| `NO_PLANNED_INVENTORY` | 선언에 계획 사례 목록이 없다. |

## 절별 출처

직접 출처는 eosa가 읽은 선언, 선택, 원장, 종합 또는 짝 결과다. 외부
출처는 생산자가 내보낸 관측과 그 주장이다. 수동 출처는 작성자가 독립적으로
확인한 근거와 작성 맥락이다. 수동 기입 항목에 근거가 없으면 미측정으로 둔다.
digest는 읽은 바이트의 식별자다. 생산자 인증이나 실행의 진실성은 별도의
근거가 필요하다.

| 절 | 공통 영문명 |
| --- | --- |
| 0 머리표 | Report identity |
| 1 결론 | Conclusion |
| 2 질문과 설계 | Question and design |
| 3 흐름도 | Pair flow |
| 4 주 결과 | Primary result |
| 5 항목별 전이 | Criterion transitions |
| 6 비용·시간·사람 개입 | Cost, time, and human input |
| 7 실행 건강 | Execution health |
| 8 거부·측정 안 된 것 | Refused and unmeasured goals |
| 9 말할 수 있는 것·없는 것 | Scope and limits |
| 10 도구가 한 일 | Tool roles |
| 11 다음 행동 | Human next actions |
| 12 셈법·근거·용어·점검표 | Methods, sources, and checklist |

| 절 | 직접 | 외부 | 수동 |
| --- | --- | --- | --- |
| 0 | 원장의 선언과 입력 식별자 | 실행과 산출물 식별자 | 독자, 목적, 기준 시점, 보고서 판, 재확인 계기 |
| 1 | 종합 결론, 목표별 `finding` | 생산자 판정과 사유를 쓸 경우 출처와 함께 인용 | R1로 문장화 |
| 2 | 선언, 종합 목표·정책·방법 | 단계와 실험 설계 정보 | 봉인 이후 변경 이력 |
| 3 | 짝 결과의 주 결과 계획 칸·제외한 추가 반복 칸·누락 이유·짝 개수 | 실행 상태·시도 이력·누락 이유 | 시작 전 거절, 대본 결함, 재시작 기록 |
| 4 | 원장의 짝 결과, 주 결과 전이, 드문 위반 상한, 판정기 신뢰도와 정답 표지 대조, 분석 선택과 다중성 | 외부 효과·구간·민감도 | 기준선 그림 |
| 5 | 직접 관측 결과가 있을 때만 | 항목별 판정 기록 | 항목별 전이와 분모를 근거에서 집계 |
| 6 | 비용·시간 결과의 관측값과 누락, 선언된 시계 범위 | 공급자 사용량과 시간 사건 | 응답 주체와 외부 검증에 넘긴 수 |
| 7 | 짝 결과의 누락 이유 | 실행 장애와 누락 이유 | 대본 결함과 묶음 재생성 이력 |
| 8 | 종합의 거부 방법·사유, 선택의 목표별 상태·조치 | 외부 목표 거부와 근거 | R6에 따라 연결 |
| 9 | 종합과 기록된 방법 결과의 해석 제한 | 외부 결과의 해석 제한 | 판정기가 관측하지 못하는 실패 |
| 10 | eosa의 통계 선택과 종합 | 생산자의 실행 기록과 전달 근거 | 도구 역할 설명 |
| 11 | 사람 검토와 권한 | 외부 후속 행동과 권한 | 다음 재확인 계기 |
| 12 | 원장 및 결과 식별자 | 외부 산출물 식별자 | 셈법, 용어, 점검표 |

12절에서 출처 종류와 digest에 셈법을 연결한다. 공유 문서에 로컬 경로나
이름표를 싣는 대신 공개 가능한 근거 식별자를 쓴다.
원장이나 입력 식별자가 일치하지 않으면 출력을 거부하고, 사람이 올바른
파일을 확인한다. 유효한 분석들이 서로 다른 결론을 낸 경우에는 종합
결과에 기록된 `finding`과 분석별 결과를 유지한다.

## 12절 점검표

| 점검 항목 | 보고서 절 |
| --- | --- |
| 시점, 판, 봉인 및 변경 이력 | 0, 2 |
| 목표별 결론, 기준, 구간 및 누락 민감도 | 1, 4 |
| 시도, 재시도, 완전쌍 및 분석 분모 | 3, 7 |
| 비용, 시간 사건, 응답 주체 및 미측정 | 6, 8 |
| 거부의 현재값, 기준, 다음 행동 및 다른 목표 | 8, 11 |
| 해석 범위와 사람의 판단 권한 | 9, 10, 11 |
| 출처 구분, 근거 식별자, 집계 방식 및 용어 | 12 |

## 합성 견본 렌더링

보고서 렌더러는 저장된 종합 결과의 판정과 권한을 표시한다. 다음 견본은
사례 6개에 두 판과 반복 2회를 선언한다. 짝 분석에는 사례별 주 결과만
사용한다. 판 비교와 위반 목표는 방법을 고를 수 있고, 반복 일관성은
계획 사례 수 기준에서 거부된다. 이 견본의 판 비교는 `undetermined`이고 까닭은
`INSUFFICIENT_INDEPENDENT_UNITS`다. 이 견본에서는 사례 6개 중 2개만 실패에서 통과로
바뀌고 4개는 그대로다. 그래서 후보 판이 기준선 0.1을 넘어 나빠졌는지 정해지지 않는다.
이 설명은 이 견본의 결과에만 해당한다. 사례 6개가 모두 실패에서 통과로 바뀌면
판단은 `no_harm_found`다. 바뀐 사례가 없으면 42개가 필요하다.

이 견본의 위반 목표는 `limit_exceeded`이고 까닭은 `VIOLATIONS_ABOVE_LIMIT`다. 등록한
허용 건수는 2건이고 후보 판의 위반은 4건이다. 그래서 종합 결론은 `reject`다.
기준 판의 위반은 6건으로 더 많지만 결론은 같다. Markdown 보고서의 1절에는 다음 두
줄이 있다.

~~~text
- Recorded conclusion: reject. At least one registered criterion is not met. Failed: violation_rate (above the limit). Goals without a registered criterion: 1 of 3.
- violation_rate: Limit exceeded. Candidate: 4. Baseline: 6. Registered limit: 2. Planned cases: 6. Counted outcome value: 0. This is a limit on the count, not evidence about the rate. eosa does not test the difference of the two counts. 95.0000% one-sided upper limit of the candidate violation rate: 93.7150%. (limit_exceeded) The observed violations of the candidate are above the limit that was registered. (VIOLATIONS_ABOVE_LIMIT).
~~~

저장소 루트에서 Python 3.12와 uv로 실행한다.

~~~sh
uv sync --frozen
sample=fixtures/examples/statistics
work=$(mktemp -d)
uv run --frozen eosa statistics-select --input "$sample/report-declaration.json" --json > "$work/selection.json"
uv run --frozen eosa statistics-paired --input "$sample/report-paired-input.json" \
  --make-policy --seed-from-declaration "$sample/report-declaration.json" \
  --independent-units --sign-flip-invariance --fixed-sample --pre-outcome-uniform-sampling \
  --json > "$work/paired-policy.json"
uv run --frozen eosa statistics-paired --input "$sample/report-paired-input.json" \
  --policy "$work/paired-policy.json" --json > "$work/paired.json"
uv run --frozen eosa statistics-bounds --input "$sample/report-paired-input.json" \
  --json > "$work/bounds.json"
uv run --frozen eosa statistics-rare --input "$sample/report-paired-input.json" \
  --policy "$sample/rare-violation-policy.json" --json > "$work/rare.json"
uv run --frozen eosa statistics-ledger --declaration "$sample/report-declaration.json" \
  --result "$work/paired.json" --result "$work/bounds.json" --result "$work/rare.json" \
  --json > "$work/ledger.json"
uv run --frozen eosa statistics-ledger --ledger "$work/ledger.json" \
  --for-self-improvement-gate --policy "$sample/report-synthesis-policy.json" --report-ready --json > "$work/synthesis.json"
uv run --frozen eosa render-report --selection "$work/selection.json" \
  --synthesis "$work/synthesis.json" --ledger "$work/ledger.json" --format html > "$work/report.html"
~~~

- Markdown을 쓰려면 `--format md`를 고른다. 같은 파일과 형식의 출력은 매번 같다.
- 여러 원장을 쓰면 종합 때 지정한 선택 순서로 `--ledger`를 반복한다.
  `--selection`에는 종합의 주 선택이 사용한 선택 결과를 전달한다.
  선택 번호가 없는 값은 주 선택의 값이며, 보고서가 그 번호를 밝힌다.
  Holm 보정값은 종합 JSON의 `multiplicity`에만 있다.
- 독립 `pair-binary`의 흐름도 수치를 추가하려면 `--report-ready`에
  `--pair-binary FILE`을 함께 전달하고 렌더링할 때도 같은 파일을
  전달한다. 두 출처의 주 모집단과 제공된 주 전이 집계를 대조한다.
  사례 식별자의 일대일 대응까지 확인할 근거는 이 결과들에 없다.
- 공유 모드는 기본값이다. 실행 진술의 글을 표시하려면 `--local`을 명시한다. 종합 JSON과
  요약에는 이 글이 항상 들어 있으므로, 그 파일을 공유하기 전에 글을 확인한다.
- 이름표를 표시하려면 `--local --labels FILE`를
  명시하고, JSON 객체에서 `sha256:<64 hex>` 형식의 digest를 이름에 연결한다.
- 시간 결과의 시계 범위가 `start_to_endpoint`이면 시작부터의 경과로 표시한다.
  다른 범위는 이름의 digest를 표시하고 시작 사건을 추정하지 않는다. digest는
  범위 이름의 `eosa-canonical-json/v1` digest이며 이름표로 연결할 수 있다.
- 신뢰할 수 있는 곳에서 별도로 보관한 종합 파일 digest가 있으면
  `--synthesis-sha256 sha256:<64 hex>`으로 고정한다. 이전 방식으로 생성한 종합에는 이 값이
  필요하며, 별도 짝 결과를 연결하려면 `--report-ready`로 새로 생성한다.
  `evidence_state`가 없는 종합은 `SYNTHESIS_MUST_BE_MADE_AGAIN_FROM_LEDGER`로 거부한다. 칸을
  손으로 더하지 말고 같은 원장과 정책으로 종합을 다시 만든다.
  종합 파일이 다른 유효한 종합으로 바뀐 경우는 이 값을 전달할 때만 거부한다.
  이 값이 없으면, 누군가 종합을 고치고 digest를 다시 계산한 파일도 받아들인다.
  이 값을 전달하면 거부한다. 전달했는지는 9절에 표시한다.
- 허용 위반 건수를 올리면 같은 원장에서도 `reject`가 `needs_human_review`로
  바뀔 수 있다. 정책을 바꾸기 전에 이전 정책 파일과 종합 파일, 각각의 SHA-256을
  보관한다. 정책 변경은 새 판으로 다루고, 새 경로에 종합을 만들어 변경 내용과
  이유를 2절에 적는다.

종합에 포함된 거부 설명을 JSON으로 쓰려면 `--explain-refusals`을 사용한다.
`--report-ready`도 같은 `refusal_details`를 포함한다. 조건마다 실패 코드와
현재값, 요구값, 해당 목표의 다음 행동을 담는다. 같은 선언의 다른 목표와
그 선택 상태도 표시한다. 방법 자체가 등록되지 않은 경우 현재값과 요구값은
`null`이다.

필수 입력의 스키마와 원장의 선택·선언·결정표·결과 연결을 검사한다. 종합에
들어 있는 원장 바이트 digest와 선택·선언의 내용 digest를 모두 대조한다.
원장이 기록한 원본 선언과 결과의 파일 digest는 그 파일들이 제공된 시점의
식별자이며, 렌더러는 포함된 내용과 종합의 연결을 확인한다. 자체 digest는
digest를 다시 계산하지 않은 편집만 검출한다. 다시 계산한 편집은 따로 보관한
종합 파일 digest를 전달할 때만 거부한다. 전체 묶음의 출처나 생성 시점을 검증해야 하면 독립적으로
보관한 digest 및 생산자 기록을 함께 확인한다.
