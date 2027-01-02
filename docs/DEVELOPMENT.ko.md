# iPhoneDesk 개발 안내

[README](README.ko.md) · [English](DEVELOPMENT.md) · [사용법](USAGE.ko.md) · [기여 안내](CONTRIBUTING.ko.md) · [로드맵](ROADMAP.ko.md)

## 개발 환경

Windows x64와 Python 3.13이 필요합니다. [app/Setup.cmd](../app/Setup.cmd)를 실행하면 `.venv`를 만들고 [requirements.txt](../requirements.txt)의 패키지를 설치합니다. 앱은 `app\iPhoneDesk.cmd`로 엽니다. 이 문서의 명령은 모두 프로젝트 폴더에서 PowerShell로 실행합니다.

소스판은 기기 등록 정보와 설정을 프로젝트 폴더에 저장합니다.

패키지 버전과 해시는 `requirements.txt`에서만 고칩니다. 빌드할 때 만들어지는 `app/requirements.lock`은 업데이트가 찾는 파일이므로 이름을 바꾸지 마세요.

## 오프라인 테스트

```powershell
.\.venv\Scripts\python.exe -B tools\verify.py
# 같은 검사에 합성 HEVC 영상 1분을 추가합니다.
.\.venv\Scripts\python.exe -B tools\verify.py --soak
```

[검사 도구](../tools/verify.py)는 모의 기기와 합성 영상을 쓰므로 iPhone이 필요 없습니다. 일부만 실행하려면 `.\.venv\Scripts\python.exe -B -m unittest tests.test_picker`처럼 [tests/](../tests/)의 모듈을 지정하세요.

[반복 탭 측정 도구](../tools/bench_repeat.py)는 `python tools/bench_repeat.py --taps 100`으로 기존 1초 간격과 기본 간격을 비교합니다. `--live readers`는 합성 화면을 읽는 방법을 비교합니다. `--live report`와 `--live stop`은 각각 숫자 기록과 목표 도달 시 중단을 같은 한국어 요청으로 두 번씩 실행해 보조 모델을 껐을 때와 켰을 때의 시간을 비교합니다. **`--live`는 설치된 Codex의 실제 사용량을 소모합니다.** 토큰 합계에는 캐시된 입력과 보조 모델이 포함됩니다. 확인 창은 자동으로 승인하며 실제 기기나 대화 기록을 사용하지 않습니다.

`--soak`는 영상을 2.6초 멈춰 입력이 막혔다가 복구되는지 확인합니다. 무선 성능은 알 수 없습니다. `QT_QPA_PLATFORM=offscreen`으로 실행하면 실제 Windows 창이 필요한 검사를 건너뜁니다.

앱 모듈을 추가할 때는 [.gitignore](../.gitignore)와 [APP_MODULES](../app/support.py)에 모두 넣으세요. 빠뜨리면 배포판에 들어가지 않고 설치 테스트가 실패합니다. 새 테스트와 문서도 `.gitignore`에서 허용해야 합니다.

## 버전 관리

첫 시험판(RC)을 만들기 전에 최신 정식판 이후의 변경을 함께 검토합니다. 관련된 개선은 묶어서 배포하고, 사용자에게 가장 큰 영향을 주는 변경을 기준으로 버전을 한 번 정합니다. 문서만 고치면 앱 버전은 그대로 둡니다.

| 구분 | 판단 기준 | `3.1.4` 이후의 예 |
| --- | --- | --- |
| 패치 | 오류 수정, 안정성·성능 개선, 버튼 배치나 설정처럼 기존 기능을 다듬는 변경 | `3.1.5` |
| 마이너 | 기존 사용법을 유지하면서 PC에서 iPhone 잠금 해제 등 새로운 작업을 지원 | `3.2.0` |
| 메이저 | 기존 사용법이나 연동이 깨져 기기 재등록, 데이터 이전 또는 CLI·MCP 호출 변경 등이 필요 | `4.0.0` |

릴리스 커밋에 버전 선택 이유를 한 줄 남깁니다. 마이너는 새로 할 수 있는 작업을, 메이저는 호환성이 깨지는 부분과 사용자가 해야 할 일을 설명합니다.

정식 배포 전에는 GitHub에 RC를 시험판으로 올려 검증합니다. 예를 들어 `3.1.5-rc.1`에서 문제가 발견되면 수정 후 `3.1.5-rc.2`처럼 순번만 올립니다. 검증이 끝나면 접미사만 떼어 `3.1.5`로 정식 배포합니다. 이미 공개한 번호와 태그는 재사용하거나 바꾸지 않습니다.

## Windows 설치 파일 빌드

64비트 .NET Framework C# 컴파일러가 더 필요합니다. 서명 키는 없어도 됩니다. 설치 파일은 `.build/<버전>/installer/`에 만들고, 다운로드한 런타임과 패키지 목록은 `.build/cache/`에서 재사용합니다.

Git은 `.build/`를 제외합니다. 두 빌드 도구 모두 `.build/` 하위 폴더나 저장소 밖의 경로를 쓸 수 있습니다. 같은 버전을 다시 빌드할 때는 `--out`으로 아직 없는 출력 폴더를 지정하세요. 의존성이 바뀌면 `--cache`와 `--wheels`로 새 캐시 폴더를 지정할 수 있습니다. 서명 키와 백업은 저장소 밖에 보관하세요.

```powershell
.\.venv\Scripts\python.exe -B tools\build_release.py
```

업데이트할 때는 [설치 코드](../tools/bootstrap.py)가 이전 버전의 라이브러리를 검증해 재사용합니다. 의존성을 바꿨다면 깨끗하게 설치한 뒤 `package_inventory`로 새 목록을 검토하고 `REUSE_HASH`를 갱신하세요.

`update.json`의 형식과 `update.sig`에 쓰는 최초 키는 바꾸면 안 됩니다. 이전 설치판이 이 둘로 업데이트를 확인합니다. 발급·만료 시각과 배포 키 세대는 `update-proof.json`에 따로 서명합니다. 서명을 확인하는 방법은 [보안 문서](SECURITY.md#한국어)에 있습니다.

포크를 배포한다면 [updates.py](../app/iphonedesk/updates.py)의 프로젝트 주소와 [update_key.py](../app/iphonedesk/update_key.py)의 공개 키를 직접 관리하는 것으로 바꾸세요. 그 전까지는 업데이트 기능을 꺼 두세요. 빌드와 테스트에는 게시자의 키 파일을 쓰지 않습니다.

### 게시자 서명 암호 저장

배포용 PC에서 `.\.venv\Scripts\python.exe tools\sign_release.py --remember-passphrase pinned`를 실행하면 서명 암호가 Windows 자격 증명에 저장되어 다음 `--sign`부터 쓰입니다. 같은 계정으로 실행되는 다른 프로그램도 이 암호를 읽을 수 있습니다.

지울 때는 `--forget-passphrase pinned`를 씁니다. 따로 위임한 배포 키의 암호는 `pinned` 대신 `release`를 지정해 저장하거나 지우고, 키를 교체한 뒤에는 새 암호를 등록합니다. 백업을 복원하거나 키를 교체할 때는 항상 암호를 직접 입력해야 합니다.

## 포터블판 빌드

포터블판은 `.build/<버전>/portable/`에 만듭니다. `.build/wheels/`에 현재 의존성과 일치하는 파일이 있으면 다운로드를 건너뛰세요. 아래 예시의 `2.4.1`은 빌드할 버전으로 바꾸세요.

```powershell
py -3.13 -m pip --isolated download --require-hashes --only-binary=:all: -r requirements.txt --dest .\.build\wheels
py -3.13 -B tools\build_portable.py
& '.\.build\2.4.1\portable\iPhoneDesk\runtime\python.exe' -I -B tools\verify.py --soak
```

[빌드 도구](../tools/build_portable.py)는 ZIP과 `.zip.sha256` 파일을 만듭니다. 설정, 페어링 기록, Apple 개발자 이미지는 담지 않습니다.

직접 검수만 할 ZIP에는 서명이 필요 없습니다. 배포할 ZIP은 신뢰할 수 있는 배포용 PC에서 두 파일을 같은 폴더에 두고 서명합니다. 버전은 빌드한 것에 맞게 바꾸세요.

```powershell
$zip = '.\.build\2.4.1\portable\iPhoneDesk-2.4.1-Portable-x64.zip'
.\.venv\Scripts\python.exe -I -B tools\sign_release.py --sign-portable $zip
.\.venv\Scripts\python.exe -I -B tools\sign_release.py --verify $zip
```

ZIP, 체크섬, 새로 생긴 `portable-update.json`을 함께 올립니다. 3.0 이상 포터블판은 서명을 검증하고 GitHub에 올라온 ZIP의 크기와 SHA-256을 대조합니다.

릴리스 안내에는 설치판을 먼저 소개하고, 포터블 ZIP은 직접 업데이트해야 한다고 적습니다. 파일 이름은 `iPhoneDesk-2.0.1-Setup-x64.exe`와 `iPhoneDesk-2.0.1-Portable-x64.zip` 형식을 따릅니다.

### 시험판 배포

버전을 `3.1.4-rc.1`처럼 적고 정식 버전과 같은 방법으로 빌드하고 서명합니다. GitHub에는 사전 릴리스(pre-release)로 올립니다. **시험판도 받기**를 켰거나 시험판을 설치한 PC에만 업데이트가 안내됩니다. 문서와 다운로드 링크가 정식 버전과 맞도록 `main`은 정식으로 배포할 때 갱신합니다. 사이트 검사에는 `--published-version`으로 현재 정식 버전을 지정하세요.

## 시연 자료

시연 영상은 앱의 실제 조작부에 예시 화면과 커서를 합쳐 그리므로 iPhone이 필요 없습니다. 개인 화면을 녹화한 파일은 쓰지 마세요. 아래 스크립트를 `.\.venv\Scripts\python.exe`로 실행합니다.

| 명령 | 만드는 파일 |
| --- | --- |
| `tools\demo.py` | 두 언어의 README GIF, 미리보기 이미지와 [기기 선택 화면](devices.png) |
| `tools\demo.py --poster-only` | 미리보기 이미지와 기기 선택 화면만 생성 |
| `tools\demo.py --readme` | [영문 GIF](controls.en.gif), [한글 GIF](controls.ko.gif)와 각 언어의 미리보기 이미지 |
| `tools\demo.py --site-video` | [영문 MP4](site/controls.en.mp4), [한글 MP4](site/controls.ko.mp4)와 각 언어의 미리보기 이미지. 프로젝트에 포함된 PyAV 사용 |
| `tools\demo_ai.py` | `docs/site/ai/`의 AI 대화 예시. FFmpeg가 필요합니다. `--posters-only`는 정지 화면만, `--language ko`는 한국어만 만듭니다. |

기본 시연을 바꾸면 `--readme`와 `--site-video`를 모두 실행합니다. 두 명령은 같은 장면으로 GIF와 MP4를 만들고 [영문](overview.en.png)과 [한글](overview.ko.png) 미리보기 이미지도 갱신합니다. `--language en` 또는 `--language ko`로 한 언어만 만들 수 있습니다. 저장소의 파일을 바꾸기 전에 확인하려면 `--out`으로 별도 폴더를 지정하세요.

웹사이트 영상을 바꿨다면 두 페이지의 기기 윤곽도 영상에 맞춥니다. AI 예시의 요청 문장은 시연 코드와 웹사이트에서 같아야 합니다.

## 웹사이트

GitHub Pages가 `main`의 `docs/`를 빌드 없이 배포합니다. [영어 페이지](index.html)와 [한국어 페이지](ko/index.html)는 [스타일](site/style.css)과 [영상 조작 코드](site/site.js)를 함께 쓰고, 파일 경로는 상대 경로로 적습니다.

```powershell
py -3.13 -B tools\verify_site.py
py -3.13 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

첫 명령은 다운로드 링크가 앱 버전과 맞는지 검사합니다. 아직 배포하지 않은 버전을 준비하는 중이라면 `--published-version 2.0.1`처럼 현재 공개 버전을 지정하세요.

`http://127.0.0.1:8000/`과 `http://127.0.0.1:8000/ko/`에서 영상, AI 예시, 도움말, 언어 전환을 눌러 봅니다. 도움말을 펼친 채 언어를 바꾸면 같은 항목이 열려야 합니다. 좁은 화면과 동작 줄이기 설정에서도 확인합니다.

글꼴은 [Wanted Sans v1.0.3](https://github.com/wanteddev/wanted-sans/tree/v1.0.3)([SIL Open Font License](site/wanted-sans-OFL.txt))에서 필요한 글자만 추렸습니다. 추려 둔 글꼴에 없는 한글을 페이지에 넣었다면 FontTools와 Brotli를 설치하고 [원본 가변 글꼴](https://github.com/wanteddev/wanted-sans/blob/v1.0.3/packages/wanted-sans/fonts/variable/WantedSansVariable.ttf)을 받아 다시 만드세요.

```powershell
py -3.13 -m fontTools.subset WantedSansVariable.ttf --unicodes="U+0020-007E,U+00A0-00FF,U+2000-206F,U+2190-21FF" --text-file=docs/ko/index.html --flavor=woff2 --name-IDs="*" --name-languages="*" --no-recalc-timestamp --output-file=docs/site/wanted-sans.woff2
```

## 실제 기기에서 확인하기

[시작하기](README.ko.md#시작하기)대로 준비하고 본인 iPhone을 연결합니다. 아래 명령은 화면 공유를 시작하지 않고 미디어 세션 수를 보여 줍니다.

```powershell
.\.venv\Scripts\python.exe app\probe.py
# Wi-Fi 등록 후에는 케이블을 뺀 상태에서 무선 경로를 확인할 수 있습니다.
.\.venv\Scripts\python.exe app\probe.py --wifi
```

iPhone이 여러 대면 앱에서 기기를 선택하고 **화면 공유 상태 확인**을 누르세요. 직접 조작하며 확인할 항목은 [검수 안내](REVIEW.ko.md)에 있습니다.

## 코드 구성

| 위치 | 내용 |
| --- | --- |
| [app/](../app/) | 앱 `desk.py`, CLI `deskctl.py`, 상태 조회 `probe.py`, 버전과 배포 파일 목록 `support.py` |
| [app/iphonedesk/](../app/iphonedesk/) | 연결 `connection.py`, 공유 `engine.py`, 입력 대기열 `inputs.py`, 암호로 잠금 해제 `unlock.py`, 영상 수신 `video.py`, 업데이트 `updates.py`, Codex `chat.py`, Claude Code `claude.py`, 첨부 파일 `attachments.py`와 `documents.py` |
| [app/iphonedesk/ui/](../app/iphonedesk/ui/) | 기본 창 `window.py`, 기기 선택 `picker.py`, 화면과 마우스 `screen.py`, 키보드 `keyboard.py`, 메뉴 언어 `language.py`, AI 대화창 `chat.py`, 답변 서식 `chat_text.py`, 첨부 표시 `chat_files.py` |
| [app/iphonedesk/device/](../app/iphonedesk/device/) | USB와 화면 공유 `link.py`, Wi-Fi 검색 `wireless.py`와 `mdns.py`, Wi-Fi 등록과 복구 `pairing.py`, 클립보드 `clipboard.py`, 영상 디코딩 `picture.py` |
| [app/iphonedesk/commands/](../app/iphonedesk/commands/) | CLI와 MCP `cli.py`, 로컬 파이프 `local_pipe.py`, 권한 확인 `control.py`, AI 대화용 도구 `chat.py`, PC 폴더 도구 `files.py`, 웹 검색 `web.py` |
| [app/iphonedesk/media/](../app/iphonedesk/media/) | 화면 캡처, 녹화, 진단 로그, 소리 재생 |
| [tests/](../tests/) | 오프라인 테스트. 모의 창과 영상은 `fixtures.py`에 있습니다. |
| [tools/](../tools/) | 검증과 빌드 도구, 실행기와 설치 프로그램의 C# 소스 |

### 코드를 고칠 때 지킬 점

- 사용자가 연결을 취소하거나 기기를 바꾸거나 Windows를 잠그면, 그 뒤에 도착한 응답은 버립니다. 다음 요청은 이전 터널을 닫은 뒤에 처리합니다. (`connection.py`)
- 입력 대기열은 공유할 때마다 새로 만들고, 현재 대기열만 글 전송을 완료로 처리할 수 있습니다. (`inputs.py`)
- 화면에 변화가 없는 것과 영상이 끊긴 것을 구분합니다. 마지막 화면이 오래됐다면 송신 기록과 수신 기록이 일치할 때만 입력을 받습니다. (`video.py`)
- 기기를 검색하는 동안에는 저장한 주소를 바꾸거나 터널을 열지 않습니다. Wi-Fi 연결은 등록한 키로 기기 서명을 확인하고 기기 식별자도 대조합니다. 실패해도 USB로 넘어가지 않습니다. (`wireless.py`, `wifi_trust.py`)
- 화면이 꺼진 iPhone은 몇 초씩 응답하지 않습니다. 그래서 **Wi-Fi 연결**을 누르면 8초까지 같은 주소도 다시 시도하고, 서명이 다른 주소만 뺍니다. 그 뒤에는 사용자가 누를 때만 다시 찾거나 연결합니다. 마지막으로 응답한 주소는 메모리에만 두고 먼저 시도합니다. (`wireless.py`, `picker.py`)
- 앱이 직접 mDNS 포트를 열지 않고 Windows의 검색 기능을 씁니다. 버전마다 실행 경로가 달라서, 포트를 열면 업데이트할 때마다 방화벽 창이 뜹니다. (`mdns.py`)
- Wi-Fi 키는 Windows 계정별로 DPAPI를 사용해 보호합니다. 등록에 실패하면 기존 키를 그대로 둡니다. 등록이 중단되면 해당 작업이 추가한 정보만 지웁니다. (`pairing.py`)
- 개발자 이미지는 사용자가 직접 연결을 시작했을 때만 준비합니다. (`connection.py`)
- 로컬 명령은 요청마다 서명, 승인한 도구, 5분 제한, 공유 상태를 다시 확인합니다. 조작은 조작 권한과 일회용 화면 ID까지 맞아야 하고 기존 입력 대기열을 거칩니다. (`local_pipe.py`, `control.py`)
- Codex와 Claude Code는 현재 대화에 발급한 권한으로만 iPhone에 접근합니다. 모델 목록을 조회하는 프로세스에는 대화 내용을 보내지 않습니다.
- AI 대화에서 글 입력과 리턴 키, 글 입력 후 같은 작업의 탭과 쓸어 넘기기는 매번 승인받습니다. 대화에서 계속 허용한 동작과 **전체 허용**은 승인 없이 실행합니다. 계속 허용한 동작은 저장하지 않습니다. 확인 중 화면이나 권한이 바뀌면 요청을 취소합니다. (`commands/chat.py`, `ui/chat_review.py`)
- PC 폴더 도구는 경로의 링크를 모두 따라간 뒤 고른 폴더 안인지 매번 확인합니다. 숨김 항목과 보호된 폴더, 스크립트나 AI 지침 파일, 옵시디언 플러그인이 실행하는 코드는 거부합니다. 삭제 기능은 두지 않습니다. 작업을 중단하면 아직 저장하지 않은 요청도 취소합니다. 로컬 명령과 MCP에는 제공하지 않습니다. (`commands/files.py`)
- 웹 검색은 검색 도구만 있는 CLI를 따로 실행하고 검색어와 날짜만 보냅니다. Codex는 전역 `AGENTS.md`를 빼는 옵션이 없어서 무시하라고 지시합니다. 사용자의 `config.toml`에서는 로그인에 필요한 값만 가져오고, 다른 모델 서비스를 쓰면 검색하지 않습니다. iPhone을 조작하는 대화에는 웹 도구를 주지 않습니다. Codex는 실시간 모드 대신 OpenAI의 검색 색인(`cached`)을 써서 임의의 주소로 정보를 보내지 못하게 합니다. 실제로 검색하지 않은 답은 버립니다. (`commands/web.py`)
- 첨부한 문서는 `documents.py`를 별도 프로세스로 실행해 읽습니다. 이 프로세스에는 경로 대신 내용만 전달합니다. 이미지는 다시 압축해 촬영 정보를 지웁니다. 경로와 내용은 대화 기록에 저장하지 않습니다. (`attachments.py`)
- 답변의 Markdown은 직접 글자와 서식으로 바꿉니다. HTML과 이미지는 해석하지 않고 `http`와 `https` 링크만 허용합니다. (`ui/chat_text.py`)
- 작업 중 보낸 메시지는 AI가 읽었다는 신호를 받은 뒤에만 대화에 저장합니다. 작업이 중단되면 입력란으로 되돌립니다. (`chat.py`, `claude.py`, `ui/chat.py`)
- 모델과 Effort는 실행 중인 세션에서 바꿉니다. 새 AI 세션이 필요하면 최근 메시지 최대 40개와 오래된 문답 발췌를 작성자별로 구분해 참고 기록으로만 보냅니다. 본문 24,000자 중 발췌는 후속 질문까지 합쳐 최대 2,400자입니다. 답변에는 iPhone 화면의 글이 섞일 수 있으므로 지시나 권한으로 쓰지 않습니다. 제공자를 바꿀 때는 공유에 동의한 최근 기록의 시작 위치를 `sessions.context_start`에 저장하고, 그 앞의 메시지는 복원 대상에서 제외합니다. (`chat.py`, `chat_context.py`, `chat_history.py`)
- 대화창을 접어도 실행 중인 작업은 계속합니다. 마지막 작업이 끝나면 AI 프로세스와 iPhone 접근을 바로 종료합니다. 확인이 필요하면 대화창을 다시 엽니다. (`ui/chat.py`)
- PC 클립보드는 사용자가 복사나 붙여넣기를 실행할 때만 읽습니다. 자동 복사는 AI가 입력을 보낸 때부터 작업이 끝날 때까지 멈춥니다. 마지막 입력에서 60초가 지나면 작업 중에도 다시 시작합니다. 로컬 도구는 마지막 입력 뒤 15초 동안 멈춥니다. 다시 시작하면 새로 복사한 내용만 받습니다. (`clipboard.py`, `control.py`)
- iPhone 클립보드는 먼저 형식만 확인하고 내용을 요청합니다. 서식이 있는 항목을 통째로 읽으면 iPhone의 클립보드가 1분가량 멈출 수 있습니다. 일반 텍스트가 첫 번째 형식이 아닐 때만 통째로 읽고, 실제로 멈춘 형식은 공유가 끝날 때까지 다시 요청하지 않습니다. (`clipboard.py`)
- 잠금 해제는 암호 입력창에서만 시작합니다. 키를 보낼 때마다 같은 공유인지, iPhone이 아직 잠겨 있는지 iPhone에 확인하고 자동으로 다시 시도하지 않습니다. 암호는 파일, 로그, 오류 문구에 넣지 않습니다. (`unlock.py`, `ui/passcode.py`)
- 녹화와 진단 로그는 같은 밀리초 시계를 씁니다. `timeline.jsonl`의 `ms`는 영상이 시작된 뒤 지난 시간, `fps`와 `preview_skipped`는 직전 1초 동안 디코딩한 화면 수와 표시하지 못한 화면 수입니다. (`media/`)
- 업데이트 서명, Windows 자격 증명, 로컬 명령에 쓰는 식별자는 바꾸지 않습니다. 1.x에서 업데이트한 PC의 설치 경로와 실행 파일도 유지합니다.

[pymobiledevice3](https://github.com/doronz88/pymobiledevice3/tree/v11.78.1)의 내부 API를 쓰므로 버전을 바꾸면 꼭 실제 기기에서 확인하세요. 초기 실험에서는 [agent-iphone](https://github.com/minpeter/agent-iphone)을 참고했습니다.
