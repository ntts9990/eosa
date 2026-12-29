# Grouped paired measurement

Use a `statistics_case_groups.v1` document to declare the clusters within a
`goppi_eosa.paired_binary_common_input.v2` selection (version 1 with groups is not
read any more for grouped comparison or violation rate; see
[the versions](COMPARISON_QUESTION_V1.md#versions)). The sidecar binds to the
selected input identity. For a standalone file this is the SHA-256 of the file
bytes, including whitespace. Every planned case appears in exactly one cluster
and, if supplied, exactly one stratum. Strata can cross cluster boundaries.

Parse the common input, bind the sidecar, then parse a grouped policy for the
bound number of clusters.

```python
from eosa.instrument.evidence.common_paired import parse_common_input
from eosa.instrument.evidence.statistics_case_groups import bind_case_groups
from eosa.instrument.evidence.statistics_cluster_paired import (
    compute_cluster_paired,
    parse_cluster_policy,
)

data = parse_common_input(input_document)
groups = bind_case_groups(groups_document, data, selected_input_identity)
policy = parse_cluster_policy(policy_document, len(groups.clusters))
result = compute_cluster_paired(groups, policy)
```

The effect weights cases equally. Each row of the grouped bootstrap picks
whole clusters, and the resulting estimate divides their total paired
difference by their total case count. Rows use the UTF-8 bytewise order of
cluster IDs. Missing primary slots withhold the complete-cohort effect and
inference. A single observed cluster supplies a complete-cohort point estimate
when all cases are available. The result retains planned and complete cases,
unavailable slots, cluster sizes and the canonical JSON digests of the groups
and policy documents.

The interval requires declared cluster independence, a fixed sample, and
uniform pre-outcome resampling. The sign-flip test also requires declared
invariance to flipping whole clusters. Exact enumeration applies through
12 clusters, with the smallest attainable exact p-value reported separately.
Above that limit the policy supplies Monte Carlo sign vectors. The result
reports the plus-one calculation's resolution floor. Depending on the observed
cluster sums, the floor can be unreachable.
The result's nominal interval level describes the percentile computation.
Assumption declarations and document timing are unverified.
With version 2 of the paired input (`paired_binary_cluster_report.v3`), the
result records the outcomes of each group so `statistics_synthesis_policy.v4`
can decide `compare_versions` from the groups. Earlier grouped report versions
(`paired_binary_cluster_report.v1` and `.v2`) are not read any more
(`VERSION_NOT_READ`).

## Synthetic simulation of the resampling idea

This simulation does not calibrate the shipped estimator. The script does not
call eosa code. It simulates the success rate of one arm, not a paired
difference, and its case re-sampling column is a parametric binomial draw. The
table supports one conclusion: percentile intervals can under-cover with few or
unequal groups.

Run `python docs/research/statistics-method-demos/grouped_simulation.py` with
Python 3.12. Each design has 900 generated cohorts and 1,200 resamples per
cohort, with a marginal success rate of .20. Clusters contain eight cases in
balanced designs and 3 or 30 in unbalanced designs. Positive correlation
comes from a beta-binomial mixture within each cluster.

| Clusters | Unequal sizes | Intracluster correlation | Cluster re-sampling coverage | Case re-sampling coverage |
| ---: | --- | ---: | ---: | ---: |
| 2 | No | .4 | .448 | .484 |
| 6 | No | .4 | .827 | .643 |
| 6 | Yes | .4 | .790 | .358 |
| 12 | Yes | .0 | .903 | .950 |
| 12 | Yes | .4 | .850 | .412 |
| 20 | No | .4 | .924 | .717 |
| 20 | Yes | .4 | .833 | .459 |
| 40 | Yes | .4 | .897 | .468 |

The 95% percentile interval under-covered in these correlated designs.
A generally adequate minimum cluster count and a warning threshold remain
undetermined. When the simulation retains 40% of successes and 95% of
failures, the mean complete-case estimate falls to .102. At six clusters,
the exact sign-flip test rejects at .031 for symmetric mean-zero draws and
.264 for skewed mean-zero draws.

The case violation rate and the proportion of clusters with any violation
describe different populations. In synthetic clusters of sizes 50, 1, 1 and
1, 40 violations in the large cluster give a case rate of .755 and a
violating-cluster proportion of .25. A violation in each singleton yields
.057 and .75 respectively. With zero events, the independent-case 95% upper
endpoint is .055 and the independent-cluster endpoint for any-violation
prevalence is .527. Interpret each endpoint with its own denominator and
independence assumption.
