# Goppi 0.0.4 local conformance candidate

Goppi source commit: `d1eaeaf5dc3ca5c92e249537bc70d146dcabc96f`.

The source changed after `d1f47e2037a271fd2ef7bed9a223ecb39e0b7fe2`.
The two later commits update dependency versions and the Docker Pi bootstrap.
The 39 pinned fixture members remain the same.
The three producer tree IDs remain the same.

The paired exchange Git tree is `df66d45c0c06c6f016a60f4c6c86930359cc6a11`.
The refusal vectors Git tree is `57b19f653d98a7f7aefe5cb4485c6a21669eeb4d`.
The directory-hash vector Git tree is `4018f3781920d4de11689461be99791e7a7be858`.

All 39 pinned member files matched the corresponding files in that checkout.
`pins.json` records their byte lengths and SHA-256 digests.
The paired `manifest.json` SHA-256 is `21bfe4b1ac391bd801c224648f05c1c2de93ab680094ea8e407e042182228a48`.

The local `@ntts9990/goppi` 0.0.4 tarball has 1,236,689 bytes.
Its SHA-256 is `b997b717893b83832f2a8f35ad05d28c7dd521e9759747edc1625f321dd2ddad`.
The tarball is a candidate. It is not a published release pin.

`pins-v0.0.3.json` retains the pin from the published eosa `v0.0.3` tag.
That pin names Goppi tarball SHA-256 `e5536001be3aa65167816e9bc94a770c0b1bb999b0a6da472e4070d664fcc6cd`.
Its member digests refer to the fixture bytes at the eosa `v0.0.3` tag.
The current directory contains the neutral 0.0.4 candidate bytes.

The runner declaration uses the synthetic names `example-provider` and `example-model-1`.
No provider call or credential produced these bytes.
Hashes establish byte identity. They do not establish independent provenance.
