# PC로 다른 일을 하면서 iPhone 조작하기

[English](COMMANDS.md) · [검수 안내](REVIEW.ko.md)

Codex나 PowerShell에서 명령을 보내 공유 중인 iPhone의 화면을 읽고 조작할 수 있습니다. PC의 마우스와 키보드는 쓰지 않습니다. iPhoneDesk 창은 최소화하지 말고 열어 두세요.

[앱 안의 AI 대화](USAGE.ko.md#ai와-대화하기)만 쓴다면 이 설정은 필요 없습니다. 두 가지를 동시에 허용할 수는 없습니다. v1.0.0은 다른 프로그램의 접근을 막지 못하니 먼저 업데이트하세요.

## 도구 승인하기

공유할 때마다 도구 하나를 직접 승인합니다. Codex를 쓴다면 먼저 [등록](#로컬-codex에서-사용하기)하세요. 승인을 AI에 맡기면 안 됩니다.

1. **보기 전용**을 끄고 iPhone에 연결합니다.
2. **⋯ → 설정 → 입력**에서 **로컬 명령 허용 · MCP**를 선택하고 **요청 받기**를 누릅니다.
3. 사용할 도구에서 1분 안에 `iphone_status`를 호출합니다. PowerShell이라면 [아래 첫 명령](#powershell에서-사용하기)을 실행합니다.
4. iPhoneDesk의 **⋯** 메뉴를 열고 확인 번호가 도구에 나온 여섯 자리 번호와 같은지 봅니다. 다르면 로컬 명령을 끄세요.
5. 1분 안에 같은 메뉴에서 **화면만 허용**이나 **화면과 조작 허용**을 누릅니다.

다 쓴 뒤에는 **⋯ → 로컬 명령 끄기 · MCP**를 누르세요. 도구나 권한을 바꿀 때도 껐다가 처음부터 다시 승인합니다.

## 권한과 한계

**승인한 뒤 5분 동안 입력이 없으면 권한이 해제됩니다.** 화면을 읽어도 시간은 늘어나지 않습니다. 공유가 끝나거나, 창을 최소화하거나, Windows가 잠겨도 해제됩니다. 권한은 승인한 MCP 프로세스나 CLI 키 하나에만 적용되고, 같은 MCP 프로세스를 쓰는 대화끼리는 공유됩니다.

승인한 도구는 동작마다 다시 묻지 않고, iPhone 화면에 적힌 글에 속아 엉뚱한 일을 할 수도 있습니다. 믿는 도구만 승인하고, 조작이 필요 없으면 **화면만 허용**을 고르세요.

도구가 읽은 화면은 그 대화에 전달되며 되돌릴 수 없습니다. 로그인과 결제는 되도록 공유를 끄고 iPhone에서 직접 하세요. 메시지를 보내기 전에도 내용을 직접 확인하세요.

도구에 조작 권한이 있는 동안 **iPhone → PC 자동 복사**가 멈춥니다. 화면만 허용하면 계속 작동하고, 조작 권한을 해제하면 3초 뒤부터 새로 복사한 내용만 가져옵니다.

## 로컬 Codex에서 사용하기

PowerShell에서 [로컬 Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=app)에 한 번만 등록하면 됩니다. 포터블판은 `$ctl`을 압축을 푼 폴더의 `deskctl.exe` 경로로 바꾸세요.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk\deskctl.exe'
if (-not (Test-Path -LiteralPath $ctl -PathType Leaf)) {
    $ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
}
codex mcp add iphonedesk -- $ctl mcp
codex mcp get iphonedesk
```

Codex에서 새 대화를 열고 이렇게 요청해 보세요.

> iPhoneDesk MCP에서 iphone_status를 호출하고 확인 번호를 알려 주세요. 제가 앱에서 조작을 승인할 때까지 기다린 뒤 iPhone 계산기로 2 + 3을 계산해 주세요. PC의 마우스와 키보드는 그대로 두세요.

## PowerShell에서 사용하기

새 터미널에서 임시 키를 만듭니다. 포터블판은 여기서도 `$ctl`을 바꿉니다.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk\deskctl.exe'
if (-not (Test-Path -LiteralPath $ctl -PathType Leaf)) {
    $ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
}
$env:IPHONE_DESK_CLI_KEY = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
& $ctl status
```

이 터미널에서 실행한 프로그램은 모두 키를 물려받으니 다른 용도로 쓰지 마세요. 키를 출력하거나 공유해도 안 됩니다. 앱에서 승인한 뒤 같은 터미널에서 화면을 저장합니다. 이미 있는 파일은 덮어쓰지 않습니다.

```powershell
& $ctl status
$preview = & $ctl screen --out .\preview.png | ConvertFrom-Json
$preview
```

이미지를 확인했으면 홈 화면으로 이동하고 키를 지웁니다.

```powershell
if ($preview.ok -and $preview.control) { & $ctl button home --view $preview.view }
Remove-Item Env:IPHONE_DESK_CLI_KEY
```

끝나면 앱에서 로컬 명령을 끄고 저장한 PNG를 삭제하세요.

## 명령

| MCP 도구 | `deskctl.exe` 뒤에 넣는 인수 | 동작 |
| --- | --- | --- |
| `iphone_status` | `status` | 화면을 읽지 않고 권한과 조작 가능 여부를 확인합니다. |
| `iphone_screen` | `screen --out FILE.png` | 화면과 크기를 받습니다. 조작을 허용했다면 일회용 `view`도 받습니다. |
| `iphone_tap` | `tap X Y --view ID` | 이미지에서 지정한 위치를 누릅니다. |
| `iphone_swipe` | `swipe X Y TO_X TO_Y --ms 300 --view ID` | 100~1200밀리초 동안 쓸어 넘깁니다. |
| `iphone_type` | `type "서울" --view ID` | 선택한 입력란에 최대 2048자를 넣습니다. 문구를 생략하면 표준 입력에서 UTF-8로 읽습니다. |
| `iphone_button` | `button home --view ID` | `home`, `switcher`, `back`, `backspace`, `return`, `space`, `tab`을 누릅니다. `return`은 메시지를 전송할 수 있습니다. |

좌표는 받은 이미지의 원래 크기를 기준으로 하고 왼쪽 위가 (0, 0)입니다.

`view`는 한 번만 쓸 수 있으니 입력할 때마다 화면을 새로 읽으세요. 45초가 지나거나 화면이 움직이거나 다른 입력이 끼어들어도 만료됩니다. 응답이 늦으면 같은 동작을 반복하기 전에 화면부터 확인하세요.

입력한 글은 iPhone 클립보드를 잠깐 거치고, 명령줄에 적은 글은 셸 기록에도 남을 수 있습니다.

`access`가 `false`면 로컬 명령을 켜고 승인했는지, 등록한 `deskctl.exe`가 지금 실행 중인 앱의 것인지 확인하세요. `ready`가 `false`면 iPhone의 잠금을 푸세요. 버전은 앱 폴더에서 `.\deskctl.exe --version`으로 볼 수 있습니다.

소스로 실행할 때는 `.\.venv\Scripts\python.exe -B -X utf8 .\app\deskctl.py status`를 쓰세요. MCP 클라이언트에는 `status` 대신 `mcp`를 넣습니다.
