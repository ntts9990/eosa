# Goppi execution.v2 conformance fixtures

These exact bytes were imported from the Goppi handoff of merge commit `c10de743abe62b70b352b09adb9fa372b943284c`. The source handoff and artifact checksum manifest are pinned in `pins.json`, with the SHA-256 of the Goppi 0.0.2 release-candidate tarball that [SOURCE.md](SOURCE.md) describes. The golden execution is synthetic: its `4700...` build digest is the published directory-hash vector, not the digest of the installed Goppi tarball. Build and split declarations remain producer claims.

`paired-exchange-v2/` contains the normal paired and trajectory exchange. `paired-exchange-v2-rejections/` contains final native-verifier refusal vectors. `build-dir-hash/vector.json` fixes the independent directory-hash algorithm. The synthetic assignment salt is only for fixture recomputation and must not be treated as a real export secret.
