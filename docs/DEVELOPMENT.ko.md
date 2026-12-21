# iPhoneDesk 개발 안내

[README](README.ko.md) · [English](DEVELOPMENT.md) · [사용법](USAGE.ko.md) · [기여 안내](CONTRIBUTING.ko.md) · [로드맵](ROADMAP.ko.md)

## 개발 환경

Windows x64와 Python 3.13을 사용합니다. 쓰기 권한이 있는 저장소 폴더에서 [app/Setup.cmd](../app/Setup.cmd)를 실행합니다. 스크립트는 `.venv`를 만들고 [requirements.txt](../requirements.txt)에 지정된 Windows x64 휠의 SHA-256을 확인하고 설치한 뒤 의존성과 앱 모듈을 확인합니다. iPhone 설정은 변경하지 않습니다. 아래 명령은 프로젝트 루트에서 PowerShell로 실행합니다.

소스판은 `app\iPhoneDesk.cmd`로 실행합니다. 기존 소스판에서 사용하던 `.venv`와 기기 등록 정보, Wi-Fi 주소, 창 설정은 프로젝트 루트에 그대로 둡니다. 소스판을 사용하는 MCP 클라이언트의 스크립트 경로는 `app\deskctl.py`로 바꾸세요. 설치판의 `deskctl.exe` 경로는 그대로입니다.

패키지 버전과 해시는 `requirements.txt`에서만 수정하세요. 변경 사항이 `main`에 반영되면 GitHub가 이 파일을 읽어 [의존성 그래프](https://github.com/HanChangHun/iphonedesk/network/dependencies)를 갱신합니다. `pip install -r requirements.lock` 명령도 그대로 쓸 수 있습니다. 기존 실행 프로그램과 호환되고 업데이트 시 패키지를 재사용할 수 있도록 설치판과 포터블판에는 전체 목록을 `app/requirements.lock`에 담습니다.

## 오프라인 테스트

```powershell
.\.venv\Scripts\python.exe -B tools\verify.py
# 같은 검사에 합성 HEVC 영상 1분을 추가합니다.
.\.venv\Scripts\python.exe -B tools\verify.py --soak
```

모의 입력과 영상, 기기 서비스로 제스처, 글 입력, 클립보드 전송, 앱과 알림 센터, 잠금 화면 간의 전환을 검사합니다. 하단 버튼 간격, 창 크기 조절과 FancyZones에 필요한 Windows 창 속성도 검사합니다. Wi-Fi 테스트에서는 등록, 기기 일치 여부, 로컬 네트워크 선택과 연결 취소를 확인합니다. 기기 선택 테스트에서는 이름이 같은 두 기기, IP 주소 변경, USB와 Wi-Fi 중복 표시, 선택한 기기가 사라지는 경우를 확인합니다. 개별 앱이 입력을 받아들이는지는 실제 기기에서 확인해야 합니다.

[검사 도구](../tools/verify.py)는 [실행 환경 검사](../app/selfcheck.py)와 오프라인 테스트를 실행합니다. 기기 선택 화면만 검사하려면 프로젝트 루트에서 `.\.venv\Scripts\python.exe -B -m unittest tests.test_picker`를 실행하세요.

| 검사 대상 | 테스트 |
| --- | --- |
| Windows 화면 | [창과 입력](../tests/test_desk.py), [기기 선택과 보기 전용](../tests/test_picker.py), [작업 표시줄](../tests/test_taskbar.py) |
| AI 대화 | [대화창과 권한](../tests/test_chat_ui.py), [기록](../tests/test_chat_history.py), [CLI 실행](../tests/test_chat_process.py), [Codex](../tests/test_chat.py), [Claude Code](../tests/test_claude.py), [iPhone 도구](../tests/test_chat_access.py) |
| 기기 연결 | [USB와 CoreDevice](../tests/test_link.py), [무선 등록과 이미지 준비](../tests/test_pairing.py), [Wi-Fi 탐색](../tests/test_wireless.py), [저장 주소](../tests/test_wifi_address.py), [늦은 응답과 연결 변경](../tests/test_sessions.py) |
| [사용 통계와 연결 진단](CONNECTION_STATS.ko.md) | [연결 진단 요약과 동의 화면](../tests/test_diagnostics.py), [이 PC 안에서 전송·철회·집계 검사](../tests/test_metrics.py) |
| 화면 공유 | [입력 대기열](../tests/test_inputs.py), [영상 복구](../tests/test_stability.py), [화질](../tests/test_picture.py), [클립보드 전송](../tests/test_clipboard.py), [로컬 명령](../tests/test_commands.py) |
| 배포 | [설치와 배포 파일 구성](../tests/test_setup.py), [업데이트](../tests/test_updates.py), [시작 설정과 포터블 메뉴](../tests/test_preferences.py) |

[공통 테스트 코드](../tests/fixtures.py)는 화면에 표시하지 않는 Qt 창, 합성 영상 프레임, 모의 서비스를 준비합니다. 모든 항목을 확인하려면 Windows의 기본 Qt 설정을 사용하세요. `QT_QPA_PLATFORM=offscreen`으로 실행할 때 Qt가 글꼴을 하나도 찾지 못하면 테스트에서 Windows에 설치된 글꼴을 불러옵니다. 이 환경에서는 실제 Win32 창이 필요한 검사를 건너뜁니다. 클립보드 검사는 iPhone과 Windows 양쪽을 모의 환경에서 진행합니다. [검사 도구](../tools/verify.py)는 [tests/](../tests/)에서 `test_*.py` 파일을 자동으로 찾습니다.

앱 모듈을 추가할 때는 [APP_MODULES](../app/support.py)에 모듈 이름을 넣고 [.gitignore](../.gitignore)에서 파일을 허용하세요. Windows 설치판과 포터블판은 이 목록을 함께 사용합니다. 검사 도구는 임시 설정 폴더를 만든 뒤 각 모듈을 불러온 경로를 확인합니다. 테스트는 USB와 Wi-Fi 등록 정보, 저장 주소, 창 설정과 업데이트 캐시를 이 임시 폴더에서 관리합니다. 설치 테스트는 앱, CLI, 실행 환경 검사에서 참조하는 소스와 배포 목록을 대조합니다.

Ruff를 설치했다면 프로젝트 루트에서 `ruff check .`과 `ruff format --check .`을 실행할 수 있습니다. [ruff.toml](../ruff.toml)은 Python 3.13과 줄 길이 110자를 기준으로 사용합니다. 앱을 실행할 때는 Ruff가 필요하지 않습니다.

영상 검사는 메모리에서 합성한 1206 × 2622 영상을 초당 60프레임으로 공급해 884 × 1922로 조절하고 중간에 2.6초간 멈춥니다. 입력 차단과 복구 요청, 영상 재개, 종료 후 남은 프레임을 검사합니다. 별도 모의 검사에서는 한글 조합 확정, 메뉴 언어 전환, 최소화와 복원, 화면이 변하지 않는 동안의 연결 유지도 확인합니다. 이 수치로는 무선 전송 성능을 판단할 수 없습니다.

## Windows 설치 파일 빌드

Windows x64에서 Python 3.13과 64비트 .NET Framework C# 컴파일러가 필요합니다. 프로젝트 가상환경에서 빌드하면 지정된 버전의 `packaging`을 사용해 내장 Python과 호환되는 의존성 파일을 선택합니다. 출력 폴더는 아직 없는 경로를 쓰세요. 캐시와 결과물은 모두 저장소 밖에 둡니다.

```powershell
.\.venv\Scripts\python.exe -B tools\build_release.py --out ..\desk-setup --cache ..\desk-cache
```

[빌드 도구](../tools/build_release.py)는 CPython 내장용 배포본의 해시와 각 의존성 파일의 출처, 버전, SHA-256을 검사합니다. [설치 코드](../tools/bootstrap.py)는 이전 버전의 라이브러리 목록과 파일 내용을 검증한 뒤에만 해당 파일과 해시를 새 버전의 파일 목록에 재사용합니다. 실행 경로를 바꾸기 전에 새 폴더의 모든 파일을 다시 읽어 목록과 대조합니다.

의존성을 바꾸면 깨끗하게 설치한 뒤 `package_inventory`로 새 목록을 검토하고 `REUSE_HASH`를 갱신하세요. 값이 다르면 설치 파일이 원본 패키지를 다시 받습니다.

[업데이트 검증](../app/iphonedesk/updates.py)과 [서명 도구](../tools/sign_release.py)는 별개입니다. 설치 파일 빌드에는 서명 키가 필요 없습니다. 포크를 배포한다면 프로젝트 주소와 공개 키를 직접 관리하고, 독자적인 업데이트 체계를 마련하기 전까지 업데이트 기능을 끄세요. [설치 테스트](../tests/test_setup.py)와 [업데이트 테스트](../tests/test_updates.py)는 임시 폴더와 일회용 키를 씁니다.

1.0.0 이후에도 `update.json`에는 버전, 주소, 크기, SHA-256만 기록하고 최초 키로 `update.sig`를 서명합니다. 별도 파일인 `update-proof.json`에 원본 목록의 해시, 발급·만료 시각과 배포 키 세대를 서명합니다. 최초 키가 위임한 배포 키를 쓰더라도 이전 설치판이 신뢰하는 서명은 유지합니다. [다운로드 검증 방법](SECURITY.md#한국어)을 참고하세요. 빌드와 테스트에는 게시자의 키 파일이나 오프라인 백업을 사용하지 마세요.

### 게시자 서명 암호 저장

배포용 PC에서만 선택적으로 `tools\sign_release.py --remember-passphrase pinned`를 실행하세요. 프로젝트 가상환경의 Python으로 실행하면 기존 키를 검증한 다음 이 PC의 현재 계정에 Windows 자격 증명으로 저장합니다. 이후 `--sign`은 저장한 암호를 사용합니다. 같은 계정으로 실행되는 다른 프로그램도 이 자격 증명을 읽을 수 있습니다. 암호와 오프라인 백업은 별도로 보관하세요.

`--forget-passphrase pinned`는 저장한 암호만 지웁니다. 별도의 배포 키를 위임했다면 `pinned` 대신 `release`를 지정해 해당 암호를 관리하세요. 키를 교체한 뒤에는 새 암호를 등록하세요. 백업 복원과 키 교체는 계속 직접 암호를 입력해야 합니다.

새로 설치하면 실행 파일 이름은 `iPhoneDesk.exe`입니다. 1.x에서 업데이트하면 기존 설치 경로와 이전 실행 파일을 유지하므로 고정한 바로가기와 `deskctl` 등록이 계속 작동합니다. 업데이트 서명, Windows 자격 증명, 로컬 명령에 쓰는 기존 식별자는 바꾸지 마세요.

## 포터블판 빌드

2.0.0부터 설치 파일은 `iPhoneDesk-2.0.0-Setup-x64.exe`, 포터블판은 `iPhoneDesk-2.0.0-Portable-x64.zip`처럼 구분합니다. 릴리스 안내에 설치판을 먼저 소개하고 포터블 ZIP 옆에 수동 업데이트가 필요하다고 표시하세요. ZIP의 확인 파일은 같은 이름 뒤에 `.sha256`을 붙입니다. 기존 1.x 다운로드 링크는 `-windows-x64.zip`을 유지합니다.

Windows x64용 CPython 3.13과 .NET Framework의 64비트 C# 컴파일러가 필요합니다. 새 출력 폴더를 사용하세요. 첫 명령은 패키지 휠을 다운로드하며 이후 빌드와 검사는 오프라인으로 실행할 수 있습니다.

```powershell
py -3.13 -m pip --isolated download --require-hashes --only-binary=:all: -r requirements.txt --dest ..\desk-wheels
py -3.13 -B tools\build_portable.py --wheels ..\desk-wheels --out ..\desk-review
& '..\desk-review\iPhoneDesk\runtime\python.exe' -I -B tools\verify.py --soak
```

[빌드 도구](../tools/build_portable.py)는 지정된 앱 파일, Python 런타임과 표준 라이브러리, 해시를 대조한 휠로 폴더를 구성합니다. [실행 파일](../tools/windows/Launcher.cs)과 Python으로 각각 자체 검사를 실행한 뒤 ZIP과 SHA-256 파일을 만듭니다. 설정, 페어링 기록, Apple 개발자 이미지와 소스 폴더의 가상 환경은 복사하지 않습니다.

빌드할 때 전체 휠의 해시를 확인합니다. 앱에서 쓰지 않는 충돌 보고 도구용 `symbolicator-server`는 포터블 ZIP과 그 안의 패키지 목록에서 제외합니다. 설치판은 기존과 같이 전체 패키지를 PyPI에서 직접 받습니다.

포터블판은 **업데이트 → 지금 확인**을 눌렀을 때만 배포 목록을 확인합니다. ZIP의 해시는 파일 대조용입니다. [검수 순서](REVIEW.ko.md)에 따라 실제 기기에서 확인하세요.

## README 데모

README의 [짧은 Wi-Fi 시연](wifi.gif)만 다시 만들려면 `--readme`를 붙이세요. 아래 명령은 전체 시연과 정지 화면, 기기 선택 화면을 만듭니다.

```powershell
.\.venv\Scripts\python.exe tools\demo.py
```

[데모 생성 코드](../tools/demo.py)는 실제 Qt 조작부를 화면 밖에서 그리고, 예시 앱과 커서 동작을 합쳐 [GIF](demo.gif)와 [정지 화면](overview.png)을 만듭니다. [기기 선택 화면](devices.png)은 가상의 기기 이름과 IP 주소로 만듭니다. Windows 글꼴과 Pillow를 사용합니다. 실제 iPhone에 연결하거나 클립보드를 읽거나 PC 화면을 캡처하지 않습니다. 정지 화면만 만들 때는 명령 뒤에 `--poster-only`를 붙이세요.

## 웹사이트

[영어 페이지](index.html)와 [한국어 페이지](ko/index.html)는 HTML로 작성하고, [스타일](site/style.css)과 [시연 영상 조작부](site/site.js)를 함께 씁니다. GitHub Pages가 `main`의 `docs/`를 배포합니다. 프로젝트 주소 아래에서도 두 페이지가 열리도록 파일 경로는 상대 경로로 적습니다. 별도 빌드나 실기기는 필요하지 않습니다.

저장소 루트에서 다운로드 링크를 검사하고 로컬 서버를 실행합니다. 새 버전을 준비하면서 기존 공개 링크를 확인하려면 검사 명령에 `--published-version 1.4.3`처럼 현재 공개 버전을 지정하세요. 배포 전에는 이 옵션을 빼고 앱 버전과 링크가 일치하는지 확인하세요.

```powershell
py -3.13 -B tools\verify_site.py
py -3.13 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

`http://127.0.0.1:8000/`와 `http://127.0.0.1:8000/ko/`에서 장면 이동, 일시 정지, 도움말을 펼친 상태에서 언어 전환을 확인하세요. 폭이 좁은 화면과 동작 줄이기 설정도 확인합니다. 서버를 종료할 때는 Ctrl+C를 누르세요.

두 페이지는 [Wanted Sans v1.0.3](https://github.com/wanteddev/wanted-sans/tree/v1.0.3)에서 필요한 글자만 추려 사이트에 함께 배포합니다. 글꼴에는 [SIL Open Font License](site/wanted-sans-OFL.txt)가 적용됩니다. 새 한글 글자를 추가하면 [원본 가변 글꼴](https://github.com/wanteddev/wanted-sans/blob/v1.0.3/packages/wanted-sans/fonts/variable/WantedSansVariable.ttf)을 받아 아래 명령으로 웹 글꼴을 갱신하세요. FontTools와 Brotli는 글꼴을 다시 만들 때만 필요합니다.

```powershell
py -3.13 -m fontTools.subset WantedSansVariable.ttf --unicodes="U+0020-007E,U+00A0-00FF,U+2000-206F,U+2190-21FF" --text-file=docs/ko/index.html --flavor=woff2 --name-IDs="*" --name-languages="*" --no-recalc-timestamp --output-file=docs/site/wanted-sans.woff2
```

시연 내용이 달라진 경우에만 영상을 다시 만듭니다. FFmpeg에서 libx264 인코더를 쓸 수 있으면 `.\.venv\Scripts\python.exe tools\demo.py --site-video`를 실행하세요. GIF와 같은 예시 화면을 쓰고, 두 페이지의 기기 윤곽을 영상에 맞춥니다. 개인 화면을 녹화한 파일은 사용하지 않습니다.

AI 대화 예시를 다시 만들려면 FFmpeg를 설치한 Windows에서 `.\.venv\Scripts\python.exe tools\demo_ai.py`를 실행하세요. 결과는 `docs/site/ai/`에 저장됩니다. `--posters-only`로 정지 화면만 확인하거나 `--language ko`로 한국어만 만들 수 있습니다. 임시 대화 기록과 시연용으로 만든 화면과 답변을 실제 앱의 대화창에 넣어 그립니다. iPhone에 연결하거나 AI 도구를 실행하지 않습니다. 시연 코드와 두 언어의 README, 사이트에서 요청 문장을 일치시키고, 좁은 화면에서도 세 예시의 링크와 언어 전환, 재생을 확인하세요.

## 실제 기기에서 확인하기

[시작하기](README.ko.md#시작하기)를 따라 준비합니다. 신뢰를 승인한 본인 iPhone을 연결한 상태에서 다음 명령을 실행하면 화면 공유를 새로 시작하지 않고 미디어 세션 수를 확인합니다. 기기 식별자는 출력하지 않습니다.

```powershell
.\.venv\Scripts\python.exe app\probe.py
# Wi-Fi 등록 후에는 케이블을 뺀 상태에서 무선 경로를 확인할 수 있습니다.
.\.venv\Scripts\python.exe app\probe.py --wifi
```

조건에 맞는 iPhone이 여러 대면 명령줄에서는 기기를 임의로 선택하지 않습니다. 앱에서 기기를 고르고 **화면 공유 상태 확인**을 누르세요.

직접 확인하려면 [app/iPhoneDesk.cmd](../app/iPhoneDesk.cmd)를 실행하세요. 민감한 정보가 없는 앱에서 클릭과 드래그를 확인하고, 다른 앱으로 전환해 [도시 검색](USAGE.ko.md#처음-조작해-보기)을 시도하세요. 공유를 종료한 뒤 세션 수를 다시 확인하세요. 무선 연결만 시험하려면 USB를 빼고 목록을 새로고침한 뒤 같은 iPhone에 다시 연결하세요.

**무선 첫 등록은 별도로 확인하세요.** 기존 페어링을 지우지 말고 이 PC에 등록한 적 없는 본인 소유의 테스트용 iPhone을 사용하세요. USB를 뺀 상태로 [무선 등록](USAGE.ko.md#케이블-없이-등록하기)을 시작하세요. 번호 입력 전에 취소한 뒤 PC가 검색 목록에서 사라지는지 확인하세요. 다시 시작해 등록을 마치고 **Wi-Fi 연결**을 누르기 전까지 화면 공유가 시작되지 않는지 확인하세요. 재시동 뒤 개발자 이미지 준비와 재연결도 확인하세요. 인증번호나 실제 기기 정보는 보고서에 넣지 마세요.

## 코드 구성

| 위치 | 역할 |
| --- | --- |
| [desk.py](../app/desk.py), [deskctl.py](../app/deskctl.py), [probe.py](../app/probe.py), [selfcheck.py](../app/selfcheck.py) | 앱, CLI, 기기 상태 조회, 오프라인 환경 검사를 실행합니다. |
| [support.py](../app/support.py) | 버전, 로컬 설정 경로와 Windows 배포 파일 목록을 관리합니다. |
| [app/iphonedesk/](../app/iphonedesk/) | 연결 작업과 업데이트 검증 코드를 담고 있습니다. |
| [app/iphonedesk/ui/](../app/iphonedesk/ui/) | Qt 창, 키보드, 화면 표시와 작업 표시줄 연동을 담당합니다. |
| [app/iphonedesk/device/](../app/iphonedesk/device/) | USB와 Wi-Fi 연결, 영상과 클립보드 전송을 처리합니다. |
| [app/iphonedesk/commands/](../app/iphonedesk/commands/) | CLI, MCP, 명령 권한 확인과 로컬 파이프 통신을 담당합니다. |
| [tests/](../tests/) | 기능별 오프라인 테스트와 공통 모의 데이터를 관리합니다. |
| [tools/](../tools/), [tools/windows/](../tools/windows/) | 검증과 빌드에 쓰는 Python 도구와 Windows 실행기·설치 프로그램의 C# 소스를 담고 있습니다. |
| [docs/](./) | 한국어와 영어 문서, 홈페이지와 시연 자료를 관리합니다. |

### 주요 파일

- [language.py](../app/iphonedesk/ui/language.py)는 Windows 표시 언어와 메뉴에서 선택한 언어를 적용합니다.
- [window.py](../app/iphonedesk/ui/window.py)는 기본 창에서 연결 상태, 메뉴와 Windows 이벤트를 관리합니다.
- [대화창](../app/iphonedesk/ui/chat.py)은 대화별로 본문과 모델 설정을 저장합니다. [설정 메뉴](../app/iphonedesk/ui/chat_settings.py)는 별도 CLI 프로세스에서 대화 내용을 보내지 않고 모델 목록을 확인합니다. [Codex](../app/iphonedesk/chat.py)는 격리된 동적 도구를, [Claude Code](../app/iphonedesk/claude.py)는 앱 내부 MCP 서버를 사용합니다. 두 제공자 모두 현재 대화에 발급한 권한으로만 [PhoneAccess](../app/iphonedesk/commands/chat.py)를 호출합니다. 오프라인 테스트는 모의 메시지를 사용하므로 계정이 필요 없습니다.
- [picker.py](../app/iphonedesk/ui/picker.py)는 기기 선택 화면, Wi-Fi 재탐색과 등록 확인을 담당합니다.
- [widgets.py](../app/iphonedesk/ui/widgets.py)는 기기 목록, 첫 연결 안내, 제목 표시줄과 대화 상자를 구성합니다. [style.py](../app/iphonedesk/ui/style.py)는 아이콘, 색상과 Qt 스타일을 정의합니다.
- [keyboard.py](../app/iphonedesk/ui/keyboard.py)는 Windows 키 입력과 한글 조합을 처리합니다. [screen.py](../app/iphonedesk/ui/screen.py)는 화면을 그리고 마우스와 휠 입력을 iPhone 제스처로 변환합니다.
- [connection.py](../app/iphonedesk/connection.py)는 사용자가 선택한 기기와 연결 방식에 맞춰 연결을 준비합니다. 사용자가 연결을 취소하거나 기기를 바꾸거나 Windows가 잠기면 늦게 온 응답을 무시합니다. 이전 터널을 닫은 뒤 다음 요청을 처리합니다.
- [engine.py](../app/iphonedesk/engine.py)는 연결 작업을 실행하고 화면 공유를 시작하거나 종료할 때 필요한 자원을 관리합니다.
- [inputs.py](../app/iphonedesk/inputs.py)는 화면을 공유할 때마다 마우스, 키보드와 로컬 명령을 처리할 대기열을 만듭니다. 현재 연결에서 보낸 글만 전송 완료로 처리하고 입력 장치도 현재 연결에서만 복구합니다.
- [recovery.py](../app/iphonedesk/recovery.py)는 영상 서비스 중단과 기기 연결 끊김을 구분합니다. [복구 테스트](../tests/test_recovery.py)에서 재시도 취소, 기기 확인, 오래된 화면의 입력 차단을 검사합니다.
- [녹화 메뉴](../app/iphonedesk/ui/media.py)는 공유할 때마다 새로 만든 [미디어 세션](../app/iphonedesk/media/session.py)에 요청을 보냅니다. [capture.py](../app/iphonedesk/media/capture.py)는 최근 화면을 제한된 메모리에 보관합니다. [녹화](../app/iphonedesk/media/movie.py)와 [진단 로그](../app/iphonedesk/media/diagnostics.py)는 같은 밀리초 시계를 사용합니다. [audio.py](../app/iphonedesk/media/audio.py)는 iPhone 시스템 출력과 Windows waveOut을 연결합니다. [파일](../tests/test_capture.py), [재생](../tests/test_audio.py), [메뉴](../tests/test_media_ui.py)를 기기 없이 검사할 수 있습니다.
- [video.py](../app/iphonedesk/video.py)는 수신한 영상 패킷을 묶고 새 키 프레임을 요청할 시점을 결정합니다. 화면에 변화가 없는 경우와 수신이 끊긴 경우를 구별하고, 마지막 화면을 받은 지 오래됐다면 송신 기록과 수신 기록이 일치해야 입력을 허용합니다.
- [picture.py](../app/iphonedesk/device/picture.py)는 HEVC 영상을 디코딩하고 여백을 찾아 모니터 픽셀에 맞게 크기를 조절합니다. 움직임이 멎은 뒤 새 화면을 요청할 시점도 계산합니다.
- [cli.py](../app/iphonedesk/commands/cli.py)는 CLI와 표준 입출력 기반 MCP를 제공합니다. [local_pipe.py](../app/iphonedesk/commands/local_pipe.py)는 현재 로그인 세션 안에서 새 난수, 프로세스 ID, 클라이언트 종류와 요청 본문에 대한 서명을 매번 확인합니다. [control.py](../app/iphonedesk/commands/control.py)는 사용자가 승인한 도구와 권한, 5분 제한, 공유 상태, 영상과 일회용 화면 ID를 검사합니다. 조작은 기존 입력 대기열을 거칩니다. 테스트에는 임의의 파이프 이름과 모의 기기를 사용합니다.
- [clipboard.py](../app/iphonedesk/device/clipboard.py)는 사용자가 복사나 붙여넣기를 실행할 때 PC 클립보드를 읽고, 자동 복사를 켠 기기의 새 복사 알림을 처리합니다. PC 입력 중 앱이 바꾼 내용은 건너뛰고, Windows 클립보드가 전송 도중 바뀌면 덮어쓰지 않습니다.
- [link.py](../app/iphonedesk/device/link.py)는 USB 연결, 화면 공유, 입력과 클립보드 전송을 담당합니다.
- [pairing.py](../app/iphonedesk/device/pairing.py)는 선택한 사설 IPv4 주소에서 iPhone 한 대의 요청을 기다립니다. 인증번호 입력과 PC 승인이 끝나면 라이브러리의 페어링 기록을 기존 기록과 겹치지 않게 저장합니다. 사용자가 직접 Wi-Fi 연결을 시작할 때만 필요한 개발자 이미지 준비를 한 번 시도하고 같은 기기를 다시 확인합니다. 검색, 상태 확인, 자동 재연결에서는 설치하지 않습니다.
- [wifi_address.py](../app/iphonedesk/device/wifi_address.py)는 사용자가 지정한 사설 IPv4 주소를 기기별로 저장합니다. 멀티캐스트 자동 검색과 함께 저장한 주소에 DNS-SD 질의를 보내고, 응답을 페어링 기록과 대조합니다. 응답 누락, 주소 변경, 다른 기기의 응답, 검색 취소, 설정 분리를 검사합니다.
- [wireless.py](../app/iphonedesk/device/wireless.py)는 USB로 신뢰한 iPhone과 무선으로 등록한 기기를 찾습니다. 목록을 조회할 때는 저장한 주소를 바꾸거나 터널을 열지 않습니다. 여러 대를 등록한 경우 검색 제한 시간 안에서 응답하지 않은 기기를 다시 찾습니다. Wi-Fi로 연결할 때는 Bonjour 응답과 네트워크 경로, 기기 식별자를 확인합니다. USB 테더링을 제외하며 USB로 자동 전환하지 않습니다.

[pymobiledevice3](https://github.com/doronz88/pymobiledevice3/tree/v11.78.1)의 내부 API를 사용하므로 버전을 바꿀 때는 실제 기기에서 확인하세요. 주요 의존성은 [Qt for Python](https://doc.qt.io/qtforpython-6/), [PyAV](https://pyav.org/), [Pillow](https://python-pillow.org/)입니다.

초기 실험에서 [agent-iphone](https://github.com/minpeter/agent-iphone)을 참고했습니다. 앱 실행에 해당 실행 파일은 필요하지 않습니다. iPhoneDesk에는 [GPL-3.0-or-later](../LICENSE)가 적용됩니다.
