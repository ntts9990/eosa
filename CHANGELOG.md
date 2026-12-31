# Changelog

## 0.0.7

- Released on 2027-01-02. eosa and eosa-core 0.0.7 ship together. eosa requires eosa-core>=0.0.7,<0.0.8.

### What you can do now

- Check the result that goppi recorded for a comparison, without goppi: `eosa check-result --exchange DIR --json`
- Ask if the new version is worse by more than a margin, also with missing outcomes or groups of dependent cases: `eosa statistics-ledger --ledger ledger.json --policy policy.json --view summary`
- Choose how missing outcomes count against a limit on violations: the field `blanks` in `statistics_synthesis_policy.v4`
- Find the weak points of a claim that compares two agent settings: `eosa review-claim --input claim.json --json`
- Describe a comparison from a runner that goppi did not start: `eosa statistics-paired --external --exchange DIR --stage held_out --split confirm --policy policy.json --json`
- See if two installations have the same code: `eosa --version`

### What you must do

- Before you update, finish each review with the version that started it, and keep its files. To read an old file later, run the old version, for example `uvx eosa@0.0.6`.
- Goppi 0.0.7: use eosa 0.0.7. For a comparison, Goppi 0.0.7 writes the exchange format v4, which `check-result` reads. eosa 0.0.6 does not have this command. `audit-trajectory` reads only the formats v1 and v2, and `--exchange` in the statistics commands without `--external` reads only v2. Goppi 0.0.7 writes v1 and v2 only for a run of the self-improvement gate.
- A policy with `statistics_synthesis_policy.v1` now needs the option `--for-self-improvement-gate`. Use the option only for the gate of an agent that improves itself. For each other test, write the paired input with version 2 and the policy with version 4, and make the results and the ledger again.
- Cases in groups: write the paired input with version 2 and the policy with version 4, and make the results, the ledger, and the synthesis again. Version 1 of the policy does not accept a comparison or a violation rate of groups any more, also not for the gate. See [Not read any more](#not-read-any-more).
- A script that compares the full line of `eosa --version` must accept the code number after the version.
- A script that puts stderr and the JSON of `audit-trajectory` in one file with `2>&1` must keep them apart.
- A program that checks the `schema` of `statistics-paired`, `statistics-ledger`, or of an error on stderr must accept the new versions below.

### Not read any more

eosa 0.0.6 reads these files and inputs, and eosa 0.0.7 refuses them. The reason is `VERSION_NOT_READ` (`evidence_error.v4`) with a message that says what to write, if the entry does not name another reason.

- Version 1 of the paired input (`goppi_eosa.paired_binary_common_input.v1`) with `--groups` in `statistics-paired` and `statistics-rare`, also with `--make-policy`. This includes `--exchange` with `--groups`, because eosa makes version 1 of the input from an exchange. `statistics-rare` with `rare_violation_policy.v2` thus needs version 2 of the input.
- The results of such an input: the report `paired_binary_cluster_report.v1` with its result `paired_binary_cluster_result.v1`, and `rare_violation_upper.v2`. eosa also refuses a stored ledger that contains one of them.
- A stored synthesis with the code `GROUP_OUTCOMES_NOT_RECORDED`. This code does not exist any more, so `render-report` refuses the synthesis with `SCHEMA_VALIDATION_FAILED`.

These stay: version 1 of the paired input without groups, its results, ledgers, and syntheses; `statistics_synthesis_policy.v2` for cost and time; `statistics-judge` with groups; and `project-checklist` (`checklist_table.v1`) with `statistics-bounds`, `statistics-judge`, `inspect-result`, `audit-run`, and `statistics-ledger --checklist` (for bounds and judge results). `statistics-paired` and `statistics-rare` do not accept the paired view of a checklist table together with its groups view any more.

eosa also refuses draft versions that only a development checkout wrote: `statistics_synthesis_policy.v3`, `rare_violation_upper.v3` and `.v4`, `statistics_ledger.v8`, `statistics_synthesis.v6`, `paired_binary_cluster_result.v2`, and `paired_binary_cluster_report.v2`.

### New: the recorded result and claims

- New command: `check-result` reads a paired exchange of goppi that contains a result, without goppi. It calculates the result again from the recorded outcomes, compares each field with the recorded result, and gives one conclusion: `rejected` or `human_review_required`. The conclusion is never better than the recorded one. An unknown version is refused as not read, not as changed. `capabilities.v2` lists the command. Goppi 0.0.6 and earlier do not write this exchange, and eosa 0.0.6 cannot read it. New contracts: `eosa.result_check.v1` and `goppi.paired_run_exchange.manifest.v2`. See [goppi paired result exchange v1](docs/contract/GOPPI_PAIRED_RESULT_EXCHANGE_V1.md).
- The text of `check-result` for a person also gives the provider, model and thinking level that Goppi declared once for both versions. It says why eosa cannot tell if the two versions had the same model and settings in the run. If the runner calls no model, the text says only this. A failed check does not show these lines, and the JSON output does not have these values.
- New command: `review-claim` reads one operator-declared record of a claim that compares two agent settings. It flags a single run, each extra difference between the settings, task selection on earlier results, missing cost, a simpler method that was not compared, and a "not worse" claim without a permitted decline that was fixed before the runs, without a check against that decline, or without a check that found no confirmed worse result inside it. Each flag names its rule and the input values that caused it. The report also repeats the declared conclusion, permitted decline, basis, error probability, and simplest method, and the run count, task count, and cost of each setting, with or without a flag. For a "better" claim, it says that the record has no place for its basis. The command does not verify the record, and no flag does not mean that the claim is true. `capabilities.v2` lists the command. New contracts: `comparison_claim.v1` and `comparison_claim_review.v1`. See [comparison claim review v1](docs/contract/COMPARISON_CLAIM_V1.md).
- New: `statistics-paired --external` reads one external paired exchange of Goppi (`goppi external export-paired`) and computes the existing paired statistic from repeat zero. `statistics-ledger --external-report` records that one report as a source claim. The report shows where each grade came from and which slots have no grade. It only describes the difference: it does not say better, unchanged or worse, and a person decides. It needs a Goppi executable that can check the exchange. If one attached arm differs from the declared fixed condition, the pair is a mismatch, also without the other arm. eosa refuses an exchange if an attached mark and the slot history disagree. Goppi 0.0.6 and earlier do not write this exchange, and eosa 0.0.6 cannot read it. New contracts: `eosa.statistics_paired_external_report.v1` and `eosa.statistics_paired_external_ledger.v1`. See [external declared paired runs](AGENT_USAGE.md#external-declared-paired-runs).

### New: the comparison question and missing outcomes

- `statistics-ledger` answers if the new version is worse by more than a margin from the recorded outcomes. Write version 2 of the paired input (`goppi_eosa.paired_binary_common_input.v2`) and version 4 of the policy (`statistics_synthesis_policy.v4`). They say what the recorded value 1 is (`one_means`), the margin as text, and how a missing outcome counts (`missing_outcomes`). A time limit is a failure of the version and not a missing outcome. One missing outcome does not prevent a finding any more, and groups of dependent cases get one too. The error limit is 5% for each wrong finding, so fewer cases are enough: 31 unchanged cases for a margin of 10 percentage points. See [the comparison question](docs/contract/COMPARISON_QUESTION_V1.md).
- Below the conclusion, each view of such a synthesis starts with the time limits of the two versions, also if there is none, then the missing outcomes, the question, and what can change the answer. A test that ran outside goppi (`"source": "external"`) has a sentence in each view: it is not a result of the comparison.
- You choose how blanks count against `max_violations`. A blank is a planned outcome that is not available. `statistics_synthesis_policy.v4` needs the field `blanks` for a limit: `count_as_failures` or `person_decides`. eosa has no default. Without the field, it stops and shows the two values and their effects. Choose before the test. eosa cannot check when the policy was written. With `person_decides`, the text says directly below the conclusion if the blanks would take the count above the limit. With either value, the same line names each timeout or other endpoint failure with its count, for example `blanks 3 (agent_timeout 3)`.
- For version 2 of the paired input, `statistics-rare` counts the observed failures and the blanks of the two arms separately, with the count for each reason. A timeout, a cost overrun, a build failure, or no acceptable answer is then an observed failure, not a blank. If the violation is the value 1, it stays a blank. For version 1 of the paired input, the output does not change.
- New contracts: `goppi_eosa.paired_binary_common_input.v2`, `goppi_eosa.paired_binary_common_result.v4`, `goppi_eosa.paired_binary_common_report.v4`, `paired_binary_cluster_result.v3`, `paired_binary_cluster_report.v3`, `paired_missingness_bounds.v2`, `rare_violation_upper.v5`, `rare_violation_upper.v6`, `judge_validity_known_label.v2`, `statistics_ledger.v9`, `statistics_synthesis_policy.v4`, `statistics_synthesis.v7`, and `evidence_error.v4`. eosa writes them only for version 2 of the paired input or version 4 of the policy. eosa 0.0.6 cannot read them.
- New contract: `evidence_error.v3`, for a policy without a permitted value of `blanks`. See [blanks and the limit](docs/contract/STATISTICS_BLANKS_V1.md).

### Changed

- Versions `0.0.x` do not keep backward compatibility (maintainer decision, 2026-12-24). This replaces the baseline that the `0.0.3` entry below describes. Policies, ledgers, records, results and commands of an earlier `0.0.x` version can stop working in a later one. Finish a review with the version that started it. [Not read any more](#not-read-any-more) lists what stopped with this version. See [Versions and compatibility](README.md#versions-and-compatibility).
- `statistics-ledger` calculates with `statistics_synthesis_policy.v1` only with the option `--for-self-improvement-gate`. The numbers and the JSON output stay the same. The text names the old rule below the conclusion. For each other test, write version 4.
- A statistics result names every reason that blocks it. Before, an unavailable outcome hid a rule that nobody asserted, for example `fixed_sample_unasserted`. `statistics-paired`, `statistics-rare`, the synthesis, and the report show all reasons. `refusal_details` also explains a method that only the counted outcomes do not permit. The conclusions and the numbers stay the same.
- `statistics-ledger` accepts a declaration without unavailable outcomes, as you write it before the run, if outcomes stay unavailable. The ledger, the synthesis, and the report show the declared and the counted numbers side by side, and all answers use the counted numbers. Before, eosa refused the results with `DECLARATION_COUNTS_MISMATCH`. A declaration that states unavailable outcomes must still match exactly.
- New contracts: `goppi_eosa.paired_binary_common_result.v3`, `goppi_eosa.paired_binary_common_report.v3`, `statistics_ledger.v6`, `statistics_ledger.v7`, `statistics_synthesis.v4`, and `statistics_synthesis.v5`. eosa writes them only for the two cases above. eosa 0.0.6 cannot read them. Goppi and eosa share version 3 of the paired result. See [common paired result version 3](docs/contract/STATISTICS_COMMON_REASONS_V3.md).
- `eosa --version` also prints a number for the installed code, for example `eosa 0.0.7 (code 3f9a1c2b7d04)`. The number changes when one file of `eosa` or `eosa-core` changes, also after the installation. It is `unknown` when a package file is missing or added, or when the installation record cannot name the running code, for example in an editable installation. Scripts that compare the full line must change. `eosa-mcp --version` does not change. See [installed code number](docs/GUIDE.md#installed-code-number).
- `audit-trajectory` says why it cannot tell if the two versions had the same conditions. If the `comparability` of a pair is `unknown`, it prints a note on stderr with each cause, the number of pairs, and the next step. Before, the example of `goppi try` gave `unknown` for all pairs without a cause in plain words. The report on stdout, the states, and the exit code do not change. Scripts that put stderr and the JSON in one file with `2>&1` must keep them apart.
- Faster first command on macOS: `eosa` loads SciPy only when a statistics calculation needs it. After an installation, macOS checks each new native library when a program first loads it, and before, every command waited for the libraries of SciPy and NumPy, also `eosa --version` and `eosa audit-trajectory`. The first command that calculates an exact limit, for example `statistics-rare`, still has this wait. If it takes more than two seconds, eosa names the reason on standard error, only if standard error is a terminal. The results and the JSON do not change.
- `statistics-select` human output (`--human` and `--view summary`) now notes that `compare_versions.harm_margin` applies only when outcome value 1 means correct (`one_means: "pass"`), and points `one_means: "bad_event"` tests to `violation_rate.max_violations`. The JSON output and selection schemas do not change.

### Fixed

- `statistics-ledger` names the result contracts that it accepts when it refuses a result with `UNSUPPORTED_RESULT_SCHEMA`. Before, `schema_failure.expected` named `evidence_result.v1` and `evidence_result.v2`, which it also refuses.

### Known limits

- `check-result` calculates the result again from the outcomes that goppi recorded. It does not show that the run happened, and it never authorizes a merge.
- eosa does not read the preview format v3 or a staged external exchange of Goppi.
- No conclusion of eosa is an approval. A person makes the decision.
- The report of `render-report` and the statistics report guide are in Korean.
- If the recorded value 1 means a bad event, `statistics_synthesis_policy.v1` (the old policy of the self-improvement gate) can give the opposite conclusion without a warning: fewer bad events can give `reject`, and more bad events can give "no harm found". **If 1 is a bad event, use policy version 4** (`statistics_synthesis_policy.v4`) with version 2 of the paired input and `one_means: "bad_event"`. Version 4 refuses the comparison and names the criterion to use: `violation_rate.max_violations`.
- Limits of Goppi 0.0.7, not of eosa:
  - The self-improvement gate does not measure `catastrophe_absence` (no critical failure) and `selection_validity` (the candidate was chosen before the test), but it counts them as passed. Check both yourself before you accept a candidate.
  - The self-improvement gate does not find a test that failed because Pi could not open a broken image file. It can send such a run to a person as an improvement. Check the image files of your cases before the run.
  - The self-improvement gate also does not find a test that stopped at the output limit (`stdout_bytes`) because of a large image. Look at `limit_stops` in the output of `goppi gate --json` before you accept a candidate.
  - On macOS, the commands that Codex runs in the example `examples/external-submission` can read and change other files in `/var/tmp`. Do not keep files there that the agent must not see, and do not set `TMPDIR` to a directory in it. The README of the example has this warning.
  - The safety check of a proposal does not refuse a shell command in a list without quotation marks, for example `[bash, -c, ls]`. The check does not run the proposal. You must review each proposal yourself before a run uses it, so look for such lines.
  - In a baseline run and in a comparison, Goppi does not send an instruction that starts with `@` to Pi, because Pi can read it as a file name. With and without Docker, the run stops at this case with the cause `instruction_unrepresentable`, and starts no later case. The cases before it can have a cost. Before you start, find such instructions and start them with a different character. `goppi task run` does not have this limit: it sends a text that starts with `@` to the model as text.

### For developers of eosa

- The release pin in `fixtures/conformance/goppi-execution-v2/pins.json` names [Goppi 0.0.7](https://github.com/ntts9990/goppi/releases/tag/v0.0.7), source commit `8f6f1182272c19b3042483e03ed192119b5db192`, and tarball SHA-256 `4dea898741df7cb975a9b0d495fb153379fc28903dcb49338d8db2687da6c981`. The earlier release pins are in `release_history`.
- The copy of the exchange contract in `fixtures/conformance/goppi-exchange-contract` is version `1.3.0`. Since `1.1.0`, it adds version 3 of the common paired result and report, the paired exchange v4, version 2 of the paired input, and the external paired exchange. The gate reads each new example with the eosa commands.
- Release checks: `scripts/goppi_release_pin.py refresh` now requires `--contract` to store Goppi's `contract.json` index beside `fixtures/conformance/goppi-execution-v2/pins.json` and record `exchange_contract_path` and `exchange_contract_sha256` under `release`. The `publish.yml` build job runs `scripts/goppi_release_pin.py check --mode exchange-contract` offline before PyPI approval to verify that `fixtures/conformance/goppi-exchange-contract/` matches its `pins.json` and still contains every file, schema, format, and example of the pinned Goppi contract (allowing newer contract versions and extra `facts` keys).
- The steps in [CONTRIBUTING.md](CONTRIBUTING.md#producer-compatibility) for a candidate fixture export format v2 from a run of the self-improvement gate, because Goppi writes the run of `goppi try` only in format v4.
- The packages are built with uv and `uv_build` 0.14.0, and a test checks the archive format of each sdist.

## 0.0.6

- Released on 2026-12-24. eosa and eosa-core 0.0.6 ship together. eosa requires eosa-core>=0.0.6,<0.0.7.

### What you can do now

- See before a run what your number of cases can show: `eosa statistics-select --input declaration.json --view summary`
- Record the results of a run in one ledger: `eosa statistics-ledger --declaration declaration.json --result result.json --json`
- Get one conclusion, `reject` or `needs_human_review`: `eosa statistics-ledger --ledger ledger.json --policy policy.json --view summary`
- Write a report for a person: `eosa render-report --selection selection.json --synthesis synthesis.json --ledger ledger.json --format html`
- Check a judge with cases that have known labels: `eosa statistics-judge --input paired.json --groups groups.json --policy judge-policy.json --json`
- See the time, the tokens, and the cost of all planned runs: `eosa statistics-cost --input runs.json --json`
- See the tokens and the cost of each case of a Goppi baseline: `eosa audit-baseline --exchange DIR --view usage --json`

### New: statistics from a plan to a report

- New command: `statistics-select` selects statistics methods from a shape-only declaration before any result exists. The declaration names goals, the measurement kind, the design structure, and sample counts. The command refuses a declaration that contains result values. The decision table for a v1 declaration registers only `statistics-paired`, `statistics-bounds`, `statistics-rare`, and the case-by-repeat method of `statistics-ledger`. Other goals get the refusal code `NO_REGISTERED_METHOD`. See [statistics method selection v1](docs/contract/STATISTICS_SELECTION_V1.md).
- New contracts: `statistics_selection_input.v1` and `statistics_selection.v1`.
- `statistics-select` says before the run what the declared number of cases or groups can show. For `compare_versions`, `no_change_preview` gives the largest regression that stays possible if no pair changes, for example 52 percentage points for 6 pairs. It also gives the number of unchanged pairs for a margin of 5, 10, 20, and 30 percentage points (86, 42, 20, and 13). For a margin of 0, no number of unchanged pairs is enough. For `violation_rate`, `zero_count_preview` gives the violation rate that stays possible after a count of zero. It also gives the number of planned cases as `limit_cannot_be_exceeded_from`: a `max_violations` of this number or more tests nothing, and the finding is then `undetermined` with `LIMIT_CANNOT_BE_EXCEEDED`. If the cases are not independent, or the dependence is unknown, the output has a reason and no number. More than 7812 pairs get a reason and no limit, because the paired method cannot calculate them. The previews are information only. They do not change the selection, and a ledger does not record them. The human view shows the same numbers as sentences. See [what the declared number of cases can show](docs/contract/STATISTICS_SELECTION_V1.md#what-the-declared-number-of-cases-can-show).
- `statistics-select` accepts two more declaration versions. `statistics_selection_input.v2` declares the dependence between cases, the number of clusters, and planned strata. `statistics_selection_input.v3` declares a cost and time measurement. Each version has its own decision table. The v1 declaration keeps its table. New contracts: `statistics_selection_input.v2`, `statistics_selection_input.v3`, `statistics_selection.v2`, and `statistics_selection.v3`. See [design declarations v2](docs/contract/STATISTICS_DESIGN_V2.md).
- New command: `statistics-ledger` records the results of the selected methods in one ledger and writes a deterministic synthesis from that ledger. Each ledger entry keeps the result of `statistics-paired`, `statistics-bounds`, or `statistics-rare` unchanged, with its input identity, method version, and randomness. The synthesis conclusion is `reject` or `needs_human_review`; the contract has no approval value. `needs_human_review` always includes `HUMAN_DECISION_REQUIRED`. The existing statistics commands keep their output. See [statistics ledger and synthesis v1](docs/contract/STATISTICS_LEDGER_V1.md).
- New contracts: `statistics_ledger.v1`, `statistics_synthesis_policy.v1`, and `statistics_synthesis.v1`.
- The synthesis has the member `evidence_state` with four values: `criteria_not_met`, `evidence_insufficient`, `criteria_met`, and `no_criterion_registered`. It separates the causes of `needs_human_review`. The first line of the summary, the line before the JSON in the default view, and the `Recorded conclusion` line of a report show its sentence. The text views also show the registered margin next to the finding of `compare_versions`. For `reject`, the line also names each failed goal, for example `Failed: violation_rate (above the limit).` For met criteria, it names each met goal and the number of planned cases, for example `Met: violation_rate (not above the limit, 1 planned case).` `criteria_met` is not an approval. A goal without a criterion has the code `NO_CRITERION_REGISTERED`. If the policy registers a criterion for a goal that the declaration does not have, the state is `evidence_insufficient` with the code `CRITERION_WITHOUT_GOAL`. A rejection also names this gap in its text.
- The synthesis decides `compare_versions` with an interval from the recorded pair counts. If the units are independent and their number was fixed before the run, its coverage is at least 95%, and each wrong finding has a probability of 2.5% or less. These limits do not apply if the operator looks at the results during the run and then decides when to stop. The bootstrap interval stays as a description. If there are too few independent units, the finding is `undetermined` with `INSUFFICIENT_INDEPENDENT_UNITS`, and the evidence does not decide the question of the margin. The report gives the smallest numbers of units for three outcomes: every case changes to pass, no case changes, and every case changes to fail. A cost or time finding needs an interval with at least 95% coverage, or 97.5% for each of two registered caps. A violation, cost, or time finding needs the candidate arm. If nobody asserted that the units are independent, a missing outcome does not hide this, and no violation finding follows. See [paired decision interval](docs/contract/STATISTICS_LEDGER_V1.md#paired-decision-interval).
- A goal that compares a count or an interval with a registered limit has its own findings: `limit_exceeded` and `limit_not_exceeded`. Its codes are `VIOLATIONS_ABOVE_LIMIT`, `COST_TIME_ABOVE_LIMIT`, and `INTERVAL_CROSSES_LIMIT`. `harm_established` and `no_harm_found` are only for `compare_versions` with a harm margin. A candidate with more violations than the limit that was registered before the test gets `reject`, also if the baseline has the same count or more. A cost or time interval above its limit also gives `reject`. `limit_not_exceeded` says only that the count is within the limit. It does not say that the violation rate is low. A limit equal to or above the number of planned cases tests nothing, so the finding is `undetermined` with `LIMIT_CANNOT_BE_EXCEEDED`.
- The goal row of `violation_rate` has `limit_counts`: the violations of the candidate, the violations of the baseline, the registered limit, and the planned cases. The text is, for example, `Limit exceeded. Candidate: 3. Baseline: 20. Registered limit: 1. Planned cases: 20. Counted outcome value: 0.` eosa calculates the baseline count only from results in the ledger. Without such a result the field is `null`, and the text says `Baseline: not in the ledger`. eosa does not test the difference of the two counts. The synthesis refuses a ledger with `PAIRED_COUNTS_MISMATCH` if the paired result and the violation result give an impossible count for an arm. If the ledger also has the missingness bounds, only one count is possible for each number of unavailable outcomes.
- `statistics-ledger --run-statement FILE` records what the operator states about a run: if the plan was followed, and how often the changed code ran. eosa does not check the statement. The new optional member `run_statement` of each ledger version keeps it, and the new optional member `run_statements` of each synthesis version shows it with the codes `PLAN_NOT_FOLLOWED` and `CHANGED_CODE_DID_NOT_RUN`. The summary and `render-report` show it directly after the conclusion. If the changed code did not run, they say `These results say nothing about the effect of the change.` If the plan was not followed, they say when the stated coverage and error limits may not apply. The statement changes no finding, conclusion, reason, evidence state, or exit code. Without a statement, the outputs do not change. `render-report` shows the texts of the operator only with `--local`. New contract: `statistics_run_statement.v1`. See [run statement](docs/contract/STATISTICS_RUN_STATEMENT_V1.md).
- New command: `render-report` writes a Markdown or HTML report from a stored synthesis, its selection, and its ledgers. It refuses a selection or a ledger that does not match the synthesis. Without the trusted digest in `--synthesis-sha256`, eosa accepts another valid synthesis of the same ledger. It also accepts a synthesis that somebody changed, if its digest was calculated again. With the trusted digest it refuses both, and the report says if a trusted digest was given. If the synthesis binds a `pair-binary` result and that file is not given, the report says so in each affected section. `statistics-ledger --report-ready` makes the bound synthesis. See the [statistics report guide](docs/REPORT_GUIDE.md).
- `statistics-ledger --explain-refusals` adds the current value, the requirement, and the next action for each refused method to the synthesis. The synthesis contracts have the new optional members `refusal_details` and `report_binding`. Without `--explain-refusals` or `--report-ready`, the synthesis does not contain them.
- `statistics-ledger --case-repeat` computes the case-by-repeat variance components and coefficients for one balanced score table (profile `case-repeat-reliability`). The decision table selects it for `judge_reliability` when the score is binary or continuous, `runs` is 2 or more, and `planned_cases` is 12 or more. Otherwise it gives `INSUFFICIENT_RUNS`, `INSUFFICIENT_CASES`, or another refusal code. The ledger records its result next to the paired results. The synthesis shows its values and makes no finding for it. New contracts: `statistics_case_repeat_input.v1` and `statistics_case_repeat_reliability.v1`. See [case-by-repeat method](docs/contract/STATISTICS_CASE_REPEAT_METHOD.md).
- Narrow multiverse: the synthesis policy can declare 2 to 8 analysis choices. Each choice is its own ledger. `statistics-ledger --ledger A --ledger B --policy P` gives one synthesis (profile `multiverse-synthesis`). `reject` needs the same failed criterion in every choice. If a goal finding changes with the choice, the conclusion is `needs_human_review` with `MULTIVERSE_UNSTABLE`. The policy can also declare a Holm test family over the paired test of the choices. The report gives the adjusted p-values; the conclusion rules do not use them. See [statistics ledger and synthesis v1](docs/contract/STATISTICS_LEDGER_V1.md#multiverse).
- `statistics-ledger` records these results in new ledger versions: `statistics_ledger.v3` for a v2 declaration, `statistics_ledger.v4` for cost and time, and `statistics_ledger.v5` for a checklist table with `--checklist`. A v5 ledger needs the same table file again for its synthesis. Their syntheses use `statistics_synthesis.v2` and `statistics_synthesis.v3`. Cost and time limits use `statistics_synthesis_policy.v2`.

### New: other commands

- New command: `project-checklist` projects one declared run-by-item table to common evidence, a run inventory, and, for a two-arm table, a paired input with its groups file. A planned cell that a run left out stays missing. A ledger with a checklist table gives no finding for `compare_versions`. New contracts: `checklist_table.v1` and `checklist_projection.v1`. See [checklist table v1](docs/contract/CHECKLIST_TABLE_V1.md).
- New command: `statistics-judge` compares recorded decisions with declared known-good and known-bad cases. It reports specificity and sensitivity for each arm, unavailable cases, and the cases in which both arms were wrong. New contracts: `judge_validity_policy.v1` and `judge_validity_known_label.v1`. See [known-label measurements](docs/contract/STATISTICS_KNOWN_LABEL_V1.md).
- New command: `statistics-cost` summarizes completion, acceptance, elapsed time, human touches, tokens, and cost over all planned runs. A recorded zero and a missing value stay separate. `cost_amount` is a decimal amount in the declared currency, for example `0.0042` USD. `run_elapsed_ms` is the time until the run finished or stopped, and the summary gives its count, median, and maximum. Only repeat 0 of each case is used, and `additional_repeat_slots_excluded` counts the other repeat slots. New contracts: `statistics_cost_time_input.v1` and `statistics_cost_time_summary.v1`. See [cost and time statistics](docs/contract/STATISTICS_COST_TIME_V1.md).
- `capabilities --schema-version v2` lists all installed commands. The default catalog stays `capabilities.v1`. It does not list `project-checklist`, `statistics-judge`, `statistics-cost`, and `render-report`. New contract: `capabilities.v2`.

### Changed

- `statistics-paired --make-policy` generates a reproducible v1 policy using an explicit seed or the bytes of a shape-only declaration. Paired policy errors give a more specific reason and a field location when known. Generating policies leaves assumptions false unless the operator asserts them.
- `statistics-paired`, `statistics-bounds`, `statistics-rare`, `statistics-select`, and `statistics-ledger` accept `--view summary` for concise human output and `--human` as an alias for the default human format. `statistics-paired --include-mc-resolution` emits a v2 result and report for measured Monte Carlo tests. A ledger with such a result is a v2 ledger. Plain `--json` retains its existing output. See [optional common paired statistics](AGENT_USAGE.md#optional-common-paired-statistics).
- A measured paired result shows the cases with the same outcome in the two versions next to the changed cases, for example `Fail to pass: 2. Pass to fail: 0. Both failed: 4. Both passed: 0.` The summary of `statistics-paired`, the summary of the synthesis, and the reports use the same words. They also show the number of unavailable outcomes for each reason. A grouped paired result does not record the number of cases that failed in the two versions, so its text cannot show it. If the smallest number of units for a finding is above 7,812, the text says that `statistics-paired` accepts at most 7,812 cases.
- `statistics-paired --groups` measures cases that belong to declared clusters. It resamples whole clusters, and `--make-policy` generates the cluster policy. The result states that the coverage of its interval is not established for the design. The synthesis gives no finding for `compare_versions` from it: with a registered margin, the goal is `undetermined` with `GROUP_OUTCOMES_NOT_RECORDED`. New contracts: `statistics_case_groups.v1`, `paired_binary_cluster_policy.v1`, `paired_binary_cluster_result.v1`, and `paired_binary_cluster_report.v1`. See [grouped paired measurement](docs/contract/STATISTICS_CASE_GROUPS_V1.md).
- `statistics-rare` accepts `rare_violation_policy.v2` with `--groups`. It measures one stratum or all planned cases, and it reports the case violation rate separately from the share of clusters with a violation. The result is `rare_violation_upper.v2`. The v1 policy keeps its result.
- Baseline commands accept the Goppi runner profiles `pi_1_8_0` and `claude_code_2_1_341_native`. eosa 0.0.5 refused these exports with `BASELINE_PROFILE_INVALID`.
- `audit-baseline --view usage` shows the tokens and the cost of each case, with the source of each cost. It accepts cases with known tokens and an unknown cost. eosa gives a cost total only if each cost is known, complete and from the same source. If not, it gives the reason. It never counts an unknown cost as 0. New contract: `goppi_baseline_usage.v1`. The default `audit-baseline` output does not change. Each baseline command now refuses an exchange if its cost total differs from its cases or claims a source that they do not have. No released version of Goppi writes such an exchange. See [the tokens and the cost of each case](AGENT_USAGE.md#see-the-tokens-and-the-cost-of-each-case).
- Paired trajectory review accepts the thinking level source `not_sent` with a `null` level. It means that Goppi put no thinking level in the request. It does not mean that the model did no reasoning, because a harness extension can put a level in the request itself. The review adds the limit `thinking_level_not_sent_by_goppi_model_reasoning_unknown`. The v4 versions of `goppi_trajectory_review`, `goppi_trajectory_outcome_actions`, `trajectory_record`, and `trajectory_record_read` add these values without a new contract version. Validators that use an earlier copy of these schemas can reject results with these values.
- Paired trajectory review warns about `openai_compatible` exports from Goppi 0.0.5 or earlier with the limit `declared_thinking_level_not_sent_by_goppi`. Those exports declare a level that Goppi did not send. The export gives its version itself, and eosa does not verify it. A default level gets the limit with every version, because Goppi never sends it to this provider.
- Paired trajectory review accepts a Goppi export whose split salt a person supplied (`human_supplied`). eosa 0.0.3 to 0.0.5 refused these exports with `TRAJECTORY_BINDING_MISMATCH`. The export must carry the limit `split_salt_guessable`; if it does not, eosa refuses it. The v4 versions of `goppi_trajectory_review`, `goppi_trajectory_outcome_actions`, `trajectory_record`, and `trajectory_record_read` add this combination without a new contract version. A validator that uses an earlier copy of these schemas can reject results with it.
- `AGENT_USAGE.md` starts with a short section for an agent that has a finished evaluation file: what to install, which command to use for each kind of file, and how to read the result. The two READMEs tell an agent to read it before it starts.
- The publish workflow uploads each `eosa` and `eosa-core` file with a PEP 740 attestation. Each publish job signs its own files with its Trusted Publishing identity through `astral-sh/attest-action`. Before it publishes the GitHub Release, the workflow requires an attestation on PyPI for each file, from this repository, `publish.yml`, and the project environment. Earlier versions have no attestations because `uv publish` uploads only attestation files that already exist, and no step made them. See [SECURITY.md](SECURITY.md#verify-a-release-from-pypi) for how to verify a file.

### Fixed

- `audit-run --goppi-grounded-pilot-exchange` no longer refuses a correct export because of the last digit of a sum. eosa 0.0.3 to 0.0.5 refused such an export with `GOPPI_EXCHANGE_COUNT_MISMATCH`, for example ten runs of 0.001 USD, because Goppi and eosa add in different ways. The total time and the total cost must now agree with the rows to a relative difference of 1e-9. eosa still refuses a larger difference, and all counts, states, identifiers, and digests must be equal.
- `records replay-measure` no longer gives `mismatch` because of the last digits that another computer calculates, for example for a macOS record on Linux. `match` now means that `directional.e_upper`, `directional.e_lower`, and `diagnostics.brier.value` agree to a relative difference of 1e-9, and that all else is equal. Each other change is still a `mismatch` or a refusal, and a stored decision that is not the calculated decision is always a `mismatch`. A correct record from another computer can still give `mismatch` if an e-value is almost equal to the threshold. The output is now `measurement_replay.v2`. It adds the rule and `canonical_bytes_equal` to `comparison`. `canonical_bytes_equal` is `false` if the results are not equal to the last byte, also for a `match`. The other members, their names, and the exit codes do not change, but a script that checks the `schema` value must accept v2. See [measurement replay](STORAGE.md).

### What you must do

- Goppi 0.0.6: use eosa 0.0.6. eosa 0.0.5 or earlier refuses a paired v2 export that has the new value `not_sent`. Goppi 0.0.6 writes this value for a Pi run at an OpenAI-compatible endpoint if it sent no thinking level.
- Goppi exchange format v3 is a preview, and eosa 0.0.6 does not read it. Export with the format v1 or v2.
- If eosa 0.0.5 refused a correct Goppi export with `GOPPI_EXCHANGE_COUNT_MISMATCH`, or gave `mismatch` for a correct record from another kind of computer, run the same command again with eosa 0.0.6. eosa now accepts numbers that differ only in the last digits.
- A script that checks the `schema` value of `eosa records replay-measure` must accept `measurement_replay.v2`.

### Known limits

- eosa checks the outcomes that Goppi recorded and applies its own rules to them. It does not calculate the result of Goppi again.
- The conclusion of `statistics-ledger` is `reject` or `needs_human_review`. There is no approval. A person makes the decision.
- The statement in `statistics-ledger --run-statement` and the independence of the cases are declarations of the operator. eosa does not check them.
- The report of `render-report` and the statistics report guide are in Korean.

### For developers of eosa

- The release pin in `fixtures/conformance/goppi-execution-v2/pins.json` names [Goppi 0.0.6](https://github.com/ntts9990/goppi/releases/tag/v0.0.6), source commit `034895ee1aefb531eb7e990cd2a4dcdf108c9cc5`, and tarball SHA-256 `5bed17fe73e32bd85f4e488491903d067128a54c9a767f44d539f0136e133a2a`. The earlier release pin moves to `release_history`.
- Goppi and eosa have one exchange contract, version `1.1.0`. It records the schemas, examples, and SHA-256 of seven formats that Goppi and eosa both handle. `fixtures/conformance/goppi-exchange-contract` is a copy that one digest pins, and `scripts/import_goppi_exchange_contract.py` imports it. A new gate reads each example with the eosa commands and compares the result with the recorded facts. It fails if eosa reads a format differently, or if an eosa schema in the contract changes. Two v2 formats have an extended schema for new values. An export without the new values keeps its base schema and its bytes. eosa refuses an export if its `schema.json` and its values do not agree. eosa 0.0.5 or earlier refuses each export with a new value.
- The `candidate` profile of the installed pair check selects its fixture by version. It uses the one `goppi-execution-v2-candidate-*` fixture whose own `pins.json` names the candidate version, so a new Goppi release needs a new fixture and no script change. An unknown version, a missing or invalid record, or two fixtures for one version stops the check before installation. The command line and the report format do not change. [CONTRIBUTING.md](CONTRIBUTING.md#producer-compatibility) gives the steps to add a fixture.
- New pure functions for planned statistics. `eosa.instrument.evidence.generalizability` estimates variance components for a balanced case-by-repeat table from expected mean squares. It supports a crossed design (`case_x_repeat`) and a nested design (`repeat_within_case`), and it gives the generalizability and dependability coefficients. `eosa.instrument.evidence.multiplicity.holm_adjust` applies the Holm adjustment to one planned family of p-values. Invalid input gives a fixed refusal code. [Case-by-repeat method](docs/contract/STATISTICS_CASE_REPEAT_METHOD.md) gives the rules, including the rule for negative estimates.
- New synthetic reference fixtures in `fixtures/conformance/statistics-gtheory-v1`. They record R 4.5.2 ANOVA and lme4 2.0.1 REML variance components and `stats::p.adjust(method = "holm")` values. The tests compare the variance components with the lme4 values within an absolute tolerance of 1e-7, and the Holm values exactly. When an ANOVA estimate is negative, the tests compare the lme4 boundary fit with the closed-form boundary solution. `scripts/statistics-gtheory-r-reference.R` makes the fixtures again. R and lme4 are not necessary to install or test eosa.

## 0.0.5

- Released on 2026-12-18. eosa and eosa-core 0.0.5 ship together. eosa requires eosa-core>=0.0.5,<0.0.6.
- Goppi and eosa use the same release version. The release pin in `fixtures/conformance/goppi-execution-v2/pins.json` names Goppi 0.0.5, source commit `5ce238831f7bce36babcd842f6a0ce876c3b71c4`, and tarball SHA-256 `4d578d138445ebc0e6cd358e0fc3eaba1f9a27d8b5f23ce4ade1818098111513`. The 0.0.4 release pin moves to `release_history`. The fixture member hashes, the fixture tarball hash, and the 0.0.4 fixture producer record do not change.
- New dependency: eosa requires `scipy==1.18.1`. This exact pin can conflict with another SciPy version in the same environment. Use a separate environment, for example `uv tool install`.
- New commands: `statistics-paired` computes optional common paired statistics under the [fixed common policy](docs/contract/STATISTICS_COMMON_POLICY_V1.md). It reads explicit input or one stage and split of a complete Goppi v2 exchange. The Goppi exchange input also needs the Goppi executable (`goppi_executable`) as the offline verifier. Give it with `--goppi-executable`, or eosa uses `goppi` on `PATH`. `statistics-bounds` bounds missing planned paired outcomes and keeps the observed values. `statistics-rare` computes an exact one-sided upper limit for a declared rare violation. `statistics-bounds` and `statistics-rare` accept the same Goppi v2 exchange profile. `pair-binary` keeps its policy and result meaning. See [optional common paired statistics](AGENT_USAGE.md#optional-common-paired-statistics).
- New contracts for these commands: `goppi_eosa.paired_binary_common_input.v1`, `goppi_eosa.paired_binary_common_policy.v1`, `goppi_eosa.paired_binary_common_result.v1`, `goppi_eosa.paired_binary_common_report.v1`, `paired_missingness_bounds.v1`, `rare_violation_policy.v1`, and `rare_violation_upper.v1`.
- Paired trajectory review accepts the Goppi runner profile `claude_code_2_1_341_native`. The runner provider must be `claude_code`, and the thinking level fields must be null. The existing v3 and v4 versions of `goppi_trajectory_review`, `goppi_trajectory_outcome_actions`, `trajectory_record`, and `trajectory_record_read` add this profile without a new contract version. Validators that use an earlier copy of these schemas can reject results with this profile.
- `eosa_core` bundle verification accepts only LF or CRLF line endings in `manifest-sha256.txt`. Other separators, such as CR alone or U+2028, now give `MANIFEST_MISMATCH`. The standalone verifier in `packages/eosa-core/build/verify.py` also rejects archive member names with leading or trailing white space, a trailing dot, one of the characters `<>:"|?*`, or a nonprintable character.
- The publish workflow checks the committed Goppi release pin before PyPI approval. Before it publishes the GitHub Release, it checks the public npm Goppi tarball against the same pin. See [Goppi release pin](docs/release/GOPPI_PIN.md).
- The publish workflow uploads to and publishes the GitHub Release draft by the release id that the create call returns. A rerun of the release job does not write to a Release that is already public.
- `fixtures/examples/goppi-paper-p0` adds a synthetic evidence example. Its offline check verifies identifiers, run states, missing outcomes, error reasons, and batch timing against pinned synthetic Goppi exports.
- Input errors for six formats name fixed fields and expected values without source data.
- Breaking: error output on stderr and agent tool errors use `evidence_error.v2`. `ingest` and `project` errors use `instrument_error.v2`. In v2, `schema_failure` can accompany seven existing manual-check reasons, not only `SCHEMA_VALIDATION_FAILED`. Validators and callers that require `evidence_error.v1` or `instrument_error.v1` on stderr must accept the new versions.
- Saved record diagnostics keep `evidence_error.v1` without the new field details. `evidence_error.v1`, `instrument_error.v1`, and the 15 record contracts that embed `evidence_error.v1` return to their bytes before the field details were added. The `baseline_record.v2` description still names `evidence_error.v1` for stderr; read it as `evidence_error.v2`.
- The installed pair check has two profiles. The default profile keeps the pinned exchange and tarball check and now requires Goppi, eosa, and eosa-core to share major.minor, so Goppi 0.0.4 with eosa 0.0.5 still passes. The `candidate` profile uses a separate 0.0.5 exchange and requires `--candidate-pins`, the exact candidate version for all three packages, and matching tarball, record, and fixture hashes. Argument-caused refusals use `next_action: CORRECT_ARGUMENTS`.

## 0.0.4

- eosa and eosa-core 0.0.4 ship together. eosa requires eosa-core>=0.0.4,<0.0.5.
- `audit-authoring` checks public Goppi evalset authoring exchanges and returns a typed result. Private draft contents remain outside the exchange.
- The execution.v2 conformance fixture matches Goppi source commit `87f2b17d51e3e616e92ea1c881d1268786e99f06`. `pins.json` records its 0.0.4 tarball SHA-256.
- `fixtures/conformance/goppi-execution-v2/pins-v0.0.3.json` retains the published 0.0.3 pin. Frozen trajectory records and the earlier v1 pin remain unchanged.

## 0.0.3

- Compatibility baseline (maintainer decision, 2026-12-14): `0.0.3` is the first
  specification for which forward compatibility is maintained for both `eosa`
  and `goppi`. Compatibility with and migration from earlier specifications and
  records (including `0.0.2` and Pi `1.5.0` records) are outside the
  compatibility guarantee.
- Distributions are `eosa` and `eosa-core`, released together at `0.0.3`; the app
  requires `eosa-core>=0.0.3,<0.0.4`.
- eosa 0.0.3 cannot read 0.0.2 native evidence inputs. It also cannot read or
  verify existing 0.0.2 native acceptance seals. Native inputs use
  `eosa.evidence-bundle` `v1` with payload schema `eosa.evidence-bundle.v1`.
- Canonical JSON is identified as `eosa-canonical-json/v1`. The receipt predicate
  is `urn:eosa:contract:receipt.v1` (required by both `receipt.v1.schema.json`
  and `eosa_core.receipt.build_statement`, so 0.0.2 receipts using
  `https://underwrite.dev/receipt/v1` no longer validate). Measurement semantics,
  ordered case inventory, declared claims, and regression case digests use eosa
  domains. Re-export native inputs and regenerate their dependent hashes,
  policies, claims seals, receipts, and regression case IDs. Keep 0.0.2 artifacts
  with the tooling that produced them. Unchanged raw bytes and untagged canonical
  values retain their SHA-256 digests. See
  [contract migration](CONTRACT_MIGRATION.md#003-native-identity-break).
- Development evaluation formats and current conformance pin schema labels use
  the eosa namespace.
- `evidence_error.v1` adds optional `schema_failure` and `count_mismatch` details
  for input schema refusals and analyzed-result item-count mismatches. The former
  identifies a contract-declared path, keyword, and bounded expected constraint;
  the latter reports the declared count and actual item length. Input values and
  input-chosen member names remain private. Existing error fields and errors
  without these details retain their meanings and bytes. The 15 composed record
  and trajectory-read schemas that embed `evidence_error.v1` are updated to match.
- `pair-binary` now lists all assumptions declared `false` in
  `assumptions.declared_false`, even when a missing inventory, an incomplete
  primary cohort, or too few primary cases determines the `not_measured` reason.
  Once those checks pass, a false assumption yields `ASSUMPTIONS_DECLARED_FALSE`.
  An assumption left out of the policy is still rejected as `INVALID_INPUT`
  (exit 2). `paired_binary_evidence.v1`, `paired_review.v1` and
  `paired_review_summary.v1` add the new reason value; `declared_false` is
  optional in the schema, and `ASSUMPTIONS_NOT_DECLARED` stays valid, so reports
  from 0.0.2 still validate. Both review schemas require a null reason for
  `measured` and a listed reason for `not_measured`. When present,
  `declared_false` must list exactly the assumptions declared `false`. Reports
  using `ASSUMPTIONS_NOT_DECLARED` must omit that field. In every report,
  `measured` requires all three assumptions declared `true`, and
  `ASSUMPTIONS_NOT_DECLARED` requires at least one declared `false`, as eosa has
  always produced. Because the paired report gains a field, its digest and the
  `paired_evidence_ref.digest` that `review-pair` binds change for the same
  input and policy.
- `paired_binary_input.v1` accepts `missing_reason: "abstained"` for a slot
  whose verifier ran but deliberately withheld a verdict, so it is no longer
  folded into `verifier` (the verifier failed to produce a verdict). The slot
  stays missing, never a zero. `paired_binary_evidence.v1` and the partition
  groups of `paired_review.v1` report it as `missing_by_reason.abstained`; the
  count is optional in the schema, so reports from 0.0.2 still validate. Current
  reports always include it, so the paired report digest, and the
  `paired_evidence_ref.digest` that `review-pair` binds, change for the same
  input and policy. AGENT_USAGE documents how `evidence_result.v1` availability
  maps to `missing_reason`.
- Strict-consumer compatibility: consumers validating against pinned 0.0.2 schemas
  (which use `additionalProperties: false` and closed enums) will reject every
  0.0.3 `paired_binary_evidence.v1` and `paired_review.v1` report (which always
  emit `assumptions.declared_false` and `missing_by_reason.abstained`), reject
  `paired_review_summary.v1` when `reason` is `ASSUMPTIONS_DECLARED_FALSE`,
  reject `paired_binary_input.v1` using `missing_reason: "abstained"`, reject
  `evidence_error.v1` (and composed record/read schemas embedding it) when
  `schema_failure` or `count_mismatch` is present, and reject trajectory review,
  outcome-actions, verifier-response, or record/read outputs carrying the new
  `pi_1_8_0` / `native_pi_1_8_lifecycle.v1` profile pair. Update pinned schemas
  to 0.0.3 before validating 0.0.3 outputs.
- Companion Goppi Pi 1.8.0 trajectory support: `goppi_trajectory_review.v3`/`.v4`,
  `goppi_trajectory_outcome_actions.v3`/`.v4`,
  `goppi_trajectory_verifier_response.v2`/`.v3`, `trajectory_record.v3`/`.v4`,
  and `trajectory_record_read.v3`/`.v4` add Goppi runner profile `pi_1_8_0`
  mapped to capture profile `native_pi_1_8_lifecycle.v1` while leaving
  `evidence_result.v1`/`.v2` and frozen historical v1/v2 trajectory contracts
  unchanged. `fixtures/conformance/goppi-execution-v2` is synchronized to the
  verified Goppi 0.0.3 Pi 1.8.0 release-candidate fixture bytes and tarball
  digest (`e5536001be3aa65167816e9bc94a770c0b1bb999b0a6da472e4070d664fcc6cd`,
  snapshot tree digest
  `sha256:8b428b438022a54cf38bfe82897935ec1c8acc0fc5e34ab7495c2ce5e9217dfe`).
  `fixtures/conformance/goppi-operator-answer-exchange` retains the published
  Goppi 0.0.2 source commit pin (all five members are byte-identical), and
  public npm install guidance remains `@ntts9990/goppi@0.0.2` until Goppi 0.0.3
  is merged and published.
- Release automation and documentation updates since 0.0.2: `v*` tag releases
  now verify PyPI and GitHub Release asset SHA-256 digests (`RELEASING.md`),
  READMEs are restructured with `docs/GUIDE.md` and `docs/GUIDE.ko.md`, and
  Goppi handoff instructions point at the published npm package.

## 0.0.2

- First release of **eosa**. Its release number matches goppi (goppi 0.0.2 ↔ eosa 0.0.2).
- Distributions are `eosa` and `eosa-core`, released together at the same
  version; the app requires `eosa-core>=0.0.2,<0.0.3`. Commands are `eosa` and
  `eosa-mcp`, imports `eosa` and `eosa_core`, MCP tools `eosa_*`, contract IDs
  `urn:eosa:contract:*`, and `EOSA_SIBLINGS_ROOT`.
- `eosa --version` and `eosa-mcp --version` print the installed version.
  `eosa-mcp --help` prints a short usage note and exits without serving; other
  arguments to `eosa-mcp` are usage errors (exit 2), and starting it with no
  arguments serves stdio as before.
- The Goppi conformance fixtures are pinned to the goppi 0.0.2 release candidate
  (maintainer decision (2026-12-08)): the operator-answer exchange members are Goppi's
  own bytes again, including the `evidence_result.v1` schema it now exports, and
  the execution.v2 fixture names the `@ntts9990/goppi` 0.0.2 tarball digest. A
  fixture whose `SOURCE.md` names a different source commit than its `pins.json`
  now fails the fixture provenance gate.
- The development-only Goppi operator-answer exchange review uses public names: the
  reader profile `goppi.operator-answer-selected-fields.v1`, capability profiles
  `goppi-operator-answer|promptfoo-summary-v3[...]`, refusal reasons
  `OPERATOR_ANSWER_*`, and the module `eosa.instrument.evidence.operator_answer_selected`.
  A tracked-file gate keeps internal work labels out of public names and text.
