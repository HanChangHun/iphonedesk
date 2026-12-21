# Security

[한국어](#한국어)

For a security issue in the latest release, [report a vulnerability privately](https://github.com/HanChangHun/iphonedesk/security/advisories/new). Include the version and steps using synthetic examples. Keep device identifiers, addresses, account names, pairing files, clipboard contents and personal screenshots out of reports. Use [Issues](https://github.com/HanChangHun/iphonedesk/issues) for ordinary bugs.

## Verify the first download

Use the [official release](https://github.com/HanChangHun/iphonedesk/releases/tag/v1.4.2). The 1.4.2 installer has no Authenticode signature. Windows may show an unknown publisher warning. From the folder containing the download, run the following in PowerShell and compare the full SHA-256 with the value on the official release page.

```powershell
Get-FileHash -Algorithm SHA256 .\iPhoneDesk-1.4.2-Setup-x64.exe
```

A matching checksum checks the contents against that page. It cannot independently prove who published the file. If you are unsure of the source or the digest differs, stop. Keep system protections enabled. You can also [build from source](DEVELOPMENT.md).

To verify the publisher signature offline, use a separately trusted copy of the release source and its [Python environment](DEVELOPMENT.md). Put the installer, `update.json`, `update.sig` and `SHA256SUMS.txt` together. For versions above 1.0.0 include `update-proof.json` too. Run this from the checkout, adjusting the path. It checks the files without running the installer or accessing a private key.

```powershell
.\.venv\Scripts\python.exe -I -B tools\sign_release.py --verify ..\downloads\iPhoneDesk-1.4.2-Setup-x64.exe
```

For the portable ZIP, compare its SHA-256 with the ZIP digest on GitHub. The signed installer manifest covers the installer only. **Updates → Check now** in the portable app reads the public release list on request. It never installs files or modifies the installed app’s update cache.

## Updates

Installed copies check GitHub about every six hours while running. The request contains no iPhone name, identifier or screen data. As with any web request, the host can see the connecting IP address. Choose **⋯ → Updates** to disable automatic checks or check manually. The first setup and dependency changes require access to PyPI.

Only **Install & restart** starts the download. The app uses its [Ed25519 public key](../app/iphonedesk/update_key.py) to verify the signature over the version, exact download URL, size and SHA-256 digest. It checks the installer again just before launching it. A release candidate can receive newer candidates and stable releases. Stable versions skip candidates. Setup checks the new files before switching versions and keeps the previous installation for recovery. A failed update leaves the current version selected.

**Version 1.1.0 and later** also require a signed proof for releases above 1.0.0. The updater checks the signing authority and a lifetime of at most 180 days before download and again before launch. It retains a signed record of the highest verified version and signing generation in the local update cache. Version 1.0.0 checks only the original signature.

Keep the PC clock accurate. If a proof expires, the app blocks installation. Check the official releases for a newer version. A missing release cannot always be detected, especially before the first verified update or after clearing the cache.

Version 1.2.0 and later check up to 30 releases in pages of five. During verification, the installed app distinguishes an expired proof from one that is not yet valid. The offline verifier prints the signing generation and expiry time in UTC when it verifies a proof. New installations of an update previously staged by v1.0.0 can discard the old pending record after verifying its original signature. This never authorizes a new update without its required proof.

## Phone access

The [connection report](USAGE.md#connection-report) is a local text summary. Review it before copying. Opening the public issue form does not attach the text. No public usage receiver is configured. The [local trial](CONNECTION_STATS.md) requires separate consent. After five minutes of visible video in a UTC day, it accepts only the app version and a flag for qualifying on three or more of the last seven days. A receiver can see the source IP in transit. Only daily totals are stored in the database. Turning sharing off clears local usage progress.

Version 1.2.0 and later can save local [recordings and diagnostic ZIPs](USAGE.md#recording-and-diagnostics). A ZIP includes the actual video. Keep private captures out of issues, pull requests and public logs. Review every frame before deciding to share a clip.

Use your own PC and a trusted network. [Developer Mode](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) reduces some device protections. Minimizing or closing the window ends sharing and revokes local command access, even while the app stays in the system tray. End sharing before entering sensitive information. [Wi-Fi pairing](USAGE.md#wi-fi), [incoming clipboard sync](USAGE.md#clipboard) and [local commands](COMMANDS.md) have separate permissions.

In v1.2.0 and later, [wireless setup](USAGE.md#pair-without-a-cable) advertises a new display name and host identifier for each attempt, along with the selected PC address to the local network for up to two minutes. Start it only on a trusted LAN. Enter the code only on your own iPhone. Check the device name before approving access on the PC. Approval saves a pairing record in the library’s local cache and adds that phone to the app’s Wi-Fi list and any existing device allowlist. Keep pairing files private. Cancelling on the PC after entering the code may leave a pairing on the iPhone. [Revoke it on the phone](USAGE.md#remove-a-phone) if needed.

In **v1.0.0**, other programs in your Windows sign-in session can use enabled local commands. In v1.1.0 and later, compare the codes yourself and approve only the required access for one tool. Screen reads never extend the five-minute timeout. A requested image goes to the client. Keep CLI keys private. [Uninstall and revoke access](USAGE.md#uninstall-and-revoke-access) when you stop using this PC.

## 한국어

보안 문제가 있으면 [비공개로 제보해 주세요](https://github.com/HanChangHun/iphonedesk/security/advisories/new). 사용한 버전과 재현 순서만 알려 주세요. 기기 식별자, IP 주소, 계정, 페어링 파일, 클립보드 내용이나 개인 화면은 보내지 마세요. 일반 오류는 [이슈](https://github.com/HanChangHun/iphonedesk/issues)에 남겨 주세요.

[공식 배포 페이지](https://github.com/HanChangHun/iphonedesk/releases/tag/v1.4.2)에서 설치 파일을 받으세요. 1.4.2 설치 파일에는 Windows 코드 서명이 없어 게시자 경고가 뜰 수 있습니다. 다운로드 폴더에서 위의 PowerShell 명령을 실행하고 SHA-256 전체를 배포 페이지와 비교하세요. 해시는 파일 대조용이며 게시자의 신원을 보증하지 않습니다. 출처가 불분명하거나 값이 다르면 실행하지 마세요. [소스에서 직접 빌드](DEVELOPMENT.ko.md)할 수도 있습니다.

포터블 ZIP은 GitHub에 표시된 ZIP의 SHA-256과 대조하세요. 업데이트 서명은 설치 파일에만 적용됩니다. 포터블판에서는 **업데이트 → 지금 확인**을 눌러 공개 버전 목록을 확인할 수 있습니다. 설치 파일을 실행하거나 설치판의 업데이트 캐시를 변경하지 않습니다.

설치판은 실행 중 약 6시간마다 GitHub에서 새 버전을 확인합니다. iPhone 이름이나 식별자, 화면은 전송하지 않습니다. 접속한 서버에는 PC의 공인 IP가 보일 수 있습니다. **⋯ → 업데이트**에서 자동 확인을 끄거나 직접 확인할 수 있습니다. 처음 설치하거나 의존성이 바뀌면 PyPI에서 필요한 파일을 받습니다.

**설치 및 다시 시작**을 눌러야 다운로드가 시작됩니다. 앱은 버전, 다운로드 주소, 크기, SHA-256을 담은 파일의 Ed25519 서명을 검증하고 설치 파일을 실행하기 직전에 다시 확인합니다. 설치 프로그램은 새 버전이 시작 검사를 통과하면 실행 경로를 바꾸고 직전 버전을 보관합니다. 시험판은 더 최근 시험판과 정식판을 받으며, 정식판은 정식 업데이트만 받습니다.

직접 서명을 확인하려면 신뢰할 수 있는 경로로 별도 확보한 배포판 소스와 [Python 환경](DEVELOPMENT.ko.md)을 사용하세요. 설치 파일과 `update.json`, `update.sig`, `SHA256SUMS.txt`를 한 폴더에 저장하세요. 1.0.0보다 높은 버전은 `update-proof.json`도 필요합니다. 위의 `--verify` 명령에서 설치 파일 경로를 바꿔 소스 폴더에서 실행하세요. 설치 파일을 실행하거나 비공개 키를 읽지 않습니다.

**v1.1.0부터** 설치판은 새 버전의 설치 파일을 받기 전과 실행 직전에 서명자의 권한과 최대 180일의 유효기간을 추가로 검사합니다. 지금까지 검증한 가장 높은 버전과 서명 키 세대를 서명된 기록으로 업데이트 폴더에 보관합니다. v1.0.0에는 이전의 서명 검사만 적용됩니다. PC 시계가 정확한지 확인하세요. 유효기간이 지나면 앱에서 설치를 차단하므로 공식 배포 페이지에서 더 최근 버전을 확인하세요. 처음 업데이트하거나 기록을 지운 경우 등에는 배포 목록에서 새 버전이 누락돼도 알아내기 어렵습니다.

v1.2.0부터 배포 목록을 5개씩 나눠 최대 30개까지 확인합니다. 설치판은 서명을 검증할 때 유효기간이 지났는지, 아직 시작되지 않았는지 구분해 알려 줍니다. 오프라인 검증 도구는 추가 서명을 검증한 뒤 키 세대와 만료 시각을 UTC로 표시합니다. v1.0.0에서 업데이트를 마친 뒤 남은 대기 기록은 원래 서명을 확인하고 정리합니다. 새 업데이트에 필요한 추가 서명 검사는 그대로 유지합니다.

[연결 진단 요약](USAGE.ko.md#연결-진단-요약)은 PC에서 확인하는 텍스트입니다. 복사하기 전에 내용을 확인하세요. 공개 제보 양식을 열어도 요약은 첨부되지 않습니다. 사용 통계를 받는 공개 서버는 없습니다. [로컬 시험](CONNECTION_STATS.ko.md)에는 따로 동의해야 합니다. 하루에 화면을 5분 이상 표시하면 수신기는 앱 버전과 최근 7일 중 3일 이상 이 기준을 채웠는지만 받습니다. 통신 중 수신기에 IP 주소가 보일 수 있습니다. 집계 파일에는 일별 합계만 저장합니다. 공유를 끄면 PC에 저장한 누적 시간과 사용일을 지웁니다.

[녹화와 진단](USAGE.ko.md#녹화와-진단) 기능은 PC에 파일을 저장합니다. 진단 ZIP에는 실제 화면 영상이 포함됩니다. 개인 화면이 들어간 파일은 이슈, PR, 공개 로그에 올리지 마세요. 영상을 공유하기 전에 전체 구간을 확인하세요.

본인의 PC와 신뢰하는 네트워크를 사용하세요. [개발자 모드](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device)를 켜면 기기의 일부 보안 보호 수준이 낮아집니다. 창을 최소화하거나 닫으면 공유가 끝나고 로컬 명령 권한이 해제됩니다. 앱이 시스템 트레이에 남아 있어도 마찬가지입니다. 민감한 정보를 다루기 전에 공유를 끝내세요. [Wi-Fi 등록](USAGE.ko.md#wi-fi), [자동 복사](USAGE.ko.md#클립보드), [로컬 명령](COMMANDS.ko.md)은 각각 허용해야 합니다.

[무선 등록](USAGE.ko.md#케이블-없이-등록하기)을 시작하면 매번 새로 만든 표시 이름과 호스트 식별자, 선택한 PC 주소를 최대 2분 동안 로컬 네트워크에 알립니다. 신뢰할 수 있는 네트워크에서만 진행하세요. 인증번호는 본인 iPhone에만 입력하고 PC에서 기기 이름을 확인한 뒤 승인하세요. 승인하면 라이브러리의 로컬 캐시에 페어링 기록이 저장되고 앱의 Wi-Fi 목록에 기기가 추가됩니다. 별도 허용 목록을 쓰고 있다면 그 목록에도 추가됩니다. 페어링 파일은 다른 사람과 공유하지 마세요. 번호 입력 후 PC에서 취소해도 iPhone에는 기록이 남을 수 있습니다. 필요하면 [iPhone에서 페어링을 해제하세요](USAGE.ko.md#목록에서-기기-빼기).

**v1.0.0**에서 로컬 명령을 허용하면 같은 Windows 로그인 세션의 다른 프로그램도 접근할 수 있습니다. v1.1.0부터는 확인 번호를 직접 대조하고 도구 하나에 필요한 권한만 허용하세요. 화면을 조회해도 5분 제한은 연장되지 않습니다. 요청한 화면은 해당 클라이언트로 전달됩니다. CLI 키를 공유하지 마세요. 사용을 중단할 때는 [앱 삭제와 PC 권한 해제](USAGE.ko.md#앱-삭제와-pc-권한-해제) 절차를 확인하세요.
