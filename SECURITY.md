# Security

When private reporting is enabled, report vulnerabilities through the repository's
[Report a vulnerability](https://github.com/ntts9990/eosa/security/advisories/new)
page. Include affected versions, a minimal reproduction, the expected trust
boundary, and the observed impact. Do not include live credentials or private
customer data.

If private reporting is unavailable, ask for a private contact through the
[maintainer's GitHub profile](https://github.com/ntts9990). A public issue should
only request a private reporting channel and contain no vulnerability details.

Security fixes are developed against the current main branch. No support period
or response deadline is promised. Keep dependencies and your installed version
current, and review the limitations reported with each evidence result.

## Verify a release from PyPI

Each `eosa` and `eosa-core` file on PyPI from version 0.0.6 has a
[PEP 740](https://peps.python.org/pep-0740/) attestation. The attestation records
which repository and workflow uploaded the file. The publish workflow signs it with
its Trusted Publishing identity; no stored token is used. PyPI checks it when it
accepts the upload, then stores it and serves it with the file. Files of earlier
versions can have no attestation.

To see the attestation on the web, open the file list of the version on PyPI, for
example `https://pypi.org/project/eosa/0.0.6/#files`. Select a file. Its
provenance must show the publisher `ntts9990/eosa`, the workflow `publish.yml`, and
the environment `pypi-eosa` (`eosa`) or `pypi` (`eosa-core`).

To verify the files on your computer, use
[pypi-attestations](https://github.com/trailofbits/pypi-attestations). The command
downloads each file and its provenance from PyPI. It checks the Sigstore signature,
the SHA-256 of the file, and the repository that signed it:

```sh
version=0.0.6
for file in "eosa-$version-py3-none-any.whl" "eosa-$version.tar.gz" \
  "eosa_core-$version-py3-none-any.whl" "eosa_core-$version.tar.gz"; do
  uvx pypi-attestations==0.0.32 verify pypi --repository https://github.com/ntts9990/eosa "pypi:$file"
done
```

Each file must give `OK: <file name>`. Any other result means that the file is not
verified. Do not install it, and report it as described above.
