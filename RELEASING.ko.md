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
  시험한 뒤 PyPI를 확인합니다. 그 버전에 다른 바이트의 파일이 이미 있으면 승인 요청 전에
  여기서 멈춥니다.
- `publish`와 `publish-eosa`는 같은 빌드 아티팩트에서 자기 패키지의 wheel과 sdist를 올리고,
  PyPI에서 파일을 다시 받아 SHA-256이 빌드 산출물과 같은지 확인합니다. PyPI에 이미 같은
  바이트가 있으면 업로드는 건너뛰고 확인만 하며, 다른 바이트가 있으면 실패합니다.
- `release`는 PyPI의 파일 네 개를 다시 확인한 뒤 그 태그의 GitHub Release를 공개(latest)로
  만들고, 변경 기록 절과 SHA-256 표를 적고 배포 파일 네 개를 붙입니다. 해시가 하나라도
  다르면 Release를 만들지 않습니다.

### 실행 요약

실행 요약 페이지 맨 위에는 태그를 올린 유지보수자가 넘길 정보가 있습니다. 저장소, 태그,
커밋, 실행 링크, 파일 네 개의 기대 SHA-256입니다. 맨 끝의 결과 블록에는 패키지마다 게시했는지
또는 PyPI에 같은 바이트가 있어 건너뛰었는지와 PyPI의 SHA-256이 빌드와 같은지, GitHub Release
링크, 그리고 실패했다면 멈춘 작업과 실패한 작업만 다시 돌리는 명령이 나옵니다.

`eosa`는 같은 버전의 `eosa-core`를 요구하므로 두 패키지는 버전을 함께 쓰고, 릴리스마다
둘 다 배포합니다. 배포된 버전의 설치·동작 확인은 이 워크플로가 하지 않습니다.

### Dry run

**Publish PyPI**를 수동으로 실행하면(`gh workflow run publish.yml --ref <브랜치>`) 어느
브랜치에서든 dry run입니다. 태그가 필요 없고 `build`만 돌며, 각 패키지를 올릴지·건너뛸지·
멈출지와 릴리스 노트를 작업 요약에 보여 줍니다. 승인 요청, 업로드, Release 생성은 하지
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

2. **GitHub 환경**(Settings → Environments)
   - `pypi`: 릴리스를 승인하는 유지보수자를 필수 검토자로 둡니다. 릴리스마다 받는 승인
     한 번입니다.
   - `pypi-eosa`: 일부러 검토자를 두지 않아 앱이 코어 뒤에 바로 이어 돕니다.
   - 두 환경 모두 배포 브랜치·태그를 **Selected branches and tags**로 두고 태그 규칙 `v*`를
     넣습니다. 태그로 시작한 실행은 태그에서 배포하므로, `main` 브랜치 규칙만 있으면 배포
     작업이 실패합니다.
3. **태그 보호**: `v*`를 대상으로 하는 태그 ruleset을 만들어 생성·수정·삭제를 유지보수자로
   제한합니다. 유지보수자만 릴리스를 시작할 수 있고, 배포한 태그는 옮겨지지 않습니다.

OIDC 권한은 두 배포 작업에만, 저장소 쓰기 권한은 `release`에만 주어지며 저장된 PyPI
토큰은 쓰지 않습니다.

## 배포

1. 유지보수자가 릴리스 PR(버전 올림과 변경 기록 절)을 `main`에 merge하고 체크가 끝나기를
   기다린 뒤, 그 커밋에 태그를 달아 push합니다.
   `git tag v0.0.3 <커밋> && git push origin v0.0.3`
2. 태그를 올린 유지보수자는 실행 요약 맨 위 블록을 넘깁니다.
3. `build`가 통과하면 유지보수자가 `pypi` 배포를 승인합니다. 나머지는 알아서 이어지고,
   요약 끝의 결과 블록에서 게시 결과와 Release 링크를 봅니다.

## 배포가 실패했을 때

아티팩트 보관 기간인 7일 안에 같은 실행의 실패한 작업만 다시 돌립니다. 그러면 같은 배포
파일을 씁니다.

```sh
gh run rerun <run-id> --failed
```

- **`build`가 실패한 경우.** 아무것도 올라가지 않았습니다. 태그가 잘못됐다면 PR로 고친 뒤
  새 버전으로 태그를 답니다. 배포한 태그는 옮기지 않습니다.
- **배포 작업이 실패한 경우.** 다시 돌리면 PyPI에 없는 파일만 올리고, 같은 바이트로 이미
  있는 파일은 건너뜁니다. `publish`를 다시 돌리면 `pypi` 승인을 다시 요청하고,
  `publish-eosa`는 요청하지 않습니다.
- **`release`가 실패한 경우.** 다시 돌리면 PyPI를 다시 확인한 뒤 Release를 만들거나, 이미
  있는 Release에 빠진 파일만 붙입니다. 이미 붙은 파일의 바이트가 다르면 실패합니다.
- **해시가 다른 경우.** PyPI나 Release에 빌드와 다른 바이트가 있습니다. 지우거나 덮어쓰지
  말고 원인을 살핀 뒤 새 버전으로 배포합니다.

7일이 지나면 실패한 작업이 배포 파일을 받을 수 없습니다. 그때는 `gh run rerun <run-id>`
(작업 전체)로 태그에서 다시 빌드합니다. 빌드는 커밋 시각으로 재현되므로 바이트가 같으면
이미 올라간 파일을 건너뛰고 실행이 끝납니다. 다르면 `build`가 아무것도 올리기 전에 멈추고,
새 버전이 필요합니다.

## 참고

- [uv: 패키지 빌드와 배포](https://docs.astral.sh/uv/guides/package/)
- [PyPI: Trusted Publisher로 배포하기](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
- [GitHub: 배포 환경](https://docs.github.com/en/actions/deployment/targeting-different-environments/using-environments-for-deployment)
- [GitHub: 태그 ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)
