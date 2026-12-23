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
`statistics-rare` reports `not_measured` with `independence_unasserted`. It gives
this reason also when outcomes are missing. In a synthesis, for the candidate arm
and a registered limit, an assumption that nobody asserted gives
`PRECONDITION_FAILED`, also when outcomes are missing. This is also true for an
earlier result that gives `unavailable_opportunities` for the same policy.

Use `statistics-rare --input INPUT --groups GROUPS --policy POLICY --json`
with `rare_violation_policy.v2` to select one stratum or the whole planned
cohort. The case violation rate and the prevalence of clusters with one or
more violations each retain their own counts and intervals. The independent-case
upper endpoint for a grouped population is a reference calculation under
case independence. The independent-cluster endpoint estimates the prevalence
of any violation across clusters. Both exact endpoints need independent units.
Their target is the average event probability over the planned units, so the
units can have different probabilities. The binomial model is exact when all
units have one probability. For a confidence of at least 0.75, different
probabilities can raise the one-sided error `a = 1 - confidence` only when
almost every unit is nearly certain to have the event, and it then stays below
`-ln(1 - a)`: 0.0513 for a = 0.05. The endpoint does not describe a single
unit or units outside the plan. Both results record this limit as
`exact_endpoints_require_independent_units_and_target_their_mean_event_probability`.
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
known strata. A declaration that was locked before the run states no unavailable
slot. The ledger accepts it if some numbers can agree with all results. If the
declaration states unavailable slots, `unavailable_slots` must match the unavailable
slots of both arms in the two known strata. Slots beyond that count must fit
in the cases of other declared strata. A stratum-rate result in the same ledger
adds the missing slots of its arm in the cases that the known-label result did
not measure. A stratum that both results measure counts once. The declared
`complete_cases` must agree with the unavailable counts of each stratum and
cluster. Otherwise the ledger refuses the declaration with
`DECLARATION_COUNTS_MISMATCH`.

These results do not always decide `complete_cases`. When both arms have
missing slots in one cluster of a stratum, the unavailable counts do not show
whether the slots belong to the same case. The ledger then accepts each value
from the larger count to the smaller of the sum and the planned cases as the
number of incomplete cases. A stratum-rate result measures one arm only, and
neither result shows missing slots in a stratum that it did not measure. Use
`statistics-bounds` on the same input when you need the exact count.

Results that describe the same paired input also bind to the same groups file
when they use one. Synthesis preserves the stratum-specific rates and label
counts for human review. A violation finding needs the whole planned cohort of
the candidate arm. Another arm gives `VIOLATION_ARM_NOT_CANDIDATE`, and one
stratum gives `PRECONDITION_FAILED`.
