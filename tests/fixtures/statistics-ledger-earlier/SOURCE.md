# A ledger and a synthesis from before the limit findings

All outcomes are synthetic. The baseline fails 20 of 20 cases, and the candidate fails 3.
The policy registers a harm margin of 0.1 and a limit of 1 violation.

eosa made these three files before the findings `limit_exceeded` and `limit_not_exceeded`
and the member `evidence_state` existed. So `synthesis.json` has the finding
`harm_established` for `violation_rate` and no `evidence_state`.

The tests read `ledger.json` with the present code and expect the new words. They expect
that `render-report` refuses `synthesis.json`. Do not make these files again.
