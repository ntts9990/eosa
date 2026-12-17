# Synthetic paper P0 check

Goppi source commit `eaecdc13519577964df9f2787c451707caacf555` produces this export.
The example uses new synthetic data. It does not use customer files.

1. Run the Goppi exporter from that commit with Node 26.14.0.
   Use an empty temporary output directory.

   ```sh
   fnm exec --using=26.14.0 pnpm exec tsx scripts/export-synthetic-paper-p0.ts --out-dir /private/tmp/synthetic-paper-p0-check
   ```

2. Install this eosa checkout with `uv sync --frozen`.
3. Run the check from this checkout.

   ```sh
   uv run --frozen --no-sync python fixtures/examples/goppi-paper-p0/check.py \
     --exchange /private/tmp/synthetic-paper-p0-check/exchange \
     > /private/tmp/synthetic-paper-p0-check/report.json
   ```

Run the check after the producer export finishes.
The check reads the holdout to verify scores. It does not enforce the producer runner's read order.
`expected.json` pins the case file, holdout file, and timing-free run projection.
The projection includes every case, arm, repeat, evidence ID, status, reason, and score field.
The check rejects a changed projection before it calls the installed CLI.
It also checks case IDs, evidence IDs, run states, scores, and denominators.
It calls the installed `eosa pair-binary` command with a temporary derived input.
That command confirms the planned row count and the repeat-zero pair count.
The example calls the same command for each repeat as a descriptive projection.
It sums those repeat counts to check all 23 scored complete pairs.
The repeat projections do not declare independent units or produce an effect estimate.
The example report keeps all 60 row states and selected evidence IDs.
It also records SHA-256 for the four source files.

The expected counts are 10 cases, 60 planned rows, and 23 scored complete pairs.
The export has 26 observed pairs and 30 planned pairs.
It has two missing rows, one error row, and one row that did not run.
One missing row lacks evidence. Six observed rows lack a label.
The no-response-or-error denominator is 2. No unscored row has a score of zero.
For this synthetic export, `missing` uses `no_response` or `evidence_missing`.
The `error` status uses `synthetic_endpoint_error`.
The `not_run` status uses `planned_not_started`.
These reason bindings belong to this example.

The five baseline samples each replay 20,000 iterations of 30 baseline rows.
Each raw sample measures one 600,000-row batch.
The check recomputes sample and aggregate throughput from raw batch times.
It computes nearest-rank p95 from the five raw batch times.
It checks each batch checksum against the scripted baseline rows.
The p95 is a batch duration. It is not a row latency.
The timer probe is separate. The producer does not subtract its cost.
These values measure local scripted replay overhead only.
The exporter and this check do not measure model latency or product throughput.

`pair-binary` does not retain evidence IDs, all status distinctions, or timing.
The example report checks those fields against the fixed projection.
The installed CLI checks score and missing denominators in its existing contract.
The paired result is `not_measured` because the example does not declare independent units or sign-flip invariance.
The scores remain producer claims. The check does not authenticate Goppi or establish task quality.
