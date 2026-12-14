# Goppi execution.v2 conformance fixtures

These exact bytes were synchronized from the Goppi 0.0.3 Pi 1.8.0 release-candidate conformance directory (`paired-exchange-v2/`, `paired-exchange-v2-rejections/`, and `build-dir-hash/`) matching the snapshot tree digest and `goppi_tarball_sha256` pinned in `pins.json` and described in [SOURCE.md](SOURCE.md). The golden execution is synthetic: its `4700...` build digest is the published directory-hash vector, not the digest of the installed Goppi tarball. Build and split declarations remain producer claims.

`paired-exchange-v2/` contains the normal paired and trajectory exchange (`pi_1_8_0` / `native_pi_1_8_lifecycle.v1`). `paired-exchange-v2-rejections/` contains the 13 final native-verifier refusal vectors. `build-dir-hash/vector.json` fixes the independent directory-hash algorithm. The synthetic assignment salt is only for fixture recomputation and must not be treated as a real export secret.
