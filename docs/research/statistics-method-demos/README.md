# Statistics method simulations

These files reproduce the simulation values in
[the method selection and synthesis design](../STATISTICS_METHOD_SELECTION_AND_SYNTHESIS.ko.md).
They are research material. They are not part of the eosa product, its tests, or its fixtures.

All data is synthetic. The scripts make the data from fixed seeds. No customer data and no third-party dataset is used.

## Files

| File | Content |
| --- | --- |
| [simulations.R](simulations.R) | A: partial-correlation network recovery for 6 ordinal dimensions. B: case, judge, and run variance components with `lme4`. |
| [simulations-r-output.txt](simulations-r-output.txt) | Recorded output of `simulations.R`. Package notes and warnings stay in the file. |
| [simulations-python.md](simulations-python.md) | C: covariate adjustment of paired differences. D: prediction-powered inference. E: judge ensembles with correlated errors. F: combination of dependent p-values. The file has the script and its output. |

## Run the R script

1. Install R 4.5 and the packages `qgraph`, `psych`, `lme4`, and `MASS`.
2. Run `Rscript simulations.R` in a separate directory.

The recorded output used R 4.5.2, `qgraph` 1.10.1, `psych` 2.6.9, and `lme4` 2.1.0.
These packages have GPL licenses. Use them only in a separate check process. Do not add them to eosa.

## Run the Python script

1. Make a separate virtual environment with Python 3.12.
2. Install `numpy`, `pandas`, `scipy`, `ppi-python`, and `crowd-kit` in that environment.
3. Copy the script from [simulations-python.md](simulations-python.md) into a file and run it.

The recorded output used Python 3.12.13, `numpy` 2.5.5, `pandas` 3.1.2, `scipy` 1.18.1, `ppi-python` 0.2.3, and `crowd-kit` 1.4.2.
With these versions, the script output is byte-identical to the recorded output (checked 2026-12-18).

These packages are not eosa dependencies. Do not add them to eosa.

## Limits

- The size thresholds that these values suggest are proposals. Measure the real judge error correlation and run variance before you adopt a threshold.
- Other package versions can give slightly different values.
