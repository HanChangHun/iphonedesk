# Control an iPhone while you work

[한국어](COMMANDS.ko.md) · [Review checklist](REVIEW.md)

iPhone Desk accepts commands through the same iPhone connection the window uses. You can minimize the window and keep typing in another Windows app. The commands use the phone video and input channels directly. They leave desktop focus, the pointer, keystrokes and the Windows clipboard alone.

## Allow one share

1. Start `iPhone Desk.exe`, select your iPhone and connect over USB or Wi-Fi with **View only** unchecked. Unlock the phone yourself. Open Calculator for a first test.
2. Choose **⋯ → Input settings → Allow local commands · MCP → Allow for this share**. Look for **MCP** in the title bar. You can now minimize iPhone Desk.
3. Turn off the same switch when finished. Stopping the share or closing the app also revokes access. Every new share starts with commands off.

**Who gets access?** Programs in the same Windows sign-in session can read the current iPhone screen and send input while the switch is on. This includes other local agents. The app uses a local Windows named pipe with no network listener. View-only shares, the Lock Screen, Notification Center and a lost video connection block access to the image and controls. Never rely on the switch to hide information already sent.

## Use local Codex

Use PowerShell to register the installed app with the [Codex CLI](https://learn.chatgpt.com/docs/extend/mcp?surface=app) once. This path stays the same after updates. If `codex mcp get iphonedesk` already shows it, skip registration.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
codex mcp add iphonedesk -- $ctl mcp
codex mcp get iphonedesk
```

Registration makes six tools available to a local MCP client. It grants no phone access on its own. If the tools are missing, start a new local Codex conversation. With Calculator open, try this request.

> Use iPhone Desk MCP only. In Calculator on my iPhone, check 2 + 3 and report the result. Leave my computer controls alone.

Each call to `iphone_screen` sends the current iPhone image to the requesting conversation. Keep personal information out of view. Handle logins, payments, codes and approvals directly on the phone with sharing stopped. Check the result before submitting a form or sending a message.

## Use PowerShell

Open PowerShell in a private working folder. For a portable build, set `$ctl` to the full path of its `deskctl.exe`. Choose a fresh filename in a private, local directory. The CLI saves the requested PNG and refuses to overwrite existing files.

```powershell
$ctl = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk\deskctl.exe'
& $ctl status
$preview = & $ctl screen --out .\preview.png | ConvertFrom-Json
$preview
```

Check the image yourself. To return to the Home Screen, use that view once.

```powershell
if ($preview.ok) { & $ctl button home --view $preview.view }
```

| Tool | CLI arguments after `deskctl.exe` | Result |
| --- | --- | --- |
| `iphone_status` | `status` | Check access and readiness without reading the screen. |
| `iphone_screen` | `screen --out FILE.png` | Read one image, its dimensions and a one-use `view`. MCP returns the image in memory. |
| `iphone_tap` | `tap X Y --view ID` | Tap at a pixel in the image. |
| `iphone_swipe` | `swipe X Y TO_X TO_Y --ms 300 --view ID` | Swipe for 100 to 1200 ms. |
| `iphone_type` | `type "Seoul" --view ID` | Enter up to 2048 characters in the focused phone field. Omit the text to read UTF-8 from standard input. |
| `iphone_button` | `button home --view ID` | Choose `home`, `switcher`, `back`, `backspace`, `return`, `space` or `tab`. Return can submit or send. |

Coordinates start at the top left of the returned image, with the first pixel at (0, 0). Use its original dimensions even if a viewer scales the image. Get a fresh screen before each input. An ID expires after 45 seconds and can become invalid sooner after movement, another screen request or manual input. Only one client should drive the phone at a time.

- If `access` is false, check the share, the switch and the path of the registered copy. If `ready` is false, check that the phone is unlocked and video is available.
- If the screen changes, wait for the animation to finish and read it again. After any timeout, check what happened on the phone before deciding whether to repeat an action. A successful send alone does not confirm the app accepted it.
- Text entry temporarily uses the iPhone clipboard and attempts to restore it. The separate **Auto-copy from iPhone** setting can still copy new phone content to Windows. Command arguments can appear in shell history.
- For a source checkout, use `.\.venv\Scripts\python.exe -B -X utf8 .\deskctl.py status` after setup. Run the app and client from the same checkout. Use `mcp` in place of `status` for a stdio client.
