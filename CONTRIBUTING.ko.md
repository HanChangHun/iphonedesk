# iPhone Desk에 기여하기

[English](CONTRIBUTING.md) · [로드맵](ROADMAP.ko.md) · [개발 안내](docs/DEVELOPMENT.ko.md)

iPhone Desk는 이 공개 저장소의 `main`에서 개발합니다. 이슈와 풀 리퀘스트는 한국어나 영어로 작성해 주세요. 비공개 저장소 접근 권한, 서명 키, 실제 iPhone 없이도 앱을 빌드하고 오프라인 테스트를 실행할 수 있습니다.

## 첫 작업 고르기

[처음 참여하기 좋은 이슈](https://github.com/HanChangHun/iphonedesk/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)에는 살펴볼 파일과 결과 확인 방법이 있습니다. 먼저 댓글을 읽고, 해 보려는 작업을 짧게 남기면 다른 사람과 같은 일을 하는 상황을 줄일 수 있습니다.

| 준비된 환경 | 시작하기 좋은 작업 |
| --- | --- |
| 웹 브라우저 | 설명이나 링크를 고치고 [한국어](README.ko.md)와 [영어](README.md) 안내를 대조합니다. GitHub 편집기에서 바로 수정해 본인 포크로 풀 리퀘스트를 열 수 있습니다. |
| Windows x64와 Python 3.13 | 모의 기기, 화면, 설치 파일, 업데이트 동작을 테스트합니다. |
| 호환되는 iPhone | [실기기 검수표](docs/REVIEW.ko.md)에서 한 가지 동작을 확인합니다. 개인정보가 없는 계산기로 시작해 보세요. |

작은 수정은 곧바로 풀 리퀘스트를 열어도 됩니다. 새 기능이나 페어링, 입력 권한, 업데이트 방식의 변경은 [이슈](https://github.com/HanChangHun/iphonedesk/issues/new/choose)에 먼저 제안해 주세요.

## 테스트 실행하기

[공개 저장소를 포크](https://github.com/HanChangHun/iphonedesk/fork)한 뒤 본인 포크를 복제합니다. 프로젝트 폴더에서 PowerShell을 열고 최신 공개 `main`을 기준으로 작업 브랜치를 만드세요. 아래 브랜치 이름은 예시입니다.

```powershell
git switch -c fix/short-description
.\Setup.cmd
.\.venv\Scripts\python.exe -B -m unittest test_commands.ProtocolTests
```

처음 설치할 때는 인터넷에 연결해야 합니다. 설치 스크립트가 전용 환경을 만들고 패키지의 버전과 해시를 확인합니다. 예시 테스트는 iPhone을 연결하지 않아도 됩니다. 수정한 부분과 가까운 테스트부터 실행하고, 가능하면 전체 오프라인 검사도 진행하세요.

```powershell
.\.venv\Scripts\python.exe -B tools\verify.py
```

영상 관련 수정은 `--soak`를 붙이면 합성 영상으로 1분간 검사할 수 있습니다. 파일별 역할은 [코드 구성](docs/DEVELOPMENT.ko.md#코드-구성)에서 확인하세요. 문서나 [웹사이트](docs/DEVELOPMENT.ko.md#웹사이트)를 수정할 때는 미리 보기에서 링크를 검사하세요. 공개된 [한국어](https://hanchanghun.github.io/iphonedesk/ko/)와 [영어](https://hanchanghun.github.io/iphonedesk/) 화면을 브라우저로 비교할 수 있습니다. 문서만 수정할 때는 Python이 필요 없습니다.

## 풀 리퀘스트 보내기

1. 한 가지 변경에 집중해 주세요. 오류를 수정했다면 같은 문제가 다시 생겼는지 확인할 테스트나 재현 순서를 적습니다.
2. `git status --short`로 변경 파일을 확인합니다. 개인정보 보호를 위해 새 파일은 일부 경로만 추적합니다. 새 파일이 보이지 않으면 `git check-ignore -v -- 경로`로 이유를 확인하고 [무시 규칙](.gitignore)에 필요한 경로만 추가하세요.
3. 의도한 파일만 스테이징하고 `git diff --cached`와 `git diff --cached --check`로 내용을 확인한 뒤 커밋합니다.
4. 대상을 `HanChangHun/iphonedesk:main`으로 정합니다. 사용자에게 달라지는 점, 관련 이슈와 확인한 내용을 적어 주세요. 모의 테스트와 실제 USB·Wi-Fi 확인 결과를 구분해 주세요. 의견이 필요하면 초안으로 열어도 됩니다.

테스트나 화면 예시는 가상 데이터로 만드세요. 기기 이름, 주소, 식별자, 페어링 기록, 클립보드 내용, 개인 화면, 서명 키를 공개하지 마세요. 보안 문제는 [보안 안내](SECURITY.md#한국어)에 따라 [비공개로 제보](https://github.com/HanChangHun/iphonedesk/security/advisories/new)해 주세요.

기여한 코드는 [GPL-3.0-or-later](LICENSE)로 배포됩니다. 기여할 권한이 있는 자료만 포함하고 외부 라이브러리의 고지 사항을 보존해 주세요.
