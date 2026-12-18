# Security

[한국어](#한국어)

For a security issue in the latest preview, [report a vulnerability privately](https://github.com/HanChangHun/iphonedesk/security/advisories/new). Include the version and steps using synthetic examples. Keep device identifiers, addresses, account names, pairing files, clipboard contents and personal screenshots out of reports. Use [Issues](https://github.com/HanChangHun/iphonedesk/issues) for ordinary bugs.

## Verify the first download

Use the [official release](https://github.com/HanChangHun/iphonedesk/releases/tag/v1.0.0-rc.9). This preview has no Authenticode certificate. Windows may show an unknown publisher warning. From the folder containing the download, run the following in PowerShell and compare the full SHA-256 with the value on the official release page.

```powershell
Get-FileHash -Algorithm SHA256 .\iPhoneDesk-1.0.0-rc.9-Setup-x64.exe
```

A matching checksum checks the contents against that page. It cannot independently prove who published the file. If you are unsure of the source or the digest differs, stop. Keep system protections enabled. You can also [build from source](docs/DEVELOPMENT.md).

## Updates

Installed copies check GitHub about once a day while running. The request contains no iPhone name, identifier or screen data. As with any web request, the host can see the connecting IP address. Choose **⋯ → Updates** to disable automatic updates or check manually. The first setup and dependency changes require access to PyPI.

The app checks the [Ed25519 public key](update_key.py) against a signature over the version, exact download URL, size and SHA-256 digest. It verifies the installer again before launching it on normal exit. A release candidate can receive newer candidates and stable releases. Stable versions skip candidates. Setup checks the new files before switching versions and keeps the previous installation for recovery. A failed update leaves the current version selected.

## Phone access

Use your own PC and a trusted network. [Developer Mode](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) reduces some device protections. Minimizing the window leaves sharing active. End sharing before entering sensitive information. [Wi-Fi pairing](docs/USAGE.md#wi-fi), [incoming clipboard sync](docs/USAGE.md#clipboard) and [local commands](docs/COMMANDS.md) have separate permissions. During an enabled MCP session, other programs running under your Windows sign-in can view and control your phone. A screen requested through MCP is sent to the requesting client.

## 한국어

보안 문제가 있으면 [비공개로 제보해 주세요](https://github.com/HanChangHun/iphonedesk/security/advisories/new). 최신 시험판의 버전과 재현 순서만 알려 주세요. 기기 식별자, IP 주소, 계정, 페어링 파일, 클립보드 내용이나 개인 화면은 보내지 마세요. 일반 오류는 [이슈](https://github.com/HanChangHun/iphonedesk/issues)에 남겨 주세요.

[공식 배포 페이지](https://github.com/HanChangHun/iphonedesk/releases/tag/v1.0.0-rc.9)에서 설치 파일을 받으세요. 이번 시험판에는 Windows 코드 서명이 없어 게시자 경고가 뜰 수 있습니다. 다운로드 폴더에서 위의 PowerShell 명령을 실행하고 SHA-256 전체를 배포 페이지와 비교하세요. 해시는 파일 대조용이며 게시자의 신원을 보증하지 않습니다. 출처가 불분명하거나 값이 다르면 실행하지 마세요. [소스에서 직접 빌드](docs/DEVELOPMENT.ko.md)할 수도 있습니다.

설치판은 실행 중 하루에 한 번 GitHub에 새 버전을 확인합니다. iPhone 이름이나 식별자, 화면은 전송하지 않습니다. 접속한 서버에는 PC의 공인 IP가 보일 수 있습니다. **⋯ → 업데이트**에서 자동 업데이트를 끄거나 수동으로 확인할 수 있습니다. 처음 설치하거나 의존성이 바뀌면 PyPI에서 필요한 파일을 받습니다.

버전, 다운로드 주소, 크기, SHA-256을 담은 파일의 Ed25519 서명을 검증합니다. 앱을 닫을 때 설치 파일을 다시 확인하고 새 버전의 시작 검사가 통과하면 실행 경로를 바꿉니다. 직전 버전은 보관합니다. 시험판은 더 최근 시험판과 정식판을 받으며, 정식판은 정식 업데이트만 받습니다.

본인의 PC와 신뢰하는 네트워크를 사용하세요. [개발자 모드](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device)를 켜면 기기의 일부 보안 보호 수준이 낮아집니다. 최소화해도 연결이 유지되므로 민감한 정보를 다루기 전에 공유를 끝내세요. [Wi-Fi 등록](docs/USAGE.ko.md#wi-fi), [자동 복사](docs/USAGE.ko.md#클립보드), [로컬 명령](docs/COMMANDS.ko.md)은 각각 허용해야 합니다. MCP를 허용한 동안에는 같은 Windows 로그인 세션의 다른 프로그램도 iPhone을 보고 조작할 수 있고, 요청한 화면은 해당 클라이언트로 전달됩니다.
