# eosa 릴리스 절차

`eosa`와 `eosa-core`를 PyPI에 배포하는 유지보수자를 위한 안내입니다.
[English](RELEASING.md)

릴리스는 유지보수자가 명시적으로 승인한 뒤에만 배포하고, 버전은 유지보수자가 명시적으로
요청할 때만 바꿉니다. 먼저 [CONTRIBUTING.md](CONTRIBUTING.md)의 보호된 PR 절차로 릴리스를
준비합니다.

## 한눈에 보기

`v*` 태그를 push하면 **Publish PyPI** 워크플로(`.github/workflows/publish.yml`)가
실행됩니다. 태그 뒤에 사람이 하는 일은 유지보수자가 `pypi` 환경을 한 번 승인하는 것뿐입니다.

```text
build ──▶ publish: eosa-core ──▶ publish-eosa: eosa ──▶ release: GitHub Release
          환경 pypi               환경 pypi-eosa          공개, latest,
          (승인 1번)              (두 번째 승인 없음)     파일 네 개 첨부
```

- `build`는 태그가 `main`에 있는 커밋을 가리키는지, 두 `pyproject.toml`의 버전을
  가리키는지(`0.0.3`이면 `v0.0.3`), `CHANGELOG.md`에 `## 0.0.3` 절이 있는지 확인합니다.
  그다음 전체 preflight를 실행하고, 두 패키지를 한 번 빌드해 바로 그 배포 파일을 검증·스모크
  시험한 뒤 기록된 Goppi 후보 핀과 PyPI를 확인합니다. 그 버전에 다른 바이트의 파일이 이미 있으면 승인 요청 전에
  여기서 멈춥니다.
- `publish`와 `publish-eosa`는 같은 빌드 아티팩트에서 자기 패키지의 wheel과 sdist를 올리고,
  PyPI에서 파일을 다시 받아 SHA-256이 빌드 산출물과 같은지 확인합니다. PyPI에 이미 같은
  바이트가 있으면 업로드는 건너뛰고 확인만 하며, 다른 바이트가 있으면 실패합니다.
  업로드 전에 각 작업은 [astral-sh/attest-action](https://github.com/astral-sh/attest-action)으로
  자기 파일 두 개의 [PEP 740](https://peps.python.org/pep-0740/) 증명을 만듭니다. 서명에는
  작업의 OIDC 신원을 씁니다. `uv publish`는 파일마다 그 증명을 함께 올립니다. 증명이 하나라도
  없으면 그 step은 업로드 전에 멈춥니다. 액션은 `setup-uv`보다 먼저 돕니다.
  그래서 `setup-uv`가 다음 step을 위해 설치하는 uv 0.14.0이 아니라, 스스로 설치한 uv를 씁니다.
- `release`는 PyPI의 파일 네 개를 다시 확인합니다. 그다음 파일마다 이 저장소, `publish.yml`,
  프로젝트의 환경이 빌드 SHA-256에 대해 만든 PEP 740 증명이 PyPI에 있는지 확인합니다.
  [Integrity API](https://docs.pypi.org/api/integrity/)를 10초 간격으로 최대 여섯 번 읽습니다.
  그 뒤 핀에 적힌 Goppi npm tarball을 확인합니다. 그 뒤 GitHub Release를 변경 기록 절과
  SHA-256 표를 담은 draft로 만들고, 배포 파일 네 개를 붙인 뒤 붙은 파일을 모두 다시 내려받아
  빌드와 바이트가 같을 때 공개합니다. 더 높은 버전의 Release가 이미 공개돼 있지 않으면 latest로 표시합니다. 해시가
  하나라도 다르면 Release를 공개하지 않습니다.
  태그는 GitHub에 이미 있어야 합니다. 업로드와 공개는 draft를 만든 응답의 release id를 씁니다.
  태그 이름으로 Release를 찾지 않습니다. Release 목록은 새 draft를 몇 초 동안 빠뜨릴 수 있습니다.
  그래서 작업은 목록을 5초 간격으로 최대 여섯 번 다시 읽습니다. 그래도 draft가 없으면 업로드
  전에 멈춥니다. 업로드 뒤에도 같은 방법으로 기다립니다. 목록에 없는 Release는 공개하지 않습니다.

Goppi 후보 핀 검사는 PyPI 승인 전에 실행됩니다. 이 검사는 npm을 조회하지 않습니다.
검사는 `pins.json`의 출시 버전, 소스 커밋, tarball SHA-256을 후보 기록과 비교합니다.
바로 옆 단계에서 빌드 작업은 네트워크 없이 `scripts/goppi_release_pin.py check --mode exchange-contract`도
실행해 `fixtures/conformance/goppi-exchange-contract` 사본이 자기 `pins.json`과 맞고 고정된 Goppi 교환
계약의 파일·스키마·형식·예제를 모두 담고 있는지 확인합니다.
후보 tarball 검사는 [Goppi 출시 핀](docs/release/GOPPI_PIN.md)의 별도 명령을 사용합니다.
Eosa가 먼저 PyPI에 게시되므로 공개 npm 검사는 Eosa 업로드 뒤에 실행됩니다.

모든 step은 `bash -eo pipefail`로 돌므로, 출력을 실행 요약으로 파이프하는 검사도 실패하면 그
step이 실패합니다. 태그마다 concurrency 그룹이 따로라서, 승인을 기다리는 실행이 다른 태그의
실행 때문에 취소되지 않습니다.

### 실행 요약

실행 요약 페이지 맨 위에는 태그를 올린 유지보수자가 넘길 정보가 있습니다. 저장소, 태그,
커밋, 실행 링크는 실패할 수 있는 단계보다 먼저 적고, 파일 네 개의 기대 SHA-256은 빌드 뒤에
덧붙입니다. 맨 끝의 결과 블록에는 패키지마다 게시했는지 또는 PyPI에 같은 바이트가 있어
건너뛰었는지와 PyPI의 SHA-256이 빌드와 같은지, GitHub Release 링크, 그리고 실패했다면 멈춘
작업과 함께 실패한 작업만 다시 돌리는 명령이나, 다시 돌려도 같은 결과일 때는 새 버전이
필요하다는 안내가 나옵니다.

`eosa`는 같은 버전의 `eosa-core`를 요구하므로 두 패키지는 버전을 함께 쓰고, 릴리스마다
둘 다 배포합니다. 배포된 버전의 설치·동작 확인은 이 워크플로가 하지 않습니다.

### Dry run

**Publish PyPI**를 수동으로 실행하면(`gh workflow run publish.yml --ref <브랜치>`) 어느
브랜치에서든 dry run입니다. 태그가 필요 없고 `build`와 마지막 결과 요약만 돌며, 각 패키지를
올릴지·건너뛸지·멈출지와 릴리스 노트를 요약에 보여 줍니다. 승인 요청, 업로드, Release 생성은 하지
않습니다.

## 처음 한 번 하는 설정

아래 설정은 저장소 밖에 있습니다. 환경 이름과 워크플로 파일 이름은 바꾸지 않습니다.
PyPI는 프로젝트마다 (저장소, 워크플로, 환경) 하나를 신뢰하므로, 이름을 바꾸면 신뢰
게시자를 다시 등록해야 합니다.

1. **PyPI 신뢰 게시자**를 프로젝트마다 하나씩 등록합니다(GitHub, 이 저장소의 소유자와
   이름, 워크플로 `publish.yml`).

   | PyPI 프로젝트 | 환경 |
   | --- | --- |
   | `eosa-core` | `pypi` |
   | `eosa` | `pypi-eosa` |

   신뢰 게시자마다 환경을 꼭 적습니다. PyPI는 게시자의 환경을 증명마다 기록하고, 릴리스
   확인은 `eosa-core`에 `pypi`, `eosa`에 `pypi-eosa`를 요구합니다. 환경이 없는 게시자도
   업로드는 통과하지만, 그러면 파일이 공개된 뒤 릴리스 확인이 실패합니다. 릴리스 태그를
   달기 전마다 PyPI → Your projects → Publishing에서 두 게시자를 확인합니다.

2. **GitHub 환경**(Settings → Environments)
   - `pypi`: 릴리스를 승인하는 유지보수자를 필수 검토자로 둡니다. 릴리스마다 받는 승인
     한 번입니다.
   - `pypi-eosa`: 일부러 검토자를 두지 않아 앱이 코어 뒤에 바로 이어 돕니다.
   - 두 환경 모두 배포 브랜치·태그를 **Selected branches and tags**로 두고 태그 규칙 `v*`만
     남깁니다. `main` 같은 브랜치 규칙은 지웁니다. 워크플로는 태그일 때만 배포 작업을 돌리고,
     태그로 시작한 실행은 태그에서 배포합니다.
3. **태그 보호(필수)**: `v*`를 대상으로 하는 태그 ruleset을 만들어 생성·수정·삭제를
   유지보수자로 제한합니다. `pypi-eosa`에는 검토자가 없으므로, 이 규칙이 없으면 태그를 push할
   수 있는 사람이 워크플로를 고친 커밋에 태그를 달아 `pypi` 승인 없이 `eosa`를 게시할 수
   있습니다. 이 규칙은 배포한 태그가 옮겨지지 않게도 합니다.

OIDC 권한은 두 배포 작업에만 주어지며, 업로드와 증명 서명에 씁니다. 저장소 쓰기 권한은
`release`에만 주어지며 저장된 PyPI 토큰은 쓰지 않습니다.

## 배포

1. 유지보수자가 릴리스 PR(버전 올림과 변경 기록 절)을 `main`에 merge하고 체크가 끝나기를
   기다린 뒤, 그 커밋에 태그를 달아 push합니다.
   `git tag v0.0.3 <커밋> && git push origin v0.0.3`
2. 태그를 올린 유지보수자는 실행 요약 맨 위 블록을 넘깁니다.
3. `build`가 통과하면 유지보수자가 `pypi` 배포를 승인합니다. 나머지는 알아서 이어지고,
   요약 끝의 결과 블록에서 게시 결과와 Release 링크를 봅니다.
4. Release가 공개되면 사용자와 같은 방법으로 파일 네 개의 증명을 직접 확인합니다.
   [SECURITY.md](SECURITY.md#verify-a-release-from-pypi)의 명령을 배포한 버전으로 실행합니다.
   파일마다 `OK: <파일 이름>`이 나와야 합니다. 아니면 이슈에 기록합니다. PyPI의 파일은
   지우거나 바꾸지 않습니다.

## 배포가 실패했을 때

아티팩트 보관 기간인 7일 안에 같은 실행의 실패한 작업만 다시 돌립니다. 그러면 같은 배포
파일을 씁니다.

```sh
gh run rerun <run-id> --failed
```

- **`build`가 실패한 경우.** 아무것도 올라가지 않았습니다. 태그가 잘못됐다면 PR로 고친 뒤
  새 버전으로 태그를 답니다. 배포한 태그는 옮기지 않습니다.
- **Goppi 후보 핀이 다른 경우.** PyPI 파일은 올라가지 않았습니다. 같은 태그를 다시 실행해도 핀은 바뀌지 않습니다.
  후보 증거를 확인하고 PR에서 새 버전을 준비합니다.
- **배포 작업이 실패한 경우.** 다시 돌리면 PyPI에 없는 파일만 올리고, 같은 바이트로 이미
  있는 파일은 건너뜁니다. `publish`를 다시 돌리면 `pypi` 승인을 다시 요청하고,
  `publish-eosa`는 요청하지 않습니다.
- **`release`가 실패한 경우.** 다시 돌리면 PyPI를 다시 확인한 뒤, 두 번째 Release를 만들지
  않고 그 태그의 Release(draft든 공개든)를 이어 씁니다. 업로드가 끝난 첨부(`state`가
  `uploaded`)는 GitHub이 digest를 알려 주든 아니든 몇 번까지 다시 시도해 내려받고, 바이트
  (digest가 있으면 digest도)가 빌드와 같으면 그대로 씁니다. 첨부를 지우는 것은 그 첨부가 문서에 나온
  미완료 상태(`open`, `starter`)인 경우뿐이며, 그 뒤 빠진 파일을 붙이고 공개합니다. 빠진
  파일은 draft에만 붙입니다. 작업은 삭제와 업로드 각각의 직전에 Release의 `draft`를 다시
  읽습니다. 공개 상태면 쓰지 않고 멈춥니다. 요약에는 이번 실행이 이미 올린 파일을 적습니다.
  공개 직전에도 `draft`를 다시 읽습니다. 이미 공개된 Release는 바꾸지 않습니다. GitHub에는 조건부 쓰기가 없습니다. 그래서 그 읽기와 쓰기 사이의 아주 짧은 순간에 공개되면
  알아채지 못합니다. 다시 돌릴 때 이미 공개된 Release는 바이트만 확인합니다. 빌드 파일이
  빠져 있으면 작업은 아무것도 올리지 않고 멈춥니다. 빠진 파일 이름은 작업 요약에 적습니다. 업로드가 끝났는데 바이트가
  다르거나, 내려받을 수 없거나, 상태를 모르거나 없거나, 공개된 Release에 업로드가 끝나지 않은
  첨부가 있으면 그 첨부를 지우지 않고 멈춥니다. release 작업 요약에는 확인할 것과, 이번 실행이
  그 전에 지운 draft의 미완료 첨부가 있으면 그 이름과 id를 적습니다. Release에서 손으로 정리한
  뒤 아티팩트 보관 기간 7일 안에 실패한 작업만 다시 돌립니다.
  이때 `publish`와 `publish-eosa`는 다시 돌지 않습니다. PyPI에는 아무것도 올리지 않습니다.
- **증명 확인이 실패한 경우.** PyPI 파일은 이미 공개됐습니다. 아직 증명이 없는 파일이 있거나
  PyPI의 응답을 읽을 수 없으면 실패한 `release` 작업만 다시 돌립니다. 그래도 증명이 없으면
  PyPI는 증명을 나중에 붙이지 않습니다. 증명은 업로드할 때만 함께 올라갑니다. 증명이 다른
  저장소, 워크플로, 환경, SHA-256을 가리키면 다시 돌려도 같은 이유로 실패합니다. 환경이 없는
  신뢰 게시자도 그 원인이 될 수 있습니다. 처음 한 번 하는 설정을 봅니다. 두 경우 모두 원인을 찾아 PR로 고치고 새 버전을
  배포합니다. 그 버전의 GitHub Release는 만들지 않습니다.
- **Goppi가 아직 npm에 없는 경우.** Eosa의 PyPI 파일은 이미 공개됐을 수 있습니다.
  Goppi가 같은 버전을 게시한 뒤 실패한 `release` 작업만 다시 실행합니다. 미공개 상태를 통과로 보고하지 않습니다.
- **공개 Goppi tarball 해시가 다른 경우.** 같은 태그의 핀은 바뀌지 않습니다.
  그 태그를 다시 실행해도 일치하지 않습니다. 바이트를 조사하고 PR에서 새 버전을 준비합니다.
- **PyPI에 다른 바이트가 있거나, 태그가 다른 버전을 가리키거나, 태그 커밋이 `main`에 없는
  경우.** 다시 돌려도 같은 이유로 실패하고, 결과 블록에도 그렇게 나옵니다. PyPI의 파일은
  지우거나 덮어쓰지 말고, PR로 원인을 고친 뒤 새 태그로 새 버전을 배포합니다.

7일이 지나면 실패한 작업이 배포 파일을 받을 수 없습니다. 그때는 `gh run rerun <run-id>`
(작업 전체)로 태그에서 다시 빌드합니다. GitHub은 처음 실행한 뒤 30일 안에만 다시 돌릴 수
있습니다. 빌드는 커밋 시각으로 재현되므로 바이트가 같으면
이미 올라간 파일을 건너뛰고 실행이 끝납니다. 다르면 `build`가 아무것도 올리기 전에 멈추고,
새 버전이 필요합니다.

## 참고

- [uv: 패키지 빌드와 배포](https://docs.astral.sh/uv/guides/package/)
- [PyPI: Trusted Publisher로 배포하기](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
- [PyPI: 증명 만들기](https://docs.pypi.org/attestations/producing-attestations/)
- [PyPI: Integrity API](https://docs.pypi.org/api/integrity/)
- [GitHub: 배포 환경](https://docs.github.com/en/actions/deployment/targeting-different-environments/using-environments-for-deployment)
- [GitHub: 태그 ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)
