# iPhoneDesk 2.0.0 review

[한국어](REVIEW.ko.md)

Use these checks on Windows 11 x64. Finish any work in another copy of iPhoneDesk and quit it before you start. Only one copy runs at a time. [Download and checksum](https://github.com/HanChangHun/iphonedesk/releases/tag/v2.0.0)

## Start

- **Installer**. Run setup and select **Install**. You need internet access the first time. Open iPhoneDesk from Start. Under **⋯ → Updates**, you can turn **Automatically check for updates** on or off.
- **Portable ZIP**. Extract the entire archive into a new folder. Open `iPhoneDesk.exe` and keep `app` and `runtime` beside it. Python is included.
- **Source checkout**. Use 64-bit Python 3.13 for Windows. Run `app\Setup.cmd` once, then `app\iPhoneDesk.cmd`.
- Press `F1` to check the version. Opening the window lists devices. Sharing starts only after you choose a device and connect.
- The installed and portable apps keep settings in `%LOCALAPPDATA%\iPhoneDesk`. A source checkout uses its own folder. Keep settings and pairing records on this PC.

All modes require iOS 27 or later and Developer Mode. Use Apple Devices and a trusted USB connection or try [wireless pairing](https://github.com/HanChangHun/iphonedesk/blob/v2.0.0/docs/USAGE.md#pair-without-a-cable). Unlock your phone and try USB first after a restart. Wi-Fi is available when the picker shows an address below the name.

## Startup and updates in v2.0.0

- Launch the app with no phone attached. Check that the picker opens while the app searches. Try opening the menu and closing the window before the search finishes. Reopen the app and check that discovery completes.

- In the installed app, **⋯ → Start with Windows** is off by default. Turning it on and back off adds and removes the iPhoneDesk shortcut in your Startup folder. Signing in opens the picker. Choose a phone and connect to start sharing.
- Leave the installed app running in the system tray with automatic checks enabled. It checks about every six hours and retries a failed check after about 15 minutes. Dismiss an update banner and confirm that the next automatic check for that version leaves it hidden. Choose **Check now** to see it again.
- Choose **⋯ → Updates → Check now** in the installed app. If an update is available, check the version number in the banner. Dismiss the banner and choose **⋯ → Quit**. Verify that setup does not start.
- Reopen the app and check again. Stop recording and end screen sharing, then choose **Install & restart**. After download and verification, the app closes and setup shows its progress. Press `F1` when the app reopens to confirm the new version.
- In the portable app, **⋯ → Updates → Check now** reads the release list only. Choose **View on GitHub**, download the new ZIP and extract it into an empty folder. This edition never installs an update or registers itself for startup.

## AI chat

Use a test account and a screen without personal data. Messages and requested screenshots go to the selected AI provider.

- Open the sparkles button without connecting a phone. Select an installed provider and model. Change Effort and, if available, Fast. Quit before sending a message. Reopen chat and check both settings. Fast can cost extra.
- Switch models and switch back. Start a new chat, then reopen an older chat. New chats use the last choices for the provider. Existing chats keep their own options.
- During a share, allow screen access only. Open another chat with the same provider. Check that the access button still shows screen only. Change providers and check that access turns off. Returning to the previous provider must leave it off.
- Allow control on a test screen. Start a new chat, then stop sharing and reconnect. The chat must have no access until you allow it again.

## Review steps

Use a screen without private information. None of these checks need a password, payment or message.

| Check | Action | Expected result |
| --- | --- | --- |
| Rediscovery | If a saved phone has no Wi-Fi reply, click **Find iPhone again**. | The app either offers another search or enables the available connection. It waits for a click before sharing. |
| Saved address | Select the paired iPhone. In **⋯ → Manage Wi-Fi → Find by IP address…**, verify its current local IPv4 address. Press `F5` without USB. | A responding phone shows its current address and enables **Use Wi-Fi**. Saving or refreshing never starts sharing. |
| Address change | Reopen **Find by IP address…** and click **Cancel**. | The address stays saved for this phone alone. Clearing the field and choosing **Delete address** removes it and keeps automatic discovery on. |
| Device | Verify the name and connection type. | Only the selected iPhone connects. |
| Language | Choose **⋯ → Language / 언어**. Try both languages, then reopen the app. | The choice persists. Sidebar tooltips and the tray menu follow the language. Windows default selects Korean on Korean Windows and English elsewhere. Your input language stays the same. |
| Sidebar | Hide the sidebar using the button at its base in the picker. Connect, reopen it from the right end of the bottom bar and stop sharing. | The window keeps its size and position. Screenshot and Stop sharing appear only while sharing. |
| Sidebar preference | Hide the sidebar, quit the app and reopen it. Connect in View only. | The sidebar stays hidden. Only Show sidebar appears in the bottom bar. |
| View only | Check **View only** before connecting. Click a digit in Calculator and type another digit. | The title says **View only** and the number stays unchanged. The bottom controls, volume buttons and padlock are hidden. Screenshot and Stop sharing remain available. |
| Control | Stop sharing, clear the checkbox and reconnect. Click `2 + 3 =` in Calculator. | The result is `5`. |
| First tap after a pause | Clear Calculator, wait two seconds and click 7. Wait 30 seconds without touching the phone, then click 3. | The session stays open. On a healthy connection the display reads 7, then 73. |
| Switch apps | Press `Ctrl + ↑` and choose an app. Click the bell twice. | Notification Center opens and closes on the unlocked phone. The next tap works. |
| Keyboard | Open the city search under Clock → World Clock → +. Type `서울` and pause without pressing Space. Clear it, then type `Seoul`. | Each word appears once. The preview covers the bottom of the phone image while typing. The image keeps its size and position as the preview opens and closes. |
| Draft editor | Click the keyboard button, type a short draft and press `Esc`. | The editor floats over the same area. Pressing `Esc` keeps the draft on the PC and leaves the phone image in place. |
| Copy from iPhone | In control mode, enable **⋯ → Input settings → Auto-copy from iPhone**. Copy a sample phrase on the phone and paste into Notepad. Minimize, then copy a different phrase on the phone. Restore and reconnect. | Only the first phrase reaches Windows. The setting persists for this phone. After you turn it off, new iPhone copies leave the Windows clipboard alone. |
| Clipboard | Copy a sample word on the PC and press `Ctrl + V` in search. Cancel the search. | The word appears once and stays on the iPhone clipboard. |
| Picture | Scroll through the World Clock city list. Stop, read the smaller labels, resize the window and try again. | Check moving edges and stationary text separately. Note any lingering blur, halos, stutter or mismatch between the image and taps. |
| [Local commands](COMMANDS.md) | Request status, compare codes and approve screen only. Try a second client. | No image before approval or from the second client. Screen-only access returns no `view` and rejects input. |
| Control | Turn off access, pair again and approve control. Leave the app open and have local Codex check a sum in Calculator while you type on the PC. | The sum appears on the phone. Windows keeps the same focus and pointer. Check the permission and recent activity in the title bar. |
| Expiry | Request only status and images for five minutes. Check access again. Reapprove, then lock and unlock Windows. | Images and input stop after five minutes. A Windows lock ends the share. Local commands are off when you reconnect. |
| Revoke | Turn the switch off, check status and reconnect without enabling it. | Both checks report `access: false`. An earlier view cannot send input. |
| Minimize | Enable auto-reconnect and approve a local tool. Minimize for 15 seconds, then restore from the taskbar. | Sharing ends, the tool loses access and the device picker returns. There is no reconnect or delayed input. |
| Close to tray | Start a new share. Click **×**, then click the tray icon. Repeat with `Alt + F4` and **Open** in the tray menu. | Sharing stops each time. The tray icon stays available and the picker returns without sharing. If the tray is unavailable, closing quits the app. |
| Relaunch and quit | Close to the tray and launch iPhoneDesk again. Choose **Quit** in the tray menu. Repeat using **⋯ → Quit**. | Relaunch restores the existing window. Quitting finishes pending saves and removes the tray icon. |
| Stop | Click the monitor with an **×** in the sidebar. Repeat with **⋯ → Stop sharing**. Select the same phone and click **Check sharing**. | The picker returns. If no one else is sharing, there should be no active sessions. |

To test both paths, connect over USB and then stop sharing. For a registered Wi-Fi device, unplug the cable, refresh with `F5` and choose the same phone. Registration is optional for USB users.

## Controls, recording and reconnection

Use a test screen without personal data. Keep recording and buffering off when checking calls.

| Try this | Check |
| --- | --- |
| Open the menu with `F6`. Try `F7` and `F8` at normal window size. | Window size changes. Right-click inside the phone still goes back. **iPhone buttons** is hidden in View only. |
| Resize the window to its minimum size, then rotate. Click the camera in the right sidebar. | Buttons keep their spacing without covering the phone. A full-resolution PNG appears in Pictures under `iPhoneDesk`. |
| Click the circle below the camera, then click the square to stop. | The saved MP4 contains only the iPhone screen, with no audio or desktop chat panel. |
| Set a low volume. Click **+** and **−** once, then briefly hold each speaker button. | Each click changes iPhone volume by one step. Holding repeats until release. |
| Briefly hold the padlock below the volume buttons, then release. | The iPhone locks once. Unlock it on the device itself. |
| On a Face ID phone, wake the screen while sharing. Press `Ctrl + H` before authenticating, then again after the padlock opens. | The first press leaves the Lock Screen in place. Only the second press dismisses it. If the app cannot confirm the phone is unlocked, it shows a message and sends no input. |
| Start recording and buffering. Minimize, then restore. Repeat with **×**. | The recording is saved, the unsaved replay is cleared and neither restarts on reconnect. |
| Under **Recording and screenshots**, save a PNG at two window sizes. Start recording, rotate, then stop. Repeat with a disconnect and on quit. | PNG dimensions follow the phone. A red **REC** is visible during recording. Each silent MP4 plays through the end, including rotation. |
| Enable diagnostics and buffering. Scroll and move a test item. After 35 seconds, press `F9`. | **Saved files** opens a clip of at most 30 seconds. In the optional ZIP, `ms` in `timeline.jsonl` corresponds to playback time in `screen.mp4`. Review both files privately. |
| Turn off buffering or lock the iPhone and unlock it again. | The unsaved buffer is gone. `F9` cannot save old frames. Delete test files you no longer need. |
| Play ordinary media, toggle **Play iPhone audio**, then stop playback. | Check sound and sync on USB and Wi-Fi. An unavailable output leaves video and input working. |
| Enable auto-reconnect in **Connection settings**, then briefly interrupt USB or Wi-Fi. Repeat in View only and with **Cancel**. | Only the same phone and transport can return. Verify View only, discarded inputs and revoked local commands. Nothing reconnects after cancel. |
| With a consenting test partner, check live video during a call, then after hanging up. Try optional stills separately. | Note live video, temporary pictures or no image separately. While paused, input stays blocked. Verify whether full video and normal detail return and how long that takes. |

## If something goes wrong

- When video stalls, the app blocks delayed input. Check the screen before trying the action again. After a disconnect, reconnect manually.
- For lost clicks across apps, press `F5` in control mode. If only one app ignores remote input, use that app on the phone.
- If shutdown could not be confirmed, check Device Hub on the phone. The app skips a server-wide stop when it cannot distinguish other sessions. Recheck with **Check sharing**.
- **Remove from Wi-Fi list** stops this app from looking for the selected phone wirelessly. Revoke the PC pairing on the iPhone separately.
- For a launch failure, rerun the installer or use `Check.cmd` in a portable folder. It checks the files, packages, HEVC decoder and Qt UI offline. You still need a real iPhone to test touch and network behavior.

When reporting a problem, include the connection type, mode, last action and observed result. Omit names, addresses, identifiers, screenshots and clipboard contents.
