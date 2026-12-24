# Files from the published eosa 0.0.6

All outcomes are synthetic. The published package eosa 0.0.6 made each ledger, selection,
and report-ready synthesis here, before eosa listed every blocking reason. The policies are
input files. Each declaration states the outcomes that were counted after the run.

- `complete`: six complete pairs, and all rules are asserted.
- `blank`: the same rules, and two pairs have one blank.
- `blank-and-broken-rule`: the same blanks. `fixed_sample` of the paired policy and
  `independent_units` of the rate policy are not asserted.
- `grouped-blank-and-broken-rule`: two groups, one blank, and two rules are not asserted.
- `cost-blank-and-broken-rule`: three runs. One has no endpoint and no measurement grade, and
  the sample is not fixed.

The tests check that the present code accepts these files with the same conclusion and
numbers. Do not make these files again with a later version.
