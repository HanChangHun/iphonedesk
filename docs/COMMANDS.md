# Control an iPhone while you work

[한국어](COMMANDS.ko.md) · [Review checklist](REVIEW.md)

Codex or PowerShell can read and control the iPhone you're sharing without touching your PC's mouse or keyboard. Keep the iPhoneDesk window open, not minimized.

You don't need any of this for the [AI chat inside the app](USAGE.md#ai-chat), and the two can't have access at the same time. v1.0.0 can't keep other programs out, so update it first.

## Approve a tool

You approve one tool each time you share. For Codex, [register the app](#use-local-codex) first. Don't let an AI approve access for you.

1. Connect the iPhone with **View only** off.
2. Under **⋯ → Settings → Input**, choose **Allow local commands · MCP** and click **Listen for requests**.
3. Within a minute, call `iphone_status` from the tool you want to use. In PowerShell, run the [first command block below](#use-powershell).
4. Open the **⋯** menu in iPhoneDesk and check that the pairing code matches the six digits from the tool. If it doesn't, turn local commands off.
5. Within a minute, choose **Allow screen only** or **Allow screen and control** from the same menu.

When you're done, choose **⋯ → Turn off local commands · MCP**. To change the tool or its access, turn them off and start again.

## Access and its limits

**Access ends after five minutes without input.** Reading the screen doesn't extend it. Access also ends when sharing stops, you minimize the window or Windows locks. It belongs to one MCP process or CLI key, and conversations that use the same MCP process share it.

An approved tool doesn't ask again before each action, and text on the iPhone screen can trick it into doing something you didn't ask for. Approve only tools you trust, and pick **Allow screen only** if they don't need to control anything.

Any screen a tool reads goes into its conversation, and you can't take it back. When you can, stop sharing and use the iPhone itself to sign in or pay. Check messages yourself before they're sent.

**Auto-copy from iPhone** pauses while a tool has control permission. Screen-only access leaves it running. Three seconds after you revoke control, new copies reach the PC again.

## Use local Codex

Register the app with [local Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=app) once from PowerShell. For the portable build, set `$ctl` to the `deskctl.exe` in your extracted folder.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk\deskctl.exe'
if (-not (Test-Path -LiteralPath $ctl -PathType Leaf)) {
    $ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
}
codex mcp add iphonedesk -- $ctl mcp
codex mcp get iphonedesk
```

Start a new Codex conversation and try this.

> Call iphone_status through iPhoneDesk MCP and show me the code. Wait until I approve control in the app. Then use my iPhone Calculator to check 2 + 3. Don't touch my PC's mouse or keyboard.

## Use PowerShell

Open a new terminal and create a temporary key. The portable build needs its own `$ctl` here too.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk\deskctl.exe'
if (-not (Test-Path -LiteralPath $ctl -PathType Leaf)) {
    $ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
}
$env:IPHONE_DESK_CLI_KEY = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
& $ctl status
```

Every program you start from this terminal inherits the key, so don't use the terminal for anything else. Don't print or share the key either. Once you've approved access in the app, save the screen from the same terminal. Existing files are never overwritten.

```powershell
& $ctl status
$preview = & $ctl screen --out .\preview.png | ConvertFrom-Json
$preview
```

Check the image, then go to the Home Screen and remove the key.

```powershell
if ($preview.ok -and $preview.control) { & $ctl button home --view $preview.view }
Remove-Item Env:IPHONE_DESK_CLI_KEY
```

When you finish, turn off local commands in the app and delete the PNG.

## Commands

| MCP tool | Arguments after `deskctl.exe` | What it does |
| --- | --- | --- |
| `iphone_status` | `status` | Checks access and whether the phone is ready, without reading the screen. |
| `iphone_screen` | `screen --out FILE.png` | Returns the screen and its size. With control access, it also returns a one-use `view`. |
| `iphone_tap` | `tap X Y --view ID` | Taps a point in the image. |
| `iphone_swipe` | `swipe X Y TO_X TO_Y --ms 300 --view ID` | Swipes for 100 to 1200 ms. |
| `iphone_type` | `type "Seoul" --view ID` | Types up to 2048 characters into the selected field. Leave the text out to read UTF-8 from standard input. |
| `iphone_button` | `button home --view ID` | Presses `home`, `switcher`, `back`, `backspace`, `return`, `space` or `tab`. `return` can send a message. |

Coordinates use the original size of the returned image, with (0, 0) at the top left.

Each `view` works once, so read the screen again before every input. It also expires after 45 seconds, when the screen moves or when other input gets in between. If a reply is slow, look at the screen before you repeat the action.

Typed text passes briefly through the iPhone clipboard, and anything on the command line may stay in your shell history.

If `access` is false, check that you've turned on and approved local commands, and that the registered `deskctl.exe` belongs to the copy of the app that's running. If `ready` is false, unlock the iPhone. To see the version, run `.\deskctl.exe --version` in the app folder.

When running from source, use `.\.venv\Scripts\python.exe -B -X utf8 .\app\deskctl.py status`. For an MCP client, replace `status` with `mcp`.
