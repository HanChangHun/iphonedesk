# Using iPhoneDesk

[Start here](../README.md) · [한국어](USAGE.ko.md) · [Troubleshooting](#troubleshooting)

Unlock your iPhone and close any other screen sharing sessions first. Use a USB data cable or, if Developer Mode is already on, [pair without a cable](#pair-without-a-cable).

## Language

The app uses Korean if the Windows display language is Korean. Otherwise, it uses English. Choose **⋯ → Language / 언어** to select **English**, **한국어**, or **Windows default**. The setting is saved on this PC and leaves your keyboard layout unchanged.

## AI chat

In version 2.0.0, install Codex CLI or Claude Code for Windows and sign in from a terminal with `codex login` or `claude auth login`. We tested Codex CLI 0.179.0 and Claude Code 2.1.353. Opening chat checks which tools are installed and runs only the selected CLI to discover models and options. This check sends no messages or phone images.

1. Click the sparkles in the right sidebar. The window expands to keep the phone the same size. Use the diagonal arrow to detach the chat and the dock icon to bring it back. On narrow desktops the chat opens separately.
2. Choose **Codex** or **Claude Code** at the top. If only one is installed, a blank new chat selects it automatically. Choose **Rescan installed AI tools** after installing another CLI. Switching providers starts a separate conversation. Use the clock to return to an earlier chat with its original provider and settings.
3. Click the model name above the editor. **Effort** and **Fast** appear when the selected model and CLI support them. Your choices are saved immediately for that provider and model, even before you send a message. New chats use your last choices for the provider. Each existing chat keeps its own settings. Fast starts off for a new model and may use more credits or cost extra. In Claude Code, **Check Fast availability** checks support without turning Fast on. If a saved setting is unavailable, choose **Refresh models** or **Reset model settings** from the model menu.
4. You can chat without a phone. To share a screen, connect with **View only** unchecked and select **iPhone access off → Allow screen only** below the message box. Choose **Allow screen and control** to allow tapping, swiping, text entry and buttons.
5. For a first test, open Calculator on the iPhone and ask “Use Calculator to add 2 and 3.” Press `Enter` to send or `Shift + Enter` for a new line. Select text and press `Ctrl + C` or right-click a message to copy it. Sending takes you to the latest message. Scroll up to read an earlier reply without following new text.
6. Pause and stop both cancel the request and revoke iPhone access. They cannot undo actions already performed. After pausing, grant access again if needed and click **Resume** to send a new request to check the current state and continue.

Click **+** for a new chat. Click the clock to search titles and messages.

- Click a chat to open it. Double-click or press `F2` to rename it.
- Hover over a chat to pin or archive it. Open **Archived** to restore it.
- Right-click or press `Shift + F10` for those actions and **Delete**. Pressing `Delete` also opens the confirmation dialog. Confirming permanently removes the chat and its messages from this PC’s chat history. Any records kept by your AI provider are managed separately.

During the same screen share, opening a new or existing chat with the same provider keeps the current level of access. Only the active chat can use it. Switching chats does not restart the five-minute timer. Access ends when you switch providers, close the panel, archive or delete the active chat, minimize the window, lock Windows, stop sharing or go five minutes without control input. An external MCP tool and the in-app chat cannot hold access at the same time.

**Access confirmation**  The first time you enable access for a provider, or upgrade from viewing to control, a dialog asks you to confirm. After that, selecting the same or a lower level in the access menu enables it immediately. Choose **Ask for confirmation again next time** to reset the reminder for that provider. The dot on the sparkles button indicates active access. The chat shows the current permission and operation.

**Privacy**  The CLI runs on this PC. Messages and requested screenshots go to the configured AI model. Screen text can influence an AI’s actions. Revoke access before displaying passwords, codes or payment information. Choose screen-only access whenever possible.

Installed and portable editions store titles, messages and model preferences in plain text in `%LOCALAPPDATA%\iPhoneDesk\chat\history.sqlite3`. Source builds use the `chat` folder in the checkout. The app’s chat database omits images and raw tool results. Text quoted in replies remains in the transcript. Archiving keeps the data. To remove all local chat history and model preferences, fully exit the app and delete that `chat` folder.

The panel reopens the last conversation. When a new CLI session is needed, your next message includes up to 24 recent messages totaling up to 12,000 characters from that conversation. The app restores neither screenshots nor access grants from history.

## Choose an iPhone

Select the phone by name under **Choose an iPhone**. A single authorized phone is preselected. Screen sharing starts when you click **Use USB** or **Use Wi-Fi**.

<img src="devices.en.png" width="406" alt="Example device picker with a personal iPhone on Wi-Fi and a work iPhone on both USB and Wi-Fi. Both names and addresses are fictional.">

- Each phone appears once, even when both USB and Wi-Fi are available. The current IP address appears under the name when Wi-Fi is available. A four-character code distinguishes phones with the same name.
- Click the refresh arrow or press `F5` to update the list. If the selected phone disappears, the app waits for you to choose again.
- Register each phone for Wi-Fi separately. When adding a phone over USB, trust this PC on the iPhone. If **Add iPhone to this PC** appears after you select the device, confirm that it is yours before adding it.

## View only

Select a phone, check **View only** and connect over USB or Wi-Fi. The app shows **View only** in the title bar and hides the bottom controls. It leaves touch and keyboard devices disconnected and ignores clipboard commands. Rotation and full screen still work.

The checkbox stays selected for the next connection. To regain control, stop sharing, clear the checkbox and reconnect. Both modes require Developer Mode.

## Wi-Fi

[Register over USB](../README.md#wi-fi) or follow the wireless setup below. Select your iPhone and click **Use Wi-Fi**. An Ethernet PC and Wi-Fi iPhone work together if they share a subnet and can reach each other.

- **Saved · No Wi-Fi reply** means the picker has no verified route right now. Unlock the iPhone and check that both devices use the same router. When the selected phone is unreachable, the picker tries up to four more times. Click **Find iPhone again** or press `F5` for a fresh search.
- With USB available, click **Retry Wi-Fi**. Choose **Use Wi-Fi** once an address appears. A warning about an earlier session is separate from the available connections. **Check sharing** asks the phone for its current status.
- To change connections, choose **⋯ → Stop sharing** and select the other option. The app never switches to another transport or another phone on its own.
- Hover over the purple dot in the title bar to see the connection type and start time.
- To renew the pairing, plug in the phone and choose **⋯ → Manage Wi-Fi → Pair again over USB** on the connection screen. In v1.1.0, connect over USB first if the developer image needs to be mounted again after a restart.

### Pair without a cable

**Wireless pairing is experimental.** Use your own PC and an iPhone running iOS 27 or later on the same trusted network. The PC needs a private IPv4 address. Leave your Bluetooth settings as they are.

1. On your iPhone, enable **Settings → Privacy & Security → Developer Mode**, restart and confirm. Skip this step if it is already on. If Developer settings are missing, [start with USB](../README.md#get-started).
2. On your PC, click **Wi-Fi setup**. If you see a device list, choose **⋯ → Manage Wi-Fi → Pair without a cable…**. If several addresses appear, choose the **PC address** on your iPhone’s network. Click **Start**.
3. Within two minutes, open **Settings → Developer → Paired Macs** on your iPhone. Under **Other Devices**, select **iPhoneDesk** with the same four characters shown on the PC. It may appear as a Mac. Tap **Pair** and enter the six digits from the PC only on that iPhone.
4. Check the iPhone name on the PC and click **Pair** within one minute. To start sharing, select that phone in the list and click **Use Wi-Fi**.

Minimizing the window or locking Windows cancels setup before the PC finishes saving. If it just finished, the device picker confirms this when you return. Once you enter the code, the iPhone may remember the pairing even if you cancel on the PC. [Unpair on the iPhone](#remove-a-phone) if you paired by mistake.

If the app exits unexpectedly while saving a pairing, the next launch removes only the permissions added by that request. Connections stay blocked if cleanup fails. Both the PC and the iPhone may still hold pairing records. Check the device and pair again over USB.

On first use or after restarting iOS, the app can prepare the Apple developer image over Wi-Fi. This may require internet access. If the PC does not appear, check whether you are on a guest network. Use USB if pairing or image preparation keeps failing.

### Find a paired phone by IP address

If your phone is on the same network and still shows **No Wi-Fi reply**, select it and open **⋯ → Manage Wi-Fi → Find by IP address…**. On the iPhone, go to **Settings → Wi-Fi**, tap ⓘ next to the connected network and look for **IP Address** under **IPv4 Address**. Enter that address and choose **Save**.

This PC keeps one private IPv4 address for that phone if its reply matches the pairing record. Each search checks that address and runs automatic discovery at the same time. The app checks the phone’s identity again when you connect. A saved address alone cannot enable sharing. If the router assigns a different address, a successful Wi-Fi connection at the new local IPv4 address updates the saved entry. You can also change it in the same dialog.

To stop checking the saved address, clear the field and choose **Delete address**. Automatic discovery continues. Choosing **Cancel** leaves your settings alone.

### Remove a phone

Choose **⋯ → Manage Wi-Fi → Remove from Wi-Fi list** to stop wireless discovery for the selected phone and remove its saved name and address. This works offline. You can still connect over USB.

Removing an entry or ending a session leaves the PC pairing in place. To revoke pairing, on your iPhone open **Settings → Privacy & Security → Safety Check → Manage Sharing & Access**. Continue to the Developer Mode screen, then tap the info button next to the computer to review sessions or unpair it. Turning off Developer Mode disables Device Hub screen viewing and control. [Apple’s Device Hub guide](https://support.apple.com/en-ca/guide/personal-safety/ips37dbab2a1/1.0/web/1.0) explains both options.

## Your first click

Open **Clock → World Clock → +** in the Windows window. Click the city search field. Type `서울`, pause, then clear the field and try `Seoul`. Use your Windows input language for both. Choose Cancel to leave the list unchanged.

## Mouse and keyboard

Click **Hide sidebar** at the bottom of the right sidebar. To bring it back, click **Show sidebar** at the right end of the bottom bar. This works in the device picker and in **View only** too. The app remembers your choice when you reopen it.

When sharing starts, the screenshot, screen recording and stop sharing buttons appear in the sidebar and the window keeps its size.

From left to right, the bottom row has **Notification Center**, **Full screen**, **Home**, **App switcher**, and **Keyboard**. The bell opens and closes Notification Center. The keyboard opens the draft editor.

| Action | Windows input |
| --- | --- |
| Tap, long press, drag | Left click, hold, or drag inside the image |
| Scroll or zoom | Wheel · Shift + wheel for horizontal scrolling · Ctrl + wheel for pinch |
| Back | Right click or `Alt + ←` for the left-edge gesture in compatible apps |
| Notification Center | With the iPhone unlocked, click the bell or press `Ctrl + ↓` to open or close it. Home also closes it. |
| Home | Middle click, `Ctrl + H`, or a quick drag up from the bottom center |
| Dismiss the Lock Screen after Face ID | During sharing, wait for the padlock on your iPhone to open. Press `Ctrl + H` on the PC or drag up from the bottom center. Once iPhoneDesk confirms the phone is unlocked, the swipe returns you to the Home Screen or your last app. |
| App switcher | `Ctrl + ↑` or drag up from the bottom center, pause until **App Switcher** appears and release |
| Type | Click a phone text field and type. A preview appears over the bottom of the phone image. Pause to insert the text. |
| Write a longer message | `Ctrl + K` opens an editor. Press Enter to paste into the selected field. |
| Paste PC text or an image | `Ctrl + V` in the mirrored view or **⋯ → Input settings → Paste from PC** |
| Copy to the phone without pasting | `Ctrl + Shift + V` |
| Reconnect input while video stays live | `F5` |
| Rotate the view or toggle full screen | **⋯ → Rotate screen** or `Ctrl + R` rotates the view on your PC. `F11` toggles full screen. |
| Screenshot | Click the camera in the right sidebar to save a [full-resolution PNG](#recording-and-diagnostics). |
| iPhone volume | Click a **+** or **−** speaker button in the sidebar for one step. Hold it to keep adjusting. These buttons are hidden in **View only**. |
| Lock iPhone | Click the padlock below the volume buttons. Unlock the phone on the device itself. The padlock is hidden in **View only**. |
| Stop sharing | Click the monitor with an **×** in the sidebar or choose **⋯ → Stop sharing** to return to the device picker. |

### Window controls

Drag the title bar to move the window. Double-click it to maximize or restore. Drag any edge or corner to resize. The pin keeps the window on top. Choose **⋯ → Help and shortcuts** or press `F1` for help.

If you use [PowerToys FancyZones](https://learn.microsoft.com/en-us/windows/powertoys/fancyzones) with Shift activation, hold `Shift` and drag the title bar into a zone. Dragging inside the iPhone screen sends a touch gesture to the phone.

**Minimizing or closing the window ends sharing** and revokes access for [local commands and MCP](COMMANDS.md). Restoring the window does not reconnect, even if auto-reconnect is on. Select your iPhone and connect again to resume.

- **Minimize** keeps the window on the taskbar. Click its taskbar icon to restore it.
- Click **×** or press `Alt + F4` to leave iPhoneDesk running in the Windows system tray. Click the tray icon or launch iPhoneDesk again to restore the same window. You can also right-click the icon and choose **Open**.
- To quit, choose **⋯ → Quit** or right-click the tray icon and choose **Quit**. If the tray is unavailable, closing the window quits the app.

Windows lock and sleep also end sharing. On the connection screen, **Check sharing** checks the media session count without starting a new stream.

Pairing and screen sharing require Windows lock notifications. Try again if you see a warning about these notifications. If it persists, quit and restart the app.

### Typing

With **Use PC keyboard** on, your text appears over the bottom of the phone image. Pause to insert it in the selected iPhone field. The preview disappears as the app sends the text. The phone image stays the same size and in the same position throughout.

After about 420 ms of inactivity, the app asks Windows to finish a complete Korean syllable. Unfinished consonants and vowels stay in the editor. If Windows is still composing, hover over the preview for help. If you switch windows with a draft pending, return to the correct field and press Enter to commit or Esc to cancel.

**Enter can send a message** once the text reaches the phone. To review a longer draft, click the keyboard button or press `Ctrl + K`. If the editor covers the field, use its arrow to move it to the top or bottom. `Ctrl + V` pastes into the editor, Enter inserts the draft on the phone and `Esc` closes the editor with the draft still in the app.

To use the iPhone hardware keyboard layout, turn off **⋯ → Input settings → Use PC keyboard**. If the on-screen keyboard disappears, try **Restore iPhone keyboard** in the same menu.

### Clipboard

**From iPhone to PC**, turn on **⋯ → Input settings → Auto-copy from iPhone** in control mode. Copy a link on the phone, then press `Ctrl + V` in Notepad. Only new copies from the phone are eligible.

- The setting starts off and is remembered for each iPhone on this PC. Copying pauses on the Lock Screen and in Notification Center. It stops when you minimize or close the window. View only and disconnected sessions never receive copies.
- Copy one item at a time. The app can receive plain text or web links up to 512 KiB in UTF-8 and PNG or JPEG images up to 8 MiB and 24 megapixels. It skips unsupported primary formats and items marked private.
- A new copy replaces the current Windows clipboard. Plain text can contain sensitive information, including verification codes. Turn the feature off when you no longer need it. The app asks [Windows to exclude incoming items from clipboard history and cloud sync](https://learn.microsoft.com/en-us/windows/win32/dataxchg/clipboard-formats#cloud-clipboard-and-clipboard-history-formats). Other apps can still read the current clipboard.

**From PC to iPhone**, use the existing paste or copy shortcuts. Copying something on your PC alone does not send it to your phone.

If the app detects a new copy on the phone just before sending the paste shortcut, it cancels the paste.

Typing from Windows and using `Ctrl + K` temporarily use the iPhone clipboard. The app tries to restore its previous contents unless something else has been copied in the meantime. Some rich formats cannot be restored, and a disconnect can interrupt restoration.

An explicit `Ctrl + V` or `Ctrl + Shift + V` leaves the new item on the phone. The limit is 512 KiB of UTF-8 text or 8 MiB for an image encoded as PNG. An app can decline a paste even when the item reached the clipboard.

## Recording and diagnostics

A new share starts with recording, buffering, diagnostics and playback audio off. Close sensitive apps and notifications before capturing the screen.

Open **⋯ → Recording and screenshots**.

| Goal | Steps |
| --- | --- |
| Save one frame | Click the camera in the sidebar or choose **Save full-resolution PNG** to save the original image from iOS under `iPhoneDesk` in Pictures. PC window size and manual rotation have no effect on the PNG. |
| Record from now | Click the circle below the camera in the sidebar or choose **Start screen recording**. A red **● REC** appears. Click the square that replaces the circle or choose **Stop and save recording** to save a silent MP4 under `iPhoneDesk` in Videos. Rotation fits the image into the original video canvas without stretching it. |
| Save what happened before a problem | Enable **Buffer the last 30 seconds** in advance. With **30s buffer on** visible, press `F9` in the app or choose **Save last 30 seconds** immediately after the problem. Buffering continues after a save. |
| Review a saved file | Go to **⋯ → Saved files** to review the last file. Choose **Open folder** for files saved in the default location. |

If Windows Controlled folder access or another restriction prevents iPhoneDesk from creating a file in Pictures or Videos, it saves that file in `%LOCALAPPDATA%\iPhoneDesk\Captures`. This applies to screenshots (PNG), recordings and 30-second replays (MP4). Diagnostic ZIPs stay with their video. Choose **⋯ → Saved files → Open Captures folder** to find these files, even after restarting the app.

Recordings contain only the iPhone screen. To include AI chat, dock the chat panel and select the iPhoneDesk window in a Windows recording tool.

Recording and buffering work independently. Replay keeps up to 30 seconds in memory with a 96 MiB limit on compressed pictures. A recent start or a busy screen can shorten the clip. Turning buffering off discards unsaved history.

When sharing ends, including when you minimize or close the window, the app saves the current recording, clears unsaved history and stops audio. It does the same when you switch devices, lock the iPhone or open Notification Center, or if the app can no longer verify the screen state. Returning to the app does not restart recording.

If video stalls while the same iPhone remains connected, the app ends recording and playback and stops adding pictures to the buffer. Press `F9` right away to save the pre-stall pictures. Anything older than 30 seconds at the moment of the click has already expired. To buffer again, choose **Discard unsaved replay** or wait for the remaining pictures to expire.

If a save is still running 12 seconds after you choose **Quit**, a progress window appears. The app exits when saving finishes. A `.partial.mp4` left after a forced exit can contain private screen content. The last segment may be missing, or the file may be unplayable.

### Investigating a problem

Before starting recording or buffering, choose the options you need under **Diagnostics**. They apply only to this share.

- **Show taps and drags** draws the contacts and paths sent by the app on the saved video. The live view and PNG stay clean.
- **Show FPS, decode time and skips** adds elapsed time and the three measurements below to the video. A still screen can have a low frame rate.
- **Also save a diagnostic ZIP** packages the same interval as `screen.mp4` and `timeline.jsonl`, one JSON object per line. A separate MP4 remains available for review. Check your Windows folder sync settings if you sync Videos.

| Log field | How to interpret it |
| --- | --- |
| `ms` | The first saved video frame is zero. For example, 2350 corresponds to 2.350 seconds in the player. The last line gives the total `duration_ms`. |
| `input` | A touch, drag, scroll or button action sent to the phone. Compound gestures use the completion time of the send. The time iOS applied an action is unknown. |
| `fps` | Decoded pictures delivered to the PC preview queue in the previous second. The file can have a different frame rate. |
| `decode_ms` | Time from dequeuing the latest video batch to completing decode and preview scaling. The value is null after a second without a new picture. This excludes phone encoding, network travel and display scanout. |
| `preview_skipped` | Pictures replaced in the previous second before the PC preview consumed them. Network frame loss is unknown. |

The log omits typed text, key values, clipboard data, coordinates, other Windows apps, accounts, device names, identifiers and IP addresses. **The video can still reveal private content and any touch marks you enabled.** Nothing is uploaded automatically. Review the entire MP4 and log before sharing. Reproduce the issue with test data if needed.

## Playback and connection recovery

- **⋯ → Play iPhone audio** plays iPhone media through the default Windows output. If unavailable, a message appears and the screen stays live. The app requests no microphone or call audio. Recordings contain video only.
- **⋯ → Connection settings → Auto-reconnect to this iPhone** is off by default. After a successful share, a lost connection can trigger up to five attempts using the same phone and transport. Choose **Cancel** to stop. Ending the share, locking Windows or putting the PC to sleep stops retries. View only stays in effect. Pending input, recording, buffering, audio and MCP or CLI grants do not carry over.
- During a call the app shows live pictures while iOS continues sending them. If the picture can no longer be verified, input pauses and the app requests fresh video. Enable **Connection settings → Allow stills if video stops** for this share to request occasional temporary pictures when the media service is busy and iOS permits it. Temporary pictures never enable input or become part of a recording or screenshot. Camera or microphone use can interrupt all pictures. Continuous viewing during calls depends on the phone and iOS.
- Live display and manual control resume when fresh video returns. View only remains read-only. The app does not query call status.

Right-click the title bar or press `F6` for the menu. Use `F7` and `F8` to shrink or enlarge a normal window. **⋯ → iPhone buttons** offers volume controls, Siri and Lock. Enable **Click or double-click the Home bar** to click the bottom center for Home or double-click for the app switcher. A single click waits for the double-click interval. Right-clicking inside the phone still goes back.

## Connection report

Open **⋯ → Connection settings → Connection report** even if no phone appears. Check before quitting the app. The report shows the version and edition, latest USB and Wi-Fi scans, counts of connections you started, the current stage and recent outcomes. Quitting the app clears this history.

For example, `USB scan: timeout` means the phone or USB service took too long to respond. Unlock your iPhone and try again. `trust_required` means pairing needs attention. [See other diagnostic codes](CONNECTION_STATS.md#diagnostic-codes).

Use **Copy report** if you need help. **Public GitHub form** opens an empty issue form. Review the report and paste only the parts you want to share. Keep private screenshots, videos and diagnostic ZIPs out of public issues. [Report vulnerabilities privately](SECURITY.md).

### Share usage statistics

Usage sharing is off by default. All features work without it. Releases through v2.0.0 send no usage statistics to an external service.

Builds with a configured destination ask once after the first working iPhone video appears. Choose **Show details** to review the fields and destination. Counting starts only when you select **Agree**. If you decline or close the dialog, you can still opt in later under **⋯ → Connection settings → Share usage statistics**.

After five minutes of visible iPhone video in a UTC day, the app sends the version and whether you met that threshold on at least three of the last seven days. It sends this once a day. View only counts. Time spent locked, minimized or without valid video is excluded. Connection attempts, failure reasons, reports, screen contents, input, clipboard data and device IDs stay out of the statistics.

Cloudflare processes requests and can see your IP address. The service stores only daily counts by version for 30 days. Recovery history on the Free plan can retain deleted counts for up to seven more days. Turning sharing off in the same menu clears local progress and qualifying days. It cannot recall requests in progress or remove past contributions to totals. See [how consent resumes and how to test locally](CONNECTION_STATS.md).

## Troubleshooting

| What you see | What to try |
| --- | --- |
| The phone is missing | Unlock it, check the data cable, and verify that Apple Devices recognizes it. [Check the trust prompt](https://support.apple.com/en-us/109054). |
| Trust prompt keeps returning | Check that Apple Devices sees the unlocked phone, then press `F5`. If Developer Mode is already on, try [wireless pairing](#pair-without-a-cable). |
| Wi-Fi cannot find the phone | Unlock it and confirm the phone and PC share a network. Guest networks and some company networks block discovery or traffic between clients. Use USB if this happens. |
| The first connection stalls | Close other screen sharing sessions. Preparing Apple's developer disk image may require internet access after a restart. |
| Unconfirmed shutdown | Check Device Hub on the iPhone. Select that same phone and choose **Check sharing**. The app skips a server-wide stop if other sessions are present or ownership is unclear. |
| **View only** in the title bar | Stop sharing, clear **View only** and reconnect to control the phone. |
| The picture stays still | Reading a stationary screen does not end the session. A stalled connection or a stream that cannot be decoded can still end sharing. |
| Text looks soft | Stop scrolling briefly, then compare at the same window size over USB and Wi-Fi. The app scales the decoded frame for your display and requests a fresh image after movement settles. The phone controls the detail available in the stream. |
| Video freezes or input is delayed | Stale commands are discarded. Check the screen before trying again. Select the phone and connection type again after a disconnect. |
| A black screen or an unlock prompt | Wake and unlock the iPhone. If the Lock Screen is still visible on the PC, press `Ctrl + H`. The app never replays a key pressed before authentication. If it cannot verify the screen state, swipe up on the iPhone. |
| The picture updates, but no app responds | Press `F5` to reconnect touch and keyboard input. If necessary, stop sharing and reconnect. |
| Only one app ignores clicks | Try a harmless control in Calculator. If it works there, use the phone directly for the affected app. The phone can receive an input even when the app ignores it. |
| Notification Center is open | Click the bell or Home to dismiss it. This also works if the panel was open when you connected and iPhoneDesk can confirm the phone is awake and unlocked. Text and clipboard commands remain unavailable until you close the panel. |
| The camera or microphone is unavailable | Stop screen sharing before using them. |

### Developer Mode

If the switch is missing, finish [setup](../README.md#get-started) through the trust prompt. With only your own iPhone connected over USB, run these PowerShell commands for the installed app.

```powershell
$homeDir = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk'
if (-not (Test-Path -LiteralPath "$homeDir\current.txt" -PathType Leaf)) {
    $homeDir = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk'
}
$version = (Get-Content -LiteralPath "$homeDir\current.txt" -Raw).Trim()
& "$homeDir\versions\$version\runtime\python.exe" -I -B -X utf8 -m pymobiledevice3 amfi reveal-developer-mode
```

[This command](https://github.com/doronz88/pymobiledevice3/blob/v11.78.1/pymobiledevice3/cli/amfi.py) asks iOS to show the switch. Review [Apple’s guidance](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) and choose whether to enable it on the phone. Enabling it reduces some security protections and requires a restart and confirmation.

### Device Hub

The [streaming library](https://github.com/doronz88/pymobiledevice3/blob/v11.78.1/pymobiledevice3/remote/core_device/media_stream_offer.py#L419-L431) identifies the receiver as `Mac15,9`. This can cause Device Hub to label a Windows connection as a Mac.

Compare the app’s last connection time with [paired computers and recent sessions](https://support.apple.com/en-ca/guide/personal-safety/ips37dbab2a1/1.0/web/1.0). Investigate unfamiliar times or devices separately.

## Windows startup and updates

To open the device picker when you sign in, select **⋯ → Start with Windows** in the installed app. This option is off by default. It affects only your Windows account. The app waits for you to connect and never enables local commands on its own. Clear the option to remove the shortcut from `shell:startup`.

By default, the installed app checks for updates about every six hours while running, including in the system tray. If an automatic check fails, it retries in about 15 minutes. Under **⋯ → Updates**, clear **Automatically check for updates** to turn off automatic checks or select **Check now** to check immediately.

Starting with v1.3.0, the device picker shows a banner when an update is available. End any active screen sharing and wait for recordings to finish saving. Choose **Install & restart** in the banner or under **⋯ → Updates** to download and verify the installer. The app closes, setup shows its progress and iPhoneDesk reopens when installation finishes.

To update later, dismiss the banner. Automatic checks keep that version hidden for the rest of the session. Select **Check now** to show it again. Quitting the app skips installation. If you’re upgrading from v1.2.0 or earlier, the old app still installs a prepared update on exit.

The portable copy checks GitHub only on request. Choose **View on GitHub** in the same menu, download the latest ZIP and extract it into a new folder. Quit your old copy before opening the new one. The ZIP shares the installed app’s preferences and device list but never changes its update schedule or registers a startup shortcut.

## Uninstall and revoke access

1. If an update is installing, let it finish first. Clear **Start with Windows** if enabled. Turn off local commands, stop sharing and quit iPhoneDesk.
2. To revoke this computer's access, [unpair it on the phone](#remove-a-phone). Review whether you still need Developer Mode. To clear USB trust for **all** computers, follow [Apple’s instructions](https://support.apple.com/en-us/109054) under **Settings → General → Transfer or Reset iPhone → Reset → Reset Location & Privacy**. This also resets location and privacy permissions for apps.
3. If you registered the tool in Codex under the name `iphonedesk`, run `codex mcp remove iphonedesk` and restart the client. Remove any other registrations from the corresponding clients. Close the shell used for CLI commands.
4. Check the target in the iPhoneDesk Start menu shortcut properties and remove only that app folder. New installations use `%LOCALAPPDATA%\Programs\iPhoneDesk`. Upgrades from 1.x keep their original folder. Delete its **iPhoneDesk** shortcut from `shell:programs` and unpin it from the taskbar. For a portable copy, use its extracted folder.
5. To clear settings and downloaded updates, review `%LOCALAPPDATA%\iPhoneDesk`. Keep it if another installed or portable copy still needs this shared folder. Before deleting it manually, move any files you want to keep from `Captures` to a location outside the settings folder. Source checkouts keep the files listed below in the project directory. Leave other applications’ Apple pairing records and shared caches alone. Saved PNGs, videos, diagnostic ZIPs and images in conversations can remain after uninstalling.

## Privacy

- Handle unlock, passwords, verification codes, payments and approvals directly on your iPhone. Stop sharing before handling sensitive information.
- The optional [recording tools](#recording-and-diagnostics) save files on this PC. The diagnostic log contains timing, performance measurements and action types only. It omits screen pixels, keystrokes and clipboard contents. [Local commands](COMMANDS.md) open a local Windows pipe for one share. In v1.0.0, other apps in the same sign-in session can use that access. Version 1.1.0 and later require approval for one tool and revoke it after five minutes without input. The CLI saves a PNG only with an explicit output path. MCP sends a requested image to the calling conversation. [Auto-copy from iPhone](#clipboard) requires a separate choice for each phone.
- Source checkouts keep settings in the project folder. Installed and portable builds use `%LOCALAPPDATA%\iPhoneDesk`. The app saves window geometry, the language choice, View only, auto-reconnect, Home bar clicks, clipboard preferences for individual phones, verified iPhone names and hashes of devices awaiting shutdown confirmation in `window.ini`. The picker requires a fresh response before it displays a Wi-Fi address. If you rename your iPhone, connect over Wi-Fi once to update the saved name. The app remembers whether it has asked about sharing usage statistics. If you opt in, `window.ini` also holds today's progress and seven daily qualification bits.
- If you opt in, `wifi-addresses.ini` maps each selected phone’s identifier hash to its last verified private IPv4 address. It contains no service ports or pairing keys. Keep this file private.
- `wifi.sha256` stores a hash for each registered device. When `device.sha256` exists, the app restricts both connection types to devices on that list. Keep these files private.
- During wireless setup, `wifi.pending` temporarily stores a device identifier hash and which permissions the request would add. If cleanup fails, quit other copies of iPhoneDesk, check write access to the settings folder and verify the original allowlist before reopening. Keep this file private and in place until recovery finishes.
- Apple software and the device library maintain pairing records and developer image caches separately.

[Report an issue](https://github.com/HanChangHun/iphonedesk/issues) with your Windows and iOS versions, the action you tried, and what happened. Omit device identifiers, personal screenshots and clipboard contents.
