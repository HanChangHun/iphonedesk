# Security

[한국어](#한국어) · **[Report a vulnerability privately](https://github.com/HanChangHun/iphonedesk/security/advisories/new)** · [Report a non-security bug](https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml)

If you find a vulnerability in the latest release, send the version and steps to reproduce it using sample data. Omit device IDs, IP addresses, account names, pairing files, clipboard contents and personal screenshots.

## Verify the first download

The v2.0.0 installer has no Windows code signature, so Windows may show **Unknown publisher**. Keep Windows protections on.

1. Run this command in PowerShell from the folder containing the installer.

   ```powershell
   (Get-FileHash -Algorithm SHA256 .\iPhoneDesk-2.0.0-Setup-x64.exe).Hash
   ```

2. Compare all 64 characters with the installer's SHA-256 on the [official release page](https://github.com/HanChangHun/iphonedesk/releases/tag/v2.0.0). Letter case doesn't matter.

**Don't run the file if the values differ or the source is unclear.** A matching hash alone can't identify the publisher.

<details>
<summary>Check the portable ZIP</summary>

Replace the installer name in the command with the ZIP filename. Compare the result with the SHA-256 for that ZIP on the same release page. The update signature covers only the installer.

</details>

<details>
<summary>Verify the update signature offline</summary>

Use a copy of the release source you trust independently of the download. [Set up Python](DEVELOPMENT.md#environment), then save the installer, `update.json`, `update.sig`, `update-proof.json` and `SHA256SUMS.txt` in one folder. Run this from the project folder with the path to your installer.

```powershell
.\.venv\Scripts\python.exe -I -B tools\sign_release.py --verify ..\downloads\iPhoneDesk-2.0.0-Setup-x64.exe
```

The tool checks the files without running the installer. Look for `verified` and the expiry time in UTC.

</details>

<details>
<summary>How updates work</summary>

The installed app checks GitHub about every six hours while running. GitHub can see your IP address. The check sends no iPhone name, ID or screen data. Turn off automatic checks under [**⋯ → Updates**](USAGE.md#windows-startup-and-updates).

**Install & restart** downloads the installer. The app verifies the [Ed25519 signature](../app/iphonedesk/update_key.py) covering the version, URL, size and SHA-256. It checks the file again before launch. If verification fails, the current version stays in place. If you see an expiry warning, check your PC clock and look for a newer release.

</details>

## Phone access and privacy

- [Developer Mode](USAGE.md#developer-mode) reduces some iPhone protections. Use your own PC and [pair over Wi-Fi](USAGE.md#pair-without-a-cable) only on a trusted network.
- Stop sharing before entering passwords or paying. Minimizing or closing the window ends sharing and revokes [local command access](COMMANDS.md).
- Review [connection reports](USAGE.md#connection-report) before sharing. **[Diagnostic ZIPs](USAGE.md#investigating-a-problem) contain screen video.** Keep them private.

[Revoke PC access](USAGE.md#uninstall-and-revoke-access) · [Privacy settings](USAGE.md#privacy) · [Usage statistics](USAGE.md#share-usage-statistics)

---

## 한국어

[English](#security) · **[보안 문제 비공개 제보](https://github.com/HanChangHun/iphonedesk/security/advisories/new)** · [일반 오류 제보](https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml)

최신 버전에서 보안 문제를 발견했다면 앱 버전과 가상 데이터로 문제를 재현하는 방법을 알려 주세요. 기기 식별자, IP 주소, 계정 이름, 페어링 파일, 클립보드 내용, 개인 화면은 보내지 마세요.

### 설치 파일 확인하기

v2.0.0 설치 파일에는 Windows 코드 서명이 없어 **알 수 없는 게시자** 경고가 뜰 수 있습니다. Windows 보안 기능은 켜 두세요.

1. 설치 파일을 저장한 폴더에서 PowerShell을 열고 아래 명령을 실행하세요.

   ```powershell
   (Get-FileHash -Algorithm SHA256 .\iPhoneDesk-2.0.0-Setup-x64.exe).Hash
   ```

2. [공식 배포 페이지](https://github.com/HanChangHun/iphonedesk/releases/tag/v2.0.0)에서 설치 파일의 SHA-256을 찾으세요. 대소문자 구분 없이 64자리가 모두 일치하는지 확인하세요.

**값이 다르거나 출처가 불분명하면 실행하지 마세요.** 값이 같아도 누가 배포했는지는 알 수 없습니다.

<details>
<summary>포터블 ZIP 확인하기</summary>

위 명령에서 설치 파일 이름을 ZIP 파일 이름으로 바꾸세요. 결과를 배포 페이지에 표시된 ZIP 파일의 SHA-256과 비교하세요. 업데이트 서명은 설치 파일에만 적용됩니다.

</details>

<details>
<summary>오프라인에서 업데이트 서명 확인하기</summary>

신뢰할 수 있는 경로로 따로 받은 배포판 소스에서 [Python 환경](DEVELOPMENT.ko.md#개발-환경)을 준비하세요. 설치 파일과 `update.json`, `update.sig`, `update-proof.json`, `SHA256SUMS.txt`를 한 폴더에 저장하세요. 아래 명령의 경로를 설치 파일 위치에 맞게 바꾼 뒤 프로젝트 폴더에서 실행하세요.

```powershell
.\.venv\Scripts\python.exe -I -B tools\sign_release.py --verify ..\downloads\iPhoneDesk-2.0.0-Setup-x64.exe
```

이 도구는 설치 파일을 실행하지 않고 검사합니다. 검증에 성공하면 `verified`와 만료 시각(UTC)이 표시됩니다.

</details>

<details>
<summary>업데이트 확인과 설치</summary>

설치판은 실행 중 약 6시간마다 GitHub에서 새 버전을 확인합니다. GitHub에는 PC의 IP 주소가 보일 수 있습니다. 이때 iPhone 이름, 식별자, 화면은 전송하지 않습니다. [**⋯ → 업데이트**](USAGE.ko.md#windows-자동-실행과-업데이트)에서 자동 확인을 끌 수 있습니다.

**설치 및 다시 시작**을 누르면 설치 파일을 받습니다. 앱은 버전, 주소, 크기, SHA-256을 담은 파일의 [Ed25519 서명](../app/iphonedesk/update_key.py)을 검증하고 실행 직전에 설치 파일을 다시 확인합니다. 검증에 실패하면 현재 버전을 유지합니다. 유효기간이 지났다면 PC 시계가 맞는지 확인하고 더 최근에 나온 버전을 찾아보세요.

</details>

### iPhone 접근 권한과 개인정보

- [개발자 모드](USAGE.ko.md#개발자-모드)를 켜면 iPhone의 일부 보안 기능이 약해집니다. 본인 PC를 사용하고 신뢰하는 네트워크에서만 [Wi-Fi로 등록](USAGE.ko.md#케이블-없이-등록하기)하세요.
- 비밀번호를 입력하거나 결제하기 전에 화면 공유를 끝내세요. 창을 최소화하거나 닫으면 공유가 끝나고 [로컬 명령 권한](COMMANDS.ko.md)도 해제됩니다.
- [연결 진단 요약](USAGE.ko.md#연결-진단-요약)은 공유하기 전에 내용을 확인하세요. **[진단 ZIP](USAGE.ko.md#오류가-발생한-순간-확인하기)에는 실제 화면 영상이 들어 있습니다.** 공개하지 마세요.

[PC 권한 해제](USAGE.ko.md#앱-삭제와-pc-권한-해제) · [개인정보](USAGE.ko.md#개인정보) · [사용 통계](USAGE.ko.md#사용-통계-공유)
