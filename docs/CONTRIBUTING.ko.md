# iPhoneDesk에 기여하기

[English](CONTRIBUTING.md) · [열린 이슈](https://github.com/HanChangHun/iphonedesk/issues) · [로드맵](ROADMAP.ko.md)

이슈와 풀 리퀘스트는 한국어나 영어로 작성해 주세요.

- [오류 제보](https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml)에는 오류가 나기까지 어떤 작업을 했는지 순서대로 적어 주세요.
- **[보안 문제는 비공개로 제보해 주세요](https://github.com/HanChangHun/iphonedesk/security/advisories/new).** 공개 이슈나 풀 리퀘스트에 세부 내용을 올리지 마세요.
- 오탈자나 간단한 오류는 [저장소를 포크](https://github.com/HanChangHun/iphonedesk/fork)해 수정한 뒤 바로 `main` 브랜치로 풀 리퀘스트를 보내셔도 됩니다.

## 사전 논의가 필요한 변경

[새 기능을 제안할 때](https://github.com/HanChangHun/iphonedesk/issues/new?template=feature.yml)는 구현 전에 이슈에서 관리자와 작업 범위를 정하세요. 기기 접근 권한, 외부 패키지, 설치·업데이트 방식, 빌드·배포 권한을 바꿀 때도 마찬가지입니다. 풀 리퀘스트에 해당 이슈를 연결해 주세요.

## 변경 사항 확인하기

**문서나 번역을 수정했다면** GitHub에서 한국어판과 영어판을 미리 보고 링크가 열리는지 확인하세요.

Windows x64와 Python 3.13이 있으면 **iPhone 없이도 코드를 테스트할 수 있습니다.** 프로젝트 폴더에서 PowerShell을 열고 아래 명령을 실행하세요. 처음 설치할 때는 인터넷 연결이 필요합니다.

```powershell
.\app\Setup.cmd
.\.venv\Scripts\python.exe -B tools\verify.py
```

[기능별로 테스트를 실행](DEVELOPMENT.ko.md#오프라인-테스트)하거나 [iPhone에서 직접 확인](REVIEW.ko.md)할 수도 있습니다.

## 풀 리퀘스트 보내기

풀 리퀘스트 하나에는 한 가지 문제만 담아 주세요. [양식](../.github/pull_request_template.md)에 변경 내용, 확인 방법과 결과, 확인하지 못한 부분을 적어 주세요. 변경 내역에 개인정보, 페어링 파일, 인증 정보가 없는지도 확인하세요.

[GPL-3.0-or-later](../LICENSE)로 배포할 권한이 있는 자료만 포함하고 외부 라이브러리의 고지 사항을 유지해 주세요.
