# Synthetic paper P0 check

Goppi source commit `79bd486f9cb06983cd29db858dbbdca3fd79a5b8` produces this export.
The example uses new synthetic data. It does not use customer files.

1. Run the Goppi exporter from that commit with Node 26.14.0.
   Use an empty temporary output directory.

   ```sh
   fnm exec --using=26.14.0 pnpm exec tsx scripts/export-synthetic-paper-p0.ts --out-dir /private/tmp/synthetic-paper-p0-check
   ```

2. Install this Underwrite checkout with `uv sync --frozen`.
3. Run the check from this checkout.

   ```sh
   uv run --frozen --no-sync python fixtures/examples/goppi-paper-p0/check.py \
     --exchange /private/tmp/synthetic-paper-p0-check/exchange \
     > /private/tmp/synthetic-paper-p0-check/report.json
   ```

The check reads the producer's four export files. It reads the holdout only after execution.
`expected.json` pins the case file, holdout file, and timing-free run projection.
The projection includes every case, arm, repeat, evidence ID, status, reason, and score field.
The check rejects a changed projection before it calls the installed CLI.
It also checks case IDs, evidence IDs, run states, scores, and denominators.
It calls the installed `underwrite pair-binary` command with a temporary derived input.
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

The five baseline samples each replay 200 iterations of 30 baseline rows.
The check recomputes throughput from each sample's elapsed time and row count.
The p95 values are recorded producer measurements. Raw sample latencies are not exported.
They measure local scripted replay overhead only.

`pair-binary` does not retain evidence IDs, all status distinctions, or timing.
The example report checks those fields against the fixed projection.
The installed CLI checks score and missing denominators in its existing contract.
The paired result is `not_measured` because the example does not declare independent units or sign-flip invariance.
The scores remain producer claims. The check does not authenticate Goppi or establish task quality.
