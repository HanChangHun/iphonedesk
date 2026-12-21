# PC로 다른 일을 하면서 iPhone 조작하기

[English](COMMANDS.md) · [검수 안내](REVIEW.ko.md)

iPhoneDesk 창을 열어 둔 채 다른 Windows 앱에서 계속 작업할 수 있습니다. 로컬 명령은 공유 중인 iPhone에서 화면을 받아 그 기기로 입력을 보냅니다. Windows의 활성 창을 바꾸거나 마우스, 키보드, 클립보드를 사용하지 않습니다.

[v1.0.0](https://github.com/HanChangHun/iphonedesk/blob/v1.0.0/docs/COMMANDS.ko.md)에서 로컬 명령을 켜면 같은 Windows 세션의 다른 프로그램에도 접근을 허용합니다. 먼저 최신 버전으로 업데이트하세요.

## 앱 안에서 AI와 대화하기

2.0.0에서는 사이드바의 반짝이 버튼을 누르고 [Codex 또는 Claude Code](USAGE.ko.md#ai와-대화하기)를 선택할 수 있습니다. 이 PC에서 해당 CLI에 로그인한 뒤 대화창 아래에서 iPhone 접근 범위를 고르세요. Codex는 격리된 동적 도구를, Claude Code는 표준 입출력을 통한 전용 MCP 연결을 사용합니다. 두 제공자 모두 아래의 iPhone 도구 여섯 가지를 사용합니다. 외부 MCP 등록이나 확인 번호 입력은 필요 없습니다. 다른 도구가 이미 연결되어 있다면 먼저 그 도구의 권한을 끄세요.

## 공유할 때 외부 도구 한 개만 허용하기

1. `iPhoneDesk.exe`에서 기기를 고르고 **보기 전용**을 끈 상태로 USB 또는 Wi-Fi로 연결하세요. iPhone의 잠금을 직접 풀고 계산기를 열어 두세요.
2. **⋯ → 입력 설정 → 로컬 명령 허용 · MCP → 요청 받기**를 누르세요. 1분 안에 사용할 도구에서 `iphone_status` 또는 아래의 PowerShell 명령으로 `status`를 실행하세요.
3. 도구에 표시된 여섯 자리 번호와 iPhoneDesk 상단의 번호를 직접 대조하세요. 1분 안에 **입력 설정 → 화면만 허용** 또는 **화면과 조작 허용**을 누르고 확인하세요. 번호가 다르거나 직접 요청하지 않았다면 스위치를 끄세요. 에이전트에게 승인 작업을 맡기지 마세요.
4. 다시 상태를 확인하세요. `access`가 참이면 화면을 볼 수 있고, `control`도 참이면 조작할 수 있습니다. 상단에는 대기 상태, 허용한 권한 또는 방금 실행한 동작이 표시됩니다.
5. 끝나면 같은 스위치를 끄세요. 다른 도구로 바꾸거나 권한을 늘리려면 처음부터 다시 승인하세요. 공유 종료, Windows 잠금이나 절전, 세션 연결 해제 시 권한이 사라집니다. **승인 후 5분 동안 도구로 입력을 보내지 않아도 꺼집니다.** 성공한 입력만 시간을 연장하므로 화면만 허용하면 5분 후에 다시 승인해야 합니다.

v1.2.0부터 승인 창에는 Windows에서 확인한 요청 프로세스 ID와 실행 파일 경로가 표시됩니다. 설치판과 포터블판에서는 보통 앱에 포함된 `runtime\python.exe`가 보입니다. 여러 도구가 같은 Python을 사용할 수 있으므로 여섯 자리 번호도 반드시 대조하세요. 경로를 안전하게 표시할 수 없으면 요청을 거부합니다. 앱은 이 정보를 도구로 보내지 않습니다.

창을 최소화하거나 닫으면 공유가 끝나고 도구 권한이 해제됩니다. 앱이 시스템 트레이에 남아 있어도 마찬가지입니다. 로컬 명령을 다시 쓰려면 창을 열고 iPhone을 연결한 뒤 도구를 다시 승인하세요.

앱은 Windows 로그인 세션 안에서만 열리는 로컬 명명된 파이프를 사용합니다. 승인한 MCP 프로세스 하나 또는 CLI 키 하나가 각 요청에 서명합니다. 도구를 재시작하면 MCP 승인을 다시 받아야 합니다. 같은 MCP 프로세스를 여러 대화가 공유하면 권한도 공유됩니다. 이 기능은 PC의 악성 프로그램이나 승인한 도구 자체의 오용을 막아 주지 않습니다.

연결 전 선택하는 **보기 전용**은 모든 로컬 명령을 차단합니다. 공유 중 도구 하나에 **화면만 허용**하는 설정과 구분하세요. iPhone 잠금 화면, 알림 센터, 영상 연결이 끊긴 상태에서는 화면과 조작이 모두 차단됩니다. 이미 전달된 화면은 회수할 수 없습니다.

앱 폴더에서 `.\deskctl.exe --version`을 실행하면 기기 연결 없이 버전을 확인할 수 있습니다. 포터블판을 쓸 때는 아래 예시의 설치 경로를 압축을 푼 폴더의 `deskctl.exe` 경로로 바꾸세요.

## 로컬 Codex에서 사용하기

설치판은 PowerShell에서 [로컬 Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=app)에 한 번 등록합니다. 업데이트 후에도 같은 실행 경로를 씁니다. `codex mcp get iphonedesk`에 이 경로가 보이면 등록을 건너뛰세요.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk\deskctl.exe'
if (-not (Test-Path -LiteralPath $ctl -PathType Leaf)) {
    $ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
}
codex mcp add iphonedesk -- $ctl mcp
codex mcp get iphonedesk
```

등록하면 로컬 MCP 클라이언트에서 도구 여섯 개를 찾을 수 있습니다. 기기 연결과 명령 허용은 앱에서 직접 해야 합니다. 도구가 보이지 않으면 로컬 Codex에서 새 대화를 여세요. 계산기가 열린 상태에서 이렇게 요청해 보세요.

> iPhoneDesk MCP에서 iphone_status를 호출하고 확인 번호를 알려 주세요. 제가 앱에서 조작을 승인할 때까지 기다린 뒤 iPhone 계산기로 2 + 3을 계산해 주세요. PC의 마우스와 키보드는 그대로 두세요.

`iphone_screen`을 호출하면 해당 대화에 iPhone 화면이 전달됩니다. 사적인 내용이 보이지 않는 화면에서 시작하세요. 로그인, 결제, 인증번호 입력과 승인은 공유를 끄고 iPhone에서 직접 하세요. 양식이나 메시지를 보내기 전에도 내용을 직접 확인하세요.

화면 속 문구가 AI 도구에 다른 작업을 지시할 수 있습니다. MCP와 CLI가 화면을 받을 때마다 사용자가 직접 요청한 작업만 수행하라는 경고를 `warning`에 담아 보냅니다. 경고만으로 도구의 행동을 강제할 수는 없습니다. 화면을 보기만 할 때는 **화면만 허용**을 선택하세요.

## PowerShell에서 사용하기

개인 작업 폴더에서 PowerShell을 여세요. 포터블판을 쓰면 `$ctl`을 압축을 푼 폴더의 `deskctl.exe` 경로로 지정하세요. 화면 파일은 다른 사람이 볼 수 없는 로컬 경로에 새 이름으로 저장하세요. 기존 파일은 덮어쓰지 않습니다.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk\deskctl.exe'
if (-not (Test-Path -LiteralPath $ctl -PathType Leaf)) {
    $ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
}
$env:IPHONE_DESK_CLI_KEY = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
& $ctl status
```

이 값은 이번 터미널에서만 쓸 임시 키입니다. 값 자체를 출력하거나 공유하거나 영구 저장하지 마세요. 자식 프로세스도 키를 물려받으므로 전용 터미널을 쓰고 다른 프로그램을 실행하지 마세요. 앱에서 확인 번호를 대조하고 승인한 뒤 같은 창에서 계속하세요. MCP는 이 환경 변수를 사용하지 않습니다.

```powershell
& $ctl status
$preview = & $ctl screen --out .\preview.png | ConvertFrom-Json
$preview
```

이미지를 열어 화면을 확인하세요. 홈 화면으로 가려면 방금 받은 화면의 `view` 값을 한 번 사용합니다.

```powershell
if ($preview.ok -and $preview.control) { & $ctl button home --view $preview.view }
Remove-Item Env:IPHONE_DESK_CLI_KEY
```

앱에서도 로컬 명령을 끄세요. 저장한 PNG는 필요가 없어지면 직접 삭제하세요.

| MCP 도구 | `deskctl.exe` 뒤에 넣는 인수 | 동작 |
| --- | --- | --- |
| `iphone_status` | `status` | 화면을 읽지 않고 권한과 조작 가능 여부를 확인합니다. |
| `iphone_screen` | `screen --out FILE.png` | 화면과 크기를 받습니다. 조작을 허용한 경우에만 일회용 `view`를 받습니다. MCP는 이미지를 메모리로 전달합니다. |
| `iphone_tap` | `tap X Y --view ID` | 이미지에서 지정한 위치를 누릅니다. |
| `iphone_swipe` | `swipe X Y TO_X TO_Y --ms 300 --view ID` | 시작점에서 끝점까지 100~1200밀리초 동안 쓸어 넘깁니다. |
| `iphone_type` | `type "서울" --view ID` | iPhone에서 선택한 입력란에 최대 2048자를 입력합니다. 문구를 생략하면 표준 입력에서 UTF-8로 읽습니다. 파일 앞의 BOM과 맨 끝의 줄바꿈 한 번은 제외합니다. 2048자를 초과하면 한 글자도 전송하지 않습니다. |
| `iphone_button` | `button home --view ID` | `home`, `switcher`, `back`, `backspace`, `return`, `space`, `tab`을 지원합니다. `return`은 메시지를 전송할 수 있습니다. |

받은 이미지의 왼쪽 위 픽셀이 (0, 0)입니다. 뷰어에서 확대하거나 축소해도 좌표는 받은 이미지의 원래 크기를 기준으로 정하세요. 입력을 한 번 보낼 때마다 화면을 새로 읽어야 합니다. `view`는 45초 뒤 만료됩니다. 화면이 움직이거나 다른 요청이 화면을 읽거나 직접 조작하면 더 일찍 만료될 수 있습니다. 한 번에 한 곳에서만 조작하세요.

- `access`가 꺼져 있으면 공유 상태와 명령 허용 여부, 등록한 폴더를 확인하세요. `ready`가 꺼져 있으면 잠금이 풀려 있고 영상이 들어오는지 확인하세요.
- 화면이 바뀌었다면 움직임이 멈춘 뒤 다시 읽으세요. 응답이 늦어도 같은 동작을 반복하기 전에 화면을 확인하세요. 전송에 성공해도 앱에서 입력을 무시할 수 있습니다.
- 글을 입력할 때는 iPhone 클립보드를 잠깐 쓰고 복원을 시도합니다. **iPhone → PC 자동 복사**를 별도로 켜 두면 iPhone에서 새로 복사한 내용은 계속 Windows에 전달됩니다. 명령줄에 적은 글은 셸 기록에 남을 수 있습니다.
- 소스판은 설치 후 같은 저장소에서 앱을 실행하고 `.\.venv\Scripts\python.exe -B -X utf8 .\app\deskctl.py status`로 확인하세요. 표준 입출력 방식의 MCP 클라이언트에서는 `status` 자리에 `mcp`를 씁니다.
