# eosa 릴리스 절차

`eosa`와 `eosa-core`를 PyPI에 배포하는 유지관리자를 위한 안내입니다.
[English](RELEASING.md)

릴리스는 유지관리자가 명시적으로 승인한 뒤에만 배포하고, 버전은 유지관리자가 명시적으로
요청할 때만 바꿉니다. 먼저 [CONTRIBUTING.md](CONTRIBUTING.md)의 보호된 PR 절차로 릴리스를
준비합니다.

## 한눈에 보기

**Publish PyPI** 워크플로(`.github/workflows/publish.yml`)는 `main`에서 작업 세 개를
실행합니다.

```text
build ──▶ publish: eosa-core ──────────▶ publish-eosa: eosa
          환경 pypi                       환경 pypi-eosa
          (승인 1번)                      (코어가 성공한 뒤에만 실행)
```

`build`는 전체 preflight를 실행하고, 두 패키지를 한 번 빌드한 뒤 바로 그 배포 파일을
검증하고 스모크 시험합니다. 두 배포 작업은 그 아티팩트 하나에서 파일을 올립니다.
`eosa`는 같은 버전의 `eosa-core`를 요구하므로 두 패키지는 버전을 함께 쓰고, 릴리스마다
둘 다 배포합니다.

## 한 번만 하는 설정

GitHub 환경 두 개를 만들고 배포 브랜치를 `main`으로 제한한 뒤, 패키지마다 PyPI GitHub
Trusted Publisher를 등록합니다.

| 패키지 | PyPI 프로젝트 | 소유자 | 저장소 | 워크플로 | 환경 | 필수 검토자 |
| --- | --- | --- | --- | --- | --- | --- |
| 코어 | `eosa-core` | `ntts9990` | `eosa` | `publish.yml` | `pypi` | 있음 |
| 앱 | `eosa` | `ntts9990` | `eosa` | `publish.yml` | `pypi-eosa` | 일부러 없음 |

PyPI는 저장소·워크플로·환경이 같은 pending publisher를 프로젝트 하나에만 연결하므로 두
패키지는 환경을 따로 써야 합니다. 검토자는 `pypi`에만 둡니다. 릴리스 승인은 코어 작업에서
한 번만 받고, 앱 작업은 두 번째 승인 없이 이어서 실행됩니다. OIDC 권한은 두 배포 작업에만
주어지며 저장된 PyPI 토큰은 쓰지 않습니다.

프로젝트를 처음 배포하기 전에는 해당 행의 값으로
[pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)를
등록합니다.

## 첫 배포 직전 확인

pending publisher는 프로젝트 이름을 예약하지 않습니다. 첫 업로드 전에 다른 사람이
`eosa`나 `eosa-core`를 먼저 등록하면 pending publisher는 무효가 됩니다. 첫 릴리스 직전에
두 이름으로 등록된 프로젝트가 아직 없는지 확인합니다. `https://pypi.org/pypi/eosa/json`과
`https://pypi.org/pypi/eosa-core/json`이 모두 404를 돌려줘야 합니다. 404는 그 이름의
프로젝트가 없다는 뜻일 뿐, PyPI가 그 이름을 받아 준다는 보장은 아닙니다. 기존 프로젝트와
너무 비슷하거나 예약된 이름이면 거부될 수 있습니다.

## 배포

1. 릴리스 커밋이 `main`에 있고 체크를 통과했는지 확인합니다.
2. GitHub Actions에서 `main`을 대상으로 **Publish PyPI**를 수동 실행합니다.
3. `build`가 통과하면 `pypi` 배포를 승인합니다.
   `publish`가 `eosa-core`를 올리고, 이어서 `publish-eosa`가 `eosa`를 올립니다.
4. PyPI의 [`eosa-core`](https://pypi.org/project/eosa-core/)와
   [`eosa`](https://pypi.org/project/eosa/)에 새 버전이 보이는지, 레지스트리 파일이
   워크플로 아티팩트와 같은지, 그 버전의 `eosa`를 새로 설치해 동작하는지 확인합니다.
   이전 버전 번호를 단 개발용 wheel로는 버전 올림이 성공했는지 보여 줄 수 없습니다.

각 배포 작업은 자기 패키지의 wheel과 sdist를 정확히 하나씩 올립니다. 파일이 없거나,
더 있거나, 버전이 서로 다르면 올리기 전에 실패합니다.

## 배포가 실패했을 때

- **`build`가 실패한 경우.** 아무것도 올라가지 않았습니다. 원인을 PR로 고친 뒤 워크플로를
  다시 실행합니다.
- **`eosa-core`는 올라갔는데 `eosa`가 실패한 경우.** 같은 실행을 열고 아티팩트 보관 기간인
  7일 안에 **Re-run failed jobs**를 씁니다. `publish-eosa`만 같은 배포 파일로 다시 돌고,
  승인은 다시 필요하지 않습니다.
- **배포 작업이 중간에 실패한 경우.** 이때도 같은 실행에서 Re-run failed jobs를 씁니다.
  PyPI에 이미 있는 같은 바이트의 파일은 건너뜁니다. 코어 작업을 다시 돌리면 `pypi` 승인을
  다시 요청합니다.

부분 배포를 복구하려고 새로 dispatch하지 않습니다. 새 실행은 배포 파일을 다시 빌드하고,
소스가 같아도 아카이브 해시는 달라질 수 있습니다. 그러면 그 버전에 이미 다른 파일이 있는
`eosa-core`를 코어 단계의 `--check-url`이 거부합니다. 기존 버전에 다른 파일을 올리지 말고,
코어 업로드 실패를 무시하지 않습니다.

아티팩트 보관 기간 7일이 지나면 같은 실행을 다시 돌려도 배포 파일을 받을 수 없으므로 새 실행만 남습니다. 새 실행에서
다시 빌드한 배포 파일의 바이트가 같으면 `--check-url`이 이미 올라간 파일을 건너뛰어 성공합니다.
다르면 코어 단계가 아무것도 올리지 않고 실패하므로, 그때는 새 버전으로 다시 배포합니다.

## 참고

- [uv: 패키지 빌드와 배포](https://docs.astral.sh/uv/guides/package/)
- [PyPI: Trusted Publisher로 배포하기](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
- [PyPI: OIDC로 프로젝트 만들기(pending publisher)](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
