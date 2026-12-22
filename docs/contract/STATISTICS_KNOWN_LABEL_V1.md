# Known-label and stratum measurements

Use `statistics-judge --input INPUT --groups GROUPS --policy POLICY --json`
to read declared `known_good` and `known_bad` strata from one paired input.
A `judge_validity_policy.v1` names the expected binary decision on each stratum.
For a raw decision recorded as pass = 1 and block = 0, set
`known_good_expected` to 1 and `known_bad_expected` to 0. For a producer that
already exports whether a decision matches its known label, set both to 1.
The result reports specificity and sensitivity for each arm, and counts
complete pairs where both arms were wrong. Missing slots remain unavailable.
Each cluster row uses its zero-based index in the canonical cluster order.
The state `measured` says that every planned known-label outcome is available.
It does not say that an interval exists. With `dependence: unknown`, the result
has point estimates, no interval, and a null `reason`. For the same declaration,
`statistics-rare` reports `not_measured` with `independence_unasserted`.

Use `statistics-rare --input INPUT --groups GROUPS --policy POLICY --json`
with `rare_violation_policy.v2` to select one stratum or the whole planned
cohort. The case violation rate and the prevalence of clusters with one or
more violations each retain their own counts and intervals. The independent-case
upper endpoint for a grouped population is a reference calculation under
case independence. The independent-cluster endpoint estimates the prevalence
of any violation across clusters. Both exact endpoints use binomial sampling
models with a common event probability for their declared units. Independence
alone does not give a common probability. Clusters that differ in size or
content can have different probabilities of any violation. Both results record
this premise as
`exact_endpoints_assume_common_event_probability_across_planned_units`.
The cluster population is the set of planned clusters with at least one case
in the selected stratum. Missing as a violation is a sensitivity calculation.

Both policies declare the dependence, confidence level and whether cluster
independence is asserted. Supply `--cluster-policy FILE` for grouped percentile
intervals using a `paired_binary_cluster_policy.v1` matrix. A draw missing
the entire selected stratum leaves that bootstrap interval unavailable.
All-zero and all-one outcomes retain exact endpoints where their assumptions
apply. Label sources, independence, registration timing and the relevance of
designed labels to other populations are unverified.

Use a v2 declaration with planned stratum counts when recording a selected
stratum result in `statistics-ledger`. A known-label selection requires both
known strata. The declared `unavailable_slots` must match the unavailable
slots of both arms in the two known strata. Slots beyond that count must fit
in the cases of other declared strata. Otherwise the ledger refuses the result
with `DECLARATION_COUNTS_MISMATCH`. Results that describe the same paired
input also bind to the same groups file when they use one. Synthesis preserves
the stratum-specific rates and label counts for human review. A violation
finding needs the whole planned cohort of the candidate arm. Another arm gives
`VIOLATION_ARM_NOT_CANDIDATE`, and one stratum gives `PRECONDITION_FAILED`.
