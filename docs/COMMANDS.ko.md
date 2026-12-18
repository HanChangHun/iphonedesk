# PC로 다른 일을 하면서 iPhone 조작하기

[English](COMMANDS.md) · [검수 안내](REVIEW.ko.md)

iPhone Desk 창을 최소화하고 다른 Windows 앱에서 계속 작업할 수 있습니다. 로컬 명령은 공유 중인 iPhone에서 화면을 받아 그 기기로 입력을 보냅니다. Windows의 활성 창을 바꾸거나 마우스, 키보드, 클립보드를 사용하지 않습니다.

## 이번 공유에서 허용하기

1. `iPhone Desk.exe`에서 기기를 고르고 **보기 전용**을 끈 상태로 USB 또는 Wi-Fi로 연결하세요. iPhone의 잠금을 직접 풀고 계산기를 열어 두세요.
2. **⋯ → 입력 설정 → 로컬 명령 허용 · MCP → 이번 공유만 허용**을 누르세요. 제목에 **MCP**가 뜨면 iPhone Desk를 최소화해도 됩니다.
3. 작업을 마치면 같은 메뉴에서 끄세요. 공유를 종료하거나 창을 닫아도 권한이 사라집니다. 다음에 연결하면 다시 직접 켜야 합니다.

**누가 조작할 수 있나요?** 허용한 동안에는 같은 Windows 로그인 세션에서 실행한 프로그램과 다른 로컬 에이전트도 iPhone 화면을 읽고 조작할 수 있습니다. 앱은 Windows 로컬 명명된 파이프를 사용하며 네트워크에 명령용 포트를 열지 않습니다. 보기 전용, 잠금 화면, 알림 센터, 영상 연결이 끊긴 상태에서는 화면을 가져오거나 조작할 수 없습니다. 이미 보낸 화면은 권한을 꺼도 회수할 수 없습니다.

## 로컬 Codex에서 사용하기

설치판은 PowerShell에서 [로컬 Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=app)에 한 번 등록합니다. 자동 업데이트 후에도 같은 실행 경로를 씁니다. `codex mcp get iphonedesk`에 이 경로가 보이면 등록을 건너뛰세요.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
codex mcp add iphonedesk -- $ctl mcp
codex mcp get iphonedesk
```

등록하면 로컬 MCP 클라이언트에서 도구 여섯 개를 찾을 수 있습니다. 기기 연결과 명령 허용은 앱에서 직접 해야 합니다. 도구가 보이지 않으면 로컬 Codex에서 새 대화를 여세요. 계산기가 열린 상태에서 이렇게 요청해 보세요.

> Computer Use 없이 iPhone Desk MCP만 써서 아이폰 계산기로 2 + 3을 계산하고 결과를 알려 주세요. PC의 마우스와 키보드는 그대로 두세요.

`iphone_screen`을 호출하면 해당 대화에 iPhone 화면이 전달됩니다. 사적인 내용이 보이지 않는 화면에서 시작하세요. 로그인, 결제, 인증번호 입력과 승인은 공유를 끄고 iPhone에서 직접 하세요. 양식이나 메시지를 보내기 전에도 내용을 직접 확인하세요.

## PowerShell에서 사용하기

개인 작업 폴더에서 PowerShell을 여세요. 포터블판을 쓰면 `$ctl`을 압축을 푼 폴더의 `deskctl.exe` 경로로 지정하세요. 화면 파일은 다른 사람이 볼 수 없는 로컬 경로에 새 이름으로 저장하세요. 기존 파일은 덮어쓰지 않습니다.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
& $ctl status
$preview = & $ctl screen --out .\preview.png | ConvertFrom-Json
$preview
```

이미지를 열어 화면을 확인하세요. 홈 화면으로 가려면 방금 받은 화면의 `view` 값을 한 번 사용합니다.

```powershell
if ($preview.ok) { & $ctl button home --view $preview.view }
```

| MCP 도구 | `deskctl.exe` 뒤에 넣는 인수 | 동작 |
| --- | --- | --- |
| `iphone_status` | `status` | 화면을 읽지 않고 권한과 조작 가능 여부를 확인합니다. |
| `iphone_screen` | `screen --out FILE.png` | 화면 한 장과 이미지 크기, 일회용 `view`를 받습니다. MCP는 이미지를 메모리로 전달합니다. |
| `iphone_tap` | `tap X Y --view ID` | 이미지에서 지정한 위치를 누릅니다. |
| `iphone_swipe` | `swipe X Y TO_X TO_Y --ms 300 --view ID` | 시작점에서 끝점까지 100~1200밀리초 동안 쓸어 넘깁니다. |
| `iphone_type` | `type "서울" --view ID` | iPhone에서 선택한 입력란에 최대 2048자를 입력합니다. 문구를 생략하면 표준 입력에서 UTF-8로 읽습니다. |
| `iphone_button` | `button home --view ID` | `home`, `switcher`, `back`, `backspace`, `return`, `space`, `tab`을 지원합니다. `return`은 메시지를 전송할 수 있습니다. |

받은 이미지의 왼쪽 위 픽셀이 (0, 0)입니다. 뷰어에서 확대하거나 축소해도 좌표는 받은 이미지의 원래 크기를 기준으로 정하세요. 입력을 한 번 보낼 때마다 화면을 새로 읽어야 합니다. `view`는 45초 뒤 만료됩니다. 화면이 움직이거나 다른 요청이 화면을 읽거나 직접 조작하면 더 일찍 만료될 수 있습니다. 한 번에 한 곳에서만 조작하세요.

- `access`가 꺼져 있으면 공유 상태와 명령 허용 여부, 등록한 폴더를 확인하세요. `ready`가 꺼져 있으면 잠금이 풀려 있고 영상이 들어오는지 확인하세요.
- 화면이 바뀌었다면 움직임이 멈춘 뒤 다시 읽으세요. 응답이 늦어도 같은 동작을 반복하기 전에 화면을 확인하세요. 전송에 성공해도 앱에서 입력을 무시할 수 있습니다.
- 글을 입력할 때는 iPhone 클립보드를 잠깐 쓰고 복원을 시도합니다. **iPhone → PC 자동 복사**를 별도로 켜 두면 iPhone에서 새로 복사한 내용은 계속 Windows에 전달됩니다. 명령줄에 적은 글은 셸 기록에 남을 수 있습니다.
- 소스판은 설치 후 같은 저장소에서 앱을 실행하고 `.\.venv\Scripts\python.exe -B -X utf8 .\deskctl.py status`로 확인하세요. 표준 입출력 방식의 MCP 클라이언트에서는 `status` 자리에 `mcp`를 씁니다.
