# Control an iPhone while you work

[한국어](COMMANDS.ko.md) · [Review checklist](REVIEW.md)

iPhoneDesk accepts commands through the same iPhone connection the window uses. Leave its window open while you type in another Windows app. The commands use the phone video and input channels directly. They leave desktop focus, the pointer, keystrokes and the Windows clipboard alone.

If you still use [v1.0.0](https://github.com/HanChangHun/iphonedesk/blob/v1.0.0/docs/COMMANDS.md), upgrade before enabling local commands. Access in that version extends to other programs in your Windows session.

## Chat in the app

In version 2.0.0, click the sparkles in the sidebar and choose [Codex or Claude Code](USAGE.md#ai-chat). Sign in to your chosen CLI on this PC. Select phone access in the chat. Codex uses isolated dynamic tools and Claude Code uses a private MCP connection over standard input and output. Both receive the same six iPhone tools. You can skip external registration and pairing codes. If another tool already has access, turn off its access first.

## Approve one external tool per share

1. Start `iPhoneDesk.exe`, select your iPhone and connect over USB or Wi-Fi with **View only** unchecked. Unlock the phone yourself. Open Calculator for a first test.
2. Choose **⋯ → Input settings → Allow local commands · MCP → Listen for requests**. Within a minute, call `iphone_status` in the tool you intend to use or run `status` in a private shell as shown below.
3. Compare the six digits returned by that tool with the number at the top of iPhoneDesk. Within a minute, go back to **Input settings** and confirm **Allow screen only** or **Allow screen and control**. Turn the switch off if you see an unexpected request or a different code. Always approve it yourself.
4. Check status again. `access` allows screen reads. Input also requires `control`. The title bar shows the waiting state, permission or most recent operation.
5. Turn off the switch when done. To change clients or permissions, start again. Access ends on disconnect, Windows lock, sleep or end of sharing. It also ends **five minutes after approval or the last successful tool input**. Status and screen reads never extend it, so screen-only access always lasts at most five minutes.

In v1.2.0 and later, the approval dialog also shows the process ID and executable path that Windows reported for the pairing request. A packaged client normally shows its bundled `runtime\python.exe`. Several tools can use the same interpreter, so always compare the six digits. If the path cannot be displayed safely, the request is refused. These details stay in the app.

Minimizing or closing the window ends sharing and revokes tool access, even if the app stays in the system tray. To resume, reopen iPhoneDesk, reconnect and approve the tool again.

The Windows named pipe is local to your sign-in session. One approved MCP process or CLI key signs each request. Restarting the MCP adapter requires a fresh approval. Conversations sharing one MCP process also share its access. These controls cannot protect you from malware on your PC or a misbehaving approved tool.

**View only** before connecting disables all local commands. **Allow screen only** during a control session lets one tool read images. The Lock Screen, Notification Center and lost video block both images and input. Revoking access cannot retrieve images already shared.

To check the version offline, run `.\deskctl.exe --version` from the app folder. When using the ZIP, replace the installed path in the examples below with the path to `deskctl.exe` in your extracted folder.

## Use local Codex

Use PowerShell to register the installed app with the [Codex CLI](https://learn.chatgpt.com/docs/extend/mcp?surface=app) once. This path stays the same after updates. If `codex mcp get iphonedesk` already shows it, skip registration.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk\deskctl.exe'
if (-not (Test-Path -LiteralPath $ctl -PathType Leaf)) {
    $ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
}
codex mcp add iphonedesk -- $ctl mcp
codex mcp get iphonedesk
```

Registration makes six tools available to a local MCP client. It grants no phone access on its own. If the tools are missing, start a new local Codex conversation. With Calculator open, try this request.

> Call iphone_status through iPhoneDesk MCP and show me the code. Wait until I approve control in the app. Then use my iPhone Calculator to check 2 + 3. Leave my computer controls alone.

Each call to `iphone_screen` sends the current iPhone image to the requesting conversation. Keep personal information out of view. Handle logins, payments, codes and approvals directly on the phone with sharing stopped. Check the result before submitting a form or sending a message.

Text on a phone screen can try to direct an AI tool. The app includes a `warning` in every successful MCP and CLI screen result. Only act on the user's request. The warning cannot enforce a client's behavior. Choose **Allow screen only** when you only need to view the image.

## Use PowerShell

Open PowerShell in a private working folder. For a portable build, set `$ctl` to the full path of its `deskctl.exe`. Choose a fresh filename in a private, local directory. The CLI saves the requested PNG and refuses to overwrite existing files.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk\deskctl.exe'
if (-not (Test-Path -LiteralPath $ctl -PathType Leaf)) {
    $ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
}
$env:IPHONE_DESK_CLI_KEY = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
& $ctl status
```

Keep the temporary key private. Never print, share or persist it. Child processes inherit it, so use a dedicated terminal and avoid launching other programs from it. Compare the codes and approve access in iPhoneDesk, then continue in the same terminal. The MCP adapter ignores this variable.

```powershell
& $ctl status
$preview = & $ctl screen --out .\preview.png | ConvertFrom-Json
$preview
```

Check the image yourself. To return to the Home Screen, use that view once.

```powershell
if ($preview.ok -and $preview.control) { & $ctl button home --view $preview.view }
Remove-Item Env:IPHONE_DESK_CLI_KEY
```

Turn off local commands in the app as well. Delete the PNG when you no longer need it.

| Tool | CLI arguments after `deskctl.exe` | Result |
| --- | --- | --- |
| `iphone_status` | `status` | Check access and readiness without reading the screen. |
| `iphone_screen` | `screen --out FILE.png` | Read one image and its dimensions. Only control access includes a one-use `view`. MCP returns images in memory. |
| `iphone_tap` | `tap X Y --view ID` | Tap at a pixel in the image. |
| `iphone_swipe` | `swipe X Y TO_X TO_Y --ms 300 --view ID` | Swipe for 100 to 1200 ms. |
| `iphone_type` | `type "Seoul" --view ID` | Enter up to 2048 characters in the focused phone field. Omit the text to read UTF-8 from standard input. The CLI accepts a byte order mark, strips one final line ending and rejects overlong input in full. |
| `iphone_button` | `button home --view ID` | Choose `home`, `switcher`, `back`, `backspace`, `return`, `space` or `tab`. Return can submit or send. |

Coordinates start at the top left of the returned image, with the first pixel at (0, 0). Use its original dimensions even if a viewer scales the image. Get a fresh screen before each input. An ID expires after 45 seconds and can become invalid sooner after movement, another screen request or manual input. Only one client should drive the phone at a time.

- If `access` is false, check the share, the switch and the path of the registered copy. If `ready` is false, check that the phone is unlocked and video is available.
- If the screen changes, wait for the animation to finish and read it again. After any timeout, check what happened on the phone before deciding whether to repeat an action. A successful send alone does not confirm the app accepted it.
- Text entry temporarily uses the iPhone clipboard and attempts to restore it. The separate **Auto-copy from iPhone** setting can still copy new phone content to Windows. Command arguments can appear in shell history.
- For a source checkout, use `.\.venv\Scripts\python.exe -B -X utf8 .\app\deskctl.py status` after setup. Run the app and client from the same checkout. Use `mcp` in place of `status` for a stdio client.
