# Goppi execution.v2 conformance fixtures

These exact bytes match Goppi 0.0.4 source commit `87f2b17d51e3e616e92ea1c881d1268786e99f06`. The fixture has 39 pinned members. `pins.json` identifies the 0.0.4 tarball and producer trees. Its `release` object holds the separate Goppi 0.0.7 release pin, including `exchange_contract_path` and `exchange_contract_sha256` pointing to the pinned `goppi-exchange-contract.json` index. [SOURCE.md](SOURCE.md) records the source check. `pins-v0.0.3.json` retains the published 0.0.3 pin.

The golden execution is synthetic. Its `4700...` build digest is a directory-hash vector. It is not the installed Goppi tarball digest. Its runner names `example-provider` and `example-model-1`. These names do not identify a real vendor or model. Build, split, and runner declarations remain producer claims.

`paired-exchange-v2/` contains the normal paired and trajectory exchange (`pi_1_8_0` / `native_pi_1_8_lifecycle.v1`). `paired-exchange-v2-rejections/` contains the 13 final native-verifier refusal vectors. `build-dir-hash/vector.json` fixes the independent directory-hash algorithm. The synthetic assignment salt is only for fixture recomputation and must not be treated as a real export secret.
