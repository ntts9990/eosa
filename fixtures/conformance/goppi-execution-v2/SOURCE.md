# Goppi 0.0.4 local conformance candidate

Goppi source commit: `5b8fd5e9a604e86a7054dc0f0ff08168da84502b`.

This commit changes task-world behavior from `3be372611506f950d0e5f3dea53bf36236d5f02b`.
The paired and authoring fixture bytes remain the same as the earlier check.
The tarball bytes changed with the product fix.

The paired exchange Git tree is `df66d45c0c06c6f016a60f4c6c86930359cc6a11`.
The refusal vectors Git tree is `57b19f653d98a7f7aefe5cb4485c6a21669eeb4d`.
The directory-hash vector Git tree is `4018f3781920d4de11689461be99791e7a7be858`.

All 39 pinned member files matched the corresponding files in that checkout.
`pins.json` records their byte lengths and SHA-256 digests.
The paired `manifest.json` SHA-256 is `21bfe4b1ac391bd801c224648f05c1c2de93ab680094ea8e407e042182228a48`.

The local `@ntts9990/goppi` 0.0.4 tarball has 1,235,627 bytes.
Its SHA-256 is `e4e254e61df76e13e7e2a5ab968d9d0eeb3aa5f54b1b1be1823711ad2b2573ba`.
The tarball is a candidate. It is not a published release pin.

`pins-v0.0.3.json` retains the pin from the published eosa `v0.0.3` tag.
That pin names Goppi tarball SHA-256 `e5536001be3aa65167816e9bc94a770c0b1bb999b0a6da472e4070d664fcc6cd`.
Its member digests refer to the fixture bytes at the eosa `v0.0.3` tag.
The current directory contains the neutral 0.0.4 candidate bytes.

The runner declaration uses the synthetic names `example-provider` and `example-model-1`.
No provider call or credential produced these bytes.
Hashes establish byte identity. They do not establish independent provenance.
