# Security

[한국어](#한국어) · **[Report a vulnerability privately](https://github.com/HanChangHun/iphonedesk/security/advisories/new)** · [Report a non-security bug](https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml)

If you find a vulnerability in the latest release, report it privately with the app version and steps to reproduce it. Leave out device IDs, IP addresses, account names, pairing files, clipboard contents and personal screenshots.

## Verify the first download

The installer isn't code-signed, so Windows may show **Unknown publisher**. Check the hash before you run it, and leave Windows security features on.

1. Open PowerShell in the folder with the installer and run this command.

   ```powershell
   Get-FileHash .\iPhoneDesk-*-Setup-x64.exe | Format-List
   ```

2. Compare `Hash` with the SHA-256 for the same file on the [release page](https://github.com/HanChangHun/iphonedesk/releases). Upper and lower case don't matter.

**If the two don't match, don't run the file.** For the portable ZIP, use the ZIP's filename in the same command.

<details>
<summary>Verify the update signature too</summary>

Get the source from a place you trust and [set up Python](DEVELOPMENT.md#environment). Download the installer, `update.json`, `update.sig`, `update-proof.json` and `SHA256SUMS.txt` into one folder. Then run this from the project folder with the path to your installer.

```powershell
.\.venv\Scripts\python.exe -I -B tools\sign_release.py --verify ..\downloads\iPhoneDesk-3.0.1-Setup-x64.exe
```

If it passes, you'll see `verified` and the expiry time in UTC. The installer isn't run.

For the portable edition, download the ZIP and `portable-update.json` from the same release into one folder. Use the ZIP path with `--verify`. If the release has no signed ZIP record, compare the hash instead.

</details>

<details>
<summary>How updates work</summary>

The installed app checks GitHub about every six hours. GitHub can see your IP address but gets nothing about your iPhone or its screen. To stop automatic checks, open [**⋯ → Settings → General → Updates**](USAGE.md#windows-startup-and-updates) and clear **Automatically check for updates**.

Before installing, the app checks the update's version, URL, size and SHA-256 against an [Ed25519 signature](../app/iphonedesk/update_key.py). If anything doesn't match, you stay on your current version. If the app says the signature has expired, check your PC clock and look for a newer release.

</details>

## Phone access and privacy

- [Developer Mode](USAGE.md#developer-mode) weakens some iPhone protections. Use it only with your own PC, and [use Wi-Fi](USAGE.md#wi-fi) only on a network you trust.
- When you can, stop sharing before you enter a password or pay. This also turns off [local command access](COMMANDS.md).
- [Unlock with passcode](USAGE.md#unlock-with-passcode) is off until you allow it for an iPhone. The passcode is sent once to that iPhone and isn't stored or logged. AI chat and local commands can't use it. Other software running on your PC may still read what you type, so allow it only on a PC you trust.
- [Attachments](USAGE.md#attach-files) in AI chat go to the AI provider. The app reads each document in a separate process with limited memory and time, and sends only its text. Text in a file could trick the AI into acting on the iPhone, so turn off iPhone control for files you don't trust.
- Links in AI replies open only when you click them, and only web addresses work. If a link's text names a different site, the real site appears next to it.
- [PC folder access](USAGE.md#pc-folder) for AI chat is off until you choose a folder. The AI can read and edit text files only inside that folder and can't delete or move them. Text on the iPhone screen could trick it into changing notes or sending their contents. What it reads goes to the AI provider, so don't choose a folder with passwords or personal information.
- [Web search](USAGE.md#web-search) for AI chat is off until you turn it on. A separate AI process does the search without the chat, the iPhone screen or the PC folder. Text on the screen or in a note could still trick the chat into putting private details in a query, and text on a web page could trick it into acting on the iPhone or changing a note.
- **[Diagnostic ZIPs](USAGE.md#recording-and-diagnostics) contain video of your screen.** Don't post them publicly, and read a [connection report](USAGE.md#troubleshooting) before you share it.

[Revoke PC access](USAGE.md#uninstall-and-revoke-access) · [Privacy](USAGE.md#privacy) · [Usage statistics](CONNECTION_STATS.md)

---

## 한국어

[English](#security) · **[보안 문제 비공개 제보](https://github.com/HanChangHun/iphonedesk/security/advisories/new)** · [일반 오류 제보](https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml)

최신 버전에서 보안 문제를 찾았다면 앱 버전과 재현 방법을 비공개로 보내 주세요. 기기 식별자, IP 주소, 계정 이름, 페어링 파일, 클립보드 내용, 개인 화면은 빼 주세요.

### 설치 파일 확인하기

설치 파일에 코드 서명이 없어 Windows가 **알 수 없는 게시자**라고 경고할 수 있습니다. Windows 보안 기능은 켜 둔 채로 해시를 확인하고 실행하세요.

1. 설치 파일이 있는 폴더에서 PowerShell을 열고 이 명령을 실행합니다.

   ```powershell
   Get-FileHash .\iPhoneDesk-*-Setup-x64.exe | Format-List
   ```

2. `Hash` 값을 [배포 페이지](https://github.com/HanChangHun/iphonedesk/releases)에 있는 같은 파일의 SHA-256과 비교합니다. 대소문자는 달라도 됩니다.

**값이 다르면 실행하지 마세요.** 포터블 ZIP은 같은 명령에 ZIP 파일 이름을 넣어 확인합니다.

<details>
<summary>업데이트 서명까지 확인하기</summary>

믿을 수 있는 경로로 소스를 받아 [Python 환경](DEVELOPMENT.ko.md#개발-환경)을 준비합니다. 설치 파일과 `update.json`, `update.sig`, `update-proof.json`, `SHA256SUMS.txt`를 한 폴더에 받고 프로젝트 폴더에서 실행합니다. 설치 파일 경로는 알맞게 바꾸세요.

```powershell
.\.venv\Scripts\python.exe -I -B tools\sign_release.py --verify ..\downloads\iPhoneDesk-3.0.1-Setup-x64.exe
```

통과하면 `verified`와 만료 시각(UTC)이 나옵니다. 설치 파일은 실행하지 않습니다.

포터블판은 같은 버전의 ZIP과 `portable-update.json`을 한 폴더에 받으세요. 위 명령의 `--verify` 뒤에 ZIP 경로를 넣으면 됩니다. 서명 정보가 없는 이전 버전은 해시를 비교하세요.

</details>

<details>
<summary>업데이트 확인과 설치</summary>

설치판은 약 6시간마다 GitHub에서 새 버전을 확인합니다. GitHub는 PC의 IP 주소를 볼 수 있지만 iPhone 정보나 화면은 받지 않습니다. 자동 확인을 중지하려면 [**⋯ → 설정 → 일반 → 업데이트**](USAGE.ko.md#windows-자동-실행과-업데이트)에서 **업데이트 자동 확인**을 끄세요.

앱은 업데이트를 설치하기 전에 버전, 주소, 크기, SHA-256을 [Ed25519 서명](../app/iphonedesk/update_key.py)과 대조합니다. 하나라도 다르면 설치하지 않고 현재 버전을 유지합니다. 서명이 만료됐다고 나오면 PC 시계가 맞는지 확인하고 새 버전을 찾아보세요.

</details>

### iPhone 접근 권한과 개인정보

- [개발자 모드](USAGE.ko.md#개발자-모드)를 켜면 iPhone의 일부 보안 기능이 약해집니다. 본인 PC에서만 쓰고, [Wi-Fi](USAGE.ko.md#wi-fi)는 믿을 수 있는 네트워크에서만 쓰세요.
- 앱 비밀번호를 입력하거나 결제하기 전에 되도록 화면 공유를 끝내세요. [로컬 명령 권한](COMMANDS.ko.md)도 함께 해제됩니다.
- [암호로 잠금 해제](USAGE.ko.md#암호로-잠금-해제)는 iPhone마다 허용해야 켜집니다. 암호는 그 iPhone에 한 번만 보내고 저장하거나 기록하지 않습니다. AI 대화와 로컬 명령은 이 기능을 쓸 수 없습니다. PC에서 실행 중인 다른 프로그램이 입력 내용을 읽을 수도 있으니 믿을 수 있는 PC에서만 허용하세요.
- AI 대화에 [첨부한 파일](USAGE.ko.md#파일-첨부)의 내용은 AI 제공자에게 전송됩니다. 앱은 메모리와 시간을 제한한 별도의 프로세스에서 문서를 읽고 글자만 보냅니다. 파일에 적힌 글에 속아 AI가 iPhone을 조작할 수도 있으니, 믿을 수 없는 파일을 첨부할 때는 iPhone 조작을 끄세요.
- AI 답변의 링크는 직접 눌러야 열리고, 웹 주소만 열 수 있습니다. 링크에 적힌 사이트가 실제와 다르면 실제 사이트를 옆에 표시합니다.
- AI 대화의 [PC 폴더](USAGE.ko.md#pc-폴더) 접근은 폴더를 골라야 켜집니다. AI는 그 폴더 안의 텍스트 파일만 읽거나 고칠 수 있고, 파일을 지우거나 옮기지는 못합니다. iPhone 화면의 글에 속아 노트를 잘못 고치거나 내용을 메시지로 보낼 수도 있습니다. 읽은 내용은 AI 제공자에게 전송되니 비밀번호나 개인 정보가 든 폴더는 고르지 마세요.
- AI 대화의 [웹 검색](USAGE.ko.md#웹-검색)은 직접 켜야 쓸 수 있습니다. 검색은 대화와 iPhone 화면, PC 폴더를 볼 수 없는 별도의 AI가 맡습니다. 그래도 대화 중인 AI가 화면이나 노트의 글에 속아 개인 정보를 검색어에 넣거나, 웹 페이지의 글에 속아 iPhone을 조작하고 노트를 고칠 수 있습니다.
- **[진단 ZIP](USAGE.ko.md#녹화와-진단)에는 실제 화면 영상이 들어 있습니다.** 공개된 곳에 올리지 마세요. [연결 진단 요약](USAGE.ko.md#문제-해결)도 읽어 본 뒤에 공유하세요.

[PC 권한 해제](USAGE.ko.md#앱-삭제와-pc-권한-해제) · [개인정보](USAGE.ko.md#개인정보) · [사용 통계](CONNECTION_STATS.ko.md)
