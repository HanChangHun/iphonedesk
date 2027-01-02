# Using iPhoneDesk

[Start here](../README.md) · [한국어](USAGE.ko.md) · [Troubleshooting](#troubleshooting)

For installation and your first connection, see [Get started](../README.md#get-started).

You can make the window as narrow as 260 pixels. iPhoneDesk saves its position and size when you move or resize it. If the previous monitor is disconnected, the window reopens on an available display.

Choose **⋯ → Settings** or press `Ctrl+,` (comma). You can leave the settings window open while you use your iPhone. To change the menu language, choose **Language / 언어** on the **General** tab. Choose **Release notes** on the **General** tab to view changes by release and choose whether the window appears automatically after updates. The **Input** tab appears only when you can control the iPhone.

In **Settings → Bottom bar**, choose up to five buttons from left to right. Use the arrows to reorder them or choose **Hidden** to leave a button out. Choosing a button already on the bar swaps the two positions. Changes apply immediately and persist after you restart the app. Select **Restore default layout** to start over.

## Mouse and keyboard

| Action | How |
| --- | --- |
| Tap, long press, drag | Left button |
| Scroll, zoom | Wheel, `Ctrl` + wheel |
| Back | Right click |
| Home | Click the wheel or press `Ctrl + H` |
| Wake a sleeping iPhone during sharing | Click the shared screen, click the sun in the right sidebar or press `Ctrl + Shift + H` |
| App switcher | `Ctrl + ↑` |
| Control Center | Second button from the left on the bottom bar by default |
| Notification Center | `Ctrl + ↓` |
| Write a long message, then enter it all at once | `Ctrl + K` |
| Paste text or an image from the PC | `Ctrl + V` |
| Rotate, full screen | `Ctrl + R`, `F11` |
| Shrink or enlarge the window | `F7`, `F8` |
| Screenshot, recording, volume, lock, stop sharing | Right sidebar |
| Pause sharing to use the iPhone's camera or mic | `Ctrl + Shift + C` |

Open **⋯ → Input and control** to compose or paste text and use the iPhone buttons. To see all shortcuts, press `F1` or choose **Help and shortcuts** on the **General** tab in Settings.

To type, click a text field on the iPhone and use your PC keyboard. The text goes in when you pause. **Pressing `Enter` after that can send the message.**

To use the iPhone’s hardware keyboard layout, turn off **⋯ → Settings → Input → Use PC keyboard**. The app remembers your choice when you reopen it.

**Closing the window with × ends sharing.** So does locking Windows. To bring back a closed window, click the icon in the system tray. Minimizing the window keeps sharing, recording and AI tasks going. If you detach the AI chat, you can keep giving it tasks while the main window is minimized.

To watch without controlling the phone, check **View only** before you connect.

## Camera and microphone

On iOS 27.2 or later, opening the camera on the iPhone pauses sharing and shows **Camera or mic in use**. Sharing comes back by itself when you close the camera. If you connect while the camera or mic is in use, iPhoneDesk waits until it's free.

For apps that use only the microphone, such as Voice Memos, or to pause ahead of time, do it yourself.

1. Choose **⋯ → Use camera or mic** or press `Ctrl + Shift + C`.
2. When **Screen sharing paused** appears, use the camera or mic on the iPhone.
3. If you used the camera, sharing comes back by itself after you close it. If it doesn't, or you used only the mic, click **Reconnect**.

Pausing also ends AI and local tool access. The connection type and **View only** stay the same. Sharing won't come back by itself after 30 minutes, or once you close the window or lock Windows. Click **Reconnect** after that.

You can add a **Use camera or mic** button under **Settings → Bottom bar**.

## Lock Screen

When a connected iPhone goes to sleep, a **sun button** replaces the lock in the sidebar. Click the shared screen or the sun to wake it. The first click never taps anything on the phone. If the lock icon stays visible, press `Ctrl + Shift + H` to check the display state again and wake a sleeping screen. Wake the iPhone directly if it stops reporting its display state or disconnects.

- While locked, scroll down for older notifications. Hold `Shift` and scroll up to open the widget view or down to go back. Your iPhone’s Lock Screen settings determine which views you can access.
- Use the left mouse button to click or drag widgets and notifications while locked. Use the **+** and **−** speaker buttons in the sidebar to adjust the volume, or click the lock to turn off the display.
- Click Home or press `Ctrl + H` to swipe up once from the bottom edge. If you've already authenticated, the Lock Screen closes. If prompted, use Face ID or your passcode.
- Keyboard input, paste, the AI's iPhone access and local commands require the Home Screen or an app.

### Unlock with passcode

While the iPhone is asleep or locked, click **Unlock** below the shared screen and type the passcode. In a wide window the button says **Unlock with passcode**. If you hid all bottom buttons, click the open padlock in the sidebar. iPhoneDesk wakes the iPhone, enters the passcode and closes the box when it unlocks.

- Once allowed, the box also opens when you drag up from the bottom of the shared screen or press `Ctrl + H`. You can also just start typing on the Lock Screen.
- With a very dark wallpaper the box doesn't open after a swipe. Click the **Unlock** button.
- After a failed try, the display turns off and on once first.
- The first time, you're asked to allow this for that iPhone. Turn it off under **⋯ → Settings → Input → Unlock with passcode** while sharing.
- Each time you click **Unlock** in the box, the passcode is entered once. After three failed tries in a row, unlock the iPhone on the device itself.
- The passcode can have up to 64 English letters, digits and symbols. If the iPhone uses a different hardware keyboard layout, letters and symbols may come out wrong.
- It isn't available in **View only**.

## Clipboard

While you share, text and images you copy on the iPhone go straight to the PC. Paste them there with `Ctrl + V`. **Verification codes and other sensitive text come across too. If you don't want that, turn off Auto-copy from iPhone under ⋯ → Settings → Input while you share.** The setting is saved for each iPhone. If something can't be copied, the app tells you why.

Auto-copy pauses when AI chat or a local tool controls the iPhone. It resumes three seconds after the AI finishes its task, or after 60 seconds without AI input even if the task is still running. For local tools, it resumes 15 seconds after the last input. Only items copied after it resumes reach your PC.

Text you type on the PC also passes briefly through the iPhone clipboard. You can move up to 512 KiB of text or an image of 8 MiB and 25 megapixels at a time.

If iPhoneDesk warns about clipboard protection, copy harmless plain text on the iPhone and try typing again. The app stops typing when it can't preserve an item's privacy settings.

## Recording and diagnostics

Choose **⋯ → Screenshot** or click the camera button in the sidebar to save a full-resolution PNG. To also copy the image to the Windows clipboard, turn on **⋯ → Settings → Screenshots and recording → Copy screenshots to clipboard**. This option is off by default. The app remembers your choice when you reopen it.

Choose **⋯ → Start screen recording** or click the round button below the camera to record without sound. To finish, choose **⋯ → Stop and save recording** or click the button again. Recording also stops if the iPhone locks or Notification Center opens.

Choose **⋯ → Settings → Screenshots and recording → Change save folder…** to set one folder for screenshots and recordings. A recording already in progress stays in its original folder. **Restore default folders** puts screenshots in `Pictures\iPhoneDesk` and videos in `Videos\iPhoneDesk`.

While sharing, open **⋯ → Settings → Screenshots and recording** to show touches and FPS in the video or save a diagnostic ZIP alongside it. Choose these options before you start recording.

**Videos and diagnostic ZIPs show everything on the screen.** Check them for private information before you send them to anyone.

## AI chat

First install Codex CLI or Claude Code on your PC and sign in with `codex login` or `claude auth login`.

1. Click the sparkles in the sidebar and choose **Codex** or **Claude Code**.
2. Connect your iPhone, click **iPhone access off** below the message box and choose **Allow screen only**, **Allow screen and control** or **Allow full access**.
3. Send a task, such as "Use Calculator to add 2 and 3."

The line below the last message shows what the AI is doing and for how long. The AI also names each chat. To rename one, select it under **Chats** and press `F2`. The AI never replaces a name you chose. Click the copy button below a message to copy all of it. Links in replies open in your default browser.

The current task and its queue keep running when you fold the chat. The chat opens again if something needs your approval, and iPhoneDesk tells you when the task ends. To stop it, click **Stop task** in the chat.

The AI may tap things without asking first, and text shown on the iPhone screen — including incoming messages, notification banners and pop-ups — can trick it into doing something you didn't ask for. Turn on **Focus** mode on your iPhone before giving AI control so incoming notification banners stay hidden. Choose **Allow screen only** when that's enough. **Fast** may cost extra.

With **Allow screen and control**, iPhoneDesk asks before AI chat enters text or presses Return. Scroll to the end of long text to enable approval. After typing, each tap or swipe in that task also needs approval. So does any downward swipe from the top edge, which can open Notification Center or Control Center. Check the destination and content. The task stops if you decline, the screen changes or the request expires (up to 35 seconds).

To stop being asked about the same kind of action, click **Allow … in this chat** in the prompt. Opening another chat or choosing **Allow screen and control** again resets this.

**Allow full access** never asks. If the AI makes a mistake, a message could be sent right away.

The AI can also send messages, delete items, pay or enter passwords when you ask it to. **Passwords and payment details you type in a chat are sent to the AI provider and stay in the chat history on this PC.**

iPhoneDesk remembers your last choice on this PC for each iPhone and AI provider. Access ends when you stop the task or the AI goes five minutes without using the iPhone screen, the PC folder or web search. That also stops the task. Sending a message or clicking **Resume** applies your saved choice again, even after you reopen the app or reconnect the same iPhone. Choose **iPhone access off** to stop granting access.

See the signed-in account, plan and default model under **⋯ → Settings → AI**. Checking them sends no message and uses no AI quota.

### Repeat taps on one button

If the button stays in place and a counter or result changes after each tap, try “Tap the bottom ‘Collect’ button 20 times, one second apart.” With **Allow screen and control**, check the yellow circle, interval and count, then click **Start tapping**. **Allow full access** starts immediately.

iPhoneDesk checks the screen on your PC after every tap, including the last one. Plain repeats make no additional AI calls during the batch. Each batch runs for up to two minutes and accepts 2–100 taps. The minimum interval defaults to 0.5 seconds. You can specify 0.35–5 seconds. Screen transitions can take longer.

Tapping stops if the button disappears or the screen stops responding. You can take over in iPhoneDesk or click **Stop task** at any time. The progress counter shows taps sent. Similar buttons can look identical, so avoid using this for payments or deletions.

#### Check numbers or status while tapping

Below the message box, open **Model name → Secondary model for repeat taps**. Choose **Select automatically** or another model from the same provider. The default is **Off**. Automatic selection uses GPT-6-Luna when Codex lists it and your main model is GPT-6.3-Astra. Plain repeats still run locally.

- “Tap Collect 8 times. Record the score every 2 taps and report all four scores at the end.” The app sends the cropped numbers together in one request at the end.
- “Tap up to 20 times. Check gold every 5 taps and stop at 7,000 or more.” The app reads a single integer at each checkpoint and after the final tap. You can pass the target between checks.
- “Tap up to 5 times. Check the result after each tap and stop on an ad or reward.” Tapping stops on a different state or an unreadable result.

The main model sees the initial screen. Even with **Allow full access**, check the yellow circle, cyan rectangle and model name before each monitored batch. The secondary model only sees images from the rectangle. It can't change the tap location or open files. The rectangle can cover up to a quarter of the screen, with up to six checks per request. These readings count toward AI usage. Decline if the rectangle contains private information. Readings can be wrong, so verify important results yourself.

### Attach files

Click the paper clip below the message box, drop files on the chat or paste them with `Ctrl + V`. You don't need a connected iPhone.

- You can attach pictures (including HEIC), PDF, Word, Excel, PowerPoint, Hangul (HWP, HWPX) and text files. The old Excel format, `.xls`, isn't supported.
- Attach up to 5 files at a time, each up to 50 MB. Documents can total 100,000 characters per message.
- Only the text of a document is sent. To show a figure or a scanned page, attach it as a picture.
- Large pictures are made smaller, and details such as where a picture was taken are removed before sending.

Attachments go to the AI provider. The chat history on this PC keeps only their names. Text in a document could trick the AI, so turn off iPhone control before you attach a file you don't trust.

### Send messages during a task

You can send messages while the AI is working. Choose how they're sent with the arrow or lines button that appears below the message box during a task, or under **⋯ → Settings → AI**.

- **Send now** adds the message to the current task. Use it to change direction or add something you left out. Claude Code reads it after its current action or reply.
- **Add to queue** sends messages one at a time, in order, as each task ends.

Press `Ctrl + Enter` to use the other way for one message. Click the pencil to move a waiting message back to the message box. If you stop the task or it fails, any messages the AI hasn't read go back there too.

### Change the model or AI

You can pick another model or **Effort** even during a task. It applies from the next task, and switching doesn't make the AI forget the chat.

When you switch between Codex and Claude Code, choose **Continue** or **New chat**. If you continue, your next message also sends this chat's recent messages and replies to the new AI provider. Each AI needs its own access to your iPhone and PC folder.

### Continue a chat after restarting

When you send a message in an existing chat, iPhoneDesk sends the AI recent messages and replies saved on this PC. In long chats it also looks for the opening request, decisions and older exchanges related to your question. Naming the topic, as in “What train time did we pick?”, helps it find the right exchange. Some details can be missed.

iPhoneDesk selects excerpts on your PC without a separate AI call. The text sent counts toward input tokens. Each AI session can restore up to 24,000 characters of chat text, including up to 2,400 from older exchanges. **New chat** starts without the previous transcript. [Memories](#memory-and-response-style) apply separately.

Folding the chat, stopping a task, opening another chat, changing **Fast** or the AI, or losing iPhone access can also start a fresh AI session. Ask the AI to check the iPhone screen or PC files again if needed. Only attachment names are kept, so attach the files again if needed.

### PC folder

The AI can read and update notes on your PC, such as an Obsidian vault, while it works with your iPhone. Click the folder button below the message box, choose **Allow reading only** or **Allow reading and writing** and select a folder. This is off by default. Once on, it stays on in new chats and after you reopen the app until you choose **PC folder access off**. iPhoneDesk remembers your choice for each AI provider.

- The AI can read text files such as `.md`, `.txt`, `.csv` and `.json`. It can write only `.md`, `.txt`, `.csv` and `.tsv`. It can't read Word, Hangul and PDF files here, so [attach them to a message](#attach-files).
- It can't delete or move files, but it can change or erase everything in them. There is no undo, so back up important notes first.
- Inside the folder, hidden files, folders that start with a dot such as `.obsidian`, and Windows and app settings folders are off limits. The AI can't change notes with content that could run, such as Templater commands.

**With writing allowed, the AI doesn't ask before each save.** What it reads goes to the AI provider. Text on the iPhone screen could trick the AI into changing your notes or, with iPhone control allowed, sending file contents in a message. Choose only the folder you need and turn access off when you're done.

### Web search

The AI can look up things it doesn't know, such as the weather or recent news. Turn on **Web search** under **⋯ → Settings → AI**. It's off by default. Once on, it doesn't ask before each search.

- A search usually takes 20 to 40 seconds and uses more of your AI quota.
- A separate AI process does the search. It receives only the query and today's date, and can't see the chat, the iPhone screen or the PC folder you allowed. If you have a global `AGENTS.md` for Codex, Codex reads that too. It may not be able to open a web address from your message.

The AI is told to keep private details out of queries, but something from the screen or a note can still end up in one. Your AI provider handles the query and the results. Results can be wrong, so check the sources for anything important.

Text on a web page could also trick the AI into doing something wrong on the iPhone or changing a note. Take extra care if you also use **Allow full access** or **Allow reading and writing** for a folder.

### Memory and response style

Click the bookmark at the top of the chat to open **Memory**. In **Personalization**, choose what to be called, polite Korean, concise answers and whether to avoid emoji. Your name and style apply to both Codex and Claude Code even when memory is off.

**Save automatically from chats** is on by default. iPhoneDesk looks for preferences and recent changes in new messages you send. It does this on your PC and skips old conversations and screen contents. Temporary memories such as a recent move expire after 30 days. Turn off **Use memories** to stop both automatic saving and sending memories.

The provider you choose receives your messages, attachments, approved screens and anything the AI reads in your PC folder. iPhoneDesk sends up to four relevant memories per request, totaling at most 600 characters. Sharing memories between providers is off by default.

Search or edit entries under **Saved memories**. Click the trash icon to delete one or **Delete all** to clear the selected provider’s memories. This leaves your chats and previously sent data intact. Chats, memories and your preferred name are stored unencrypted in `%LOCALAPPDATA%\iPhoneDesk\chat`. To erase them all, quit the app and delete that folder.

## Wi-Fi

Once you've [paired an iPhone over USB](../README.md#wi-fi), select it and click **Use Wi-Fi**. It has to be on the same network as the PC. If you see **No Wi-Fi reply**, unlock the iPhone and press `F5`.

**When upgrading from a version before 3.0, pair each Wi-Fi device again.** iPhoneDesk uses an app-specific key to verify the paired iPhone on each connection. If the device shows **Check pairing**, connect it over USB and click **Pair again**. Changing the IP address alone won't pair the phone.

The menus below appear after you choose **⋯ → Stop sharing**.

### Find a paired phone by IP address

Use this if you keep getting **No Wi-Fi reply**. Find the IP address on the iPhone under **Settings → Wi-Fi → ⓘ**, then enter it on the PC under **⋯ → Manage Wi-Fi → Find by IP address…**.

### Remove a phone

Choose **⋯ → Manage Wi-Fi → Remove from Wi-Fi list**. This deletes that iPhone's Wi-Fi key, name and address from iPhoneDesk. **The PC is still paired on the iPhone.** USB access and pairings in other tools stay intact.

To unpair it, open **Settings → Privacy & Security → Safety Check → Manage Sharing & Access** on the iPhone. Continue to the Developer Mode screen, tap the info button next to the PC and unpair it.

## Troubleshooting

| What you see | What to try |
| --- | --- |
| The iPhone doesn't show up. | Unlock it and press `F5`. Over USB, check that you're using a data cable and that Apple Devices sees the phone. |
| Wi-Fi won't connect. | Guest networks and some company networks block devices from reaching each other. Use USB there. |
| The first connection gets stuck. | End other screen sharing and check your internet connection. |
| The app can't confirm that the last session ended. | Select the same iPhone and click **Check sharing**. |
| Clicks do nothing. | If **View only** is on, clear the checkbox and reconnect. If the unlocked screen repeatedly ignores clicks, iPhoneDesk reconnects touch and keyboard automatically. It never repeats a click. If needed, press `F5`. Some apps don't accept input from the PC. |
| Text doesn't go in. | Close Notification Center. If that doesn't help, copy some plain text on the iPhone and try again. |
| The screen is black or shows the Lock Screen. | Press `Ctrl + Shift + H` to wake a sleeping display. On the [Lock Screen](#lock-screen), click **Unlock with passcode**, or press `Ctrl + H` to swipe up and use Face ID. |
| The camera or microphone won't work. | Press `Ctrl + Shift + C` to [pause sharing](#camera-and-microphone). |
| An AI tool is missing from the list. | Choose **Rescan installed AI tools** in the menu at the top of the chat. |

If you're still stuck, open **⋯ → Settings → Connection settings → Connection report** before you quit the app and look up the [diagnostic codes](CONNECTION_STATS.md#diagnostic-codes). Paste only the parts you need into an [issue](https://github.com/HanChangHun/iphonedesk/issues/new/choose).

### Developer Mode

Turn it on under **Settings → Privacy & Security → Developer Mode** on the iPhone. It weakens some security protections, so read [Apple's guide](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) first.

If the switch isn't there, connect only your own iPhone over USB, [trust the PC](../README.md#get-started) and run this in PowerShell. It's for the installed app and only makes the switch appear.

```powershell
$homeDir = Join-Path $env:LOCALAPPDATA 'Programs\iPhoneDesk'
if (-not (Test-Path -LiteralPath "$homeDir\current.txt" -PathType Leaf)) {
    $homeDir = Join-Path $env:LOCALAPPDATA 'Programs\iPhone Desk'
}
$version = (Get-Content -LiteralPath "$homeDir\current.txt" -Raw).Trim()
& "$homeDir\versions\$version\runtime\python.exe" -I -B -X utf8 -m pymobiledevice3 amfi reveal-developer-mode
```

### Device Hub

To check that sharing ended, select the iPhone in the app and click **Check sharing**.

To see recent sessions on the iPhone, open the same screen as for [unpairing](#remove-a-phone), tap the info button next to the PC and choose **Recent Sessions**. The PC may be listed as a Mac (`Mac15,9`). To check that a session was yours, compare its time with **Last session on this PC** in the device picker. The app shows that time until you quit.

## Windows startup and updates

To open the installed app when you sign in, turn on **⋯ → Settings → General → Start with Windows**. The portable app doesn't have this setting.

The installed app looks for a new version about every six hours. To check manually, choose **⋯ → Settings → General → Updates → Check now**. When there's a new version, click **Install & restart**. In v1.2.0 and earlier, choose **⋯ → Updates → Check now**, wait until the update is ready and quit the app to install it.

To try new features before they are released, turn on **⋯ → Settings → General → Updates → Get preview versions**. Previews may have unknown problems.

In the portable app, choose **⋯ → Settings → General → Updates → Check now**. The app enables **View on GitHub** only when the new release's signed record matches the ZIP size and hash on GitHub. Download the ZIP yourself, [verify it](SECURITY.md#verify-the-first-download) and extract it to a new folder. Quit the old app with **⋯ → Quit**, then run the new one. It keeps your settings.

**If you reach GitHub’s request limit**, click **Check now** after the time shown in the app (your PC’s local time). The app waits until then to send another update request. If no time is shown, try again in a little while. To update right away, download the installer or portable ZIP from the [official GitHub release page](https://github.com/HanChangHun/iphonedesk/releases/latest) and [verify it](SECURITY.md#verify-the-first-download).

## Uninstall and revoke access

1. [Unpair the PC on the iPhone](#remove-a-phone).
2. Turn off **⋯ → Settings → General → Start with Windows** and choose **⋯ → Quit**.
3. Delete `%LOCALAPPDATA%\Programs\iPhoneDesk` and the Start menu shortcut. If you've used the app since 1.x, the folder may be called `iPhone Desk`.
4. To remove your settings too, delete `%LOCALAPPDATA%\iPhoneDesk`. **This also deletes your Wi-Fi keys, AI chats and any captures saved there.**
5. Wi-Fi pairing keys from versions before 3.0 and Apple's developer image are in `%USERPROFILE%\.pymobiledevice3`. Delete that folder too unless another tool uses pymobiledevice3.

For the portable app, choose **⋯ → Quit** and delete the extracted folder instead of steps 2 and 3.

If you registered iPhoneDesk in Codex, run `codex mcp remove iphonedesk` too.

## Privacy

When you can, stop sharing and enter passwords or pay on the iPhone itself. A passcode typed for [Unlock with passcode](#unlock-with-passcode) goes only to the iPhone and isn't stored or logged. AI chat and local commands can't use or see it.

The `%LOCALAPPDATA%\iPhoneDesk` folder holds iPhone names, IP addresses, AI chats and Wi-Fi keys protected by your Windows account. Keys from older versions may remain in `%USERPROFILE%\.pymobiledevice3`. Don't share either folder with anyone. If you run from source, keep the `wifi-*.dpapi` files in the project folder private too.

[Usage statistics](CONNECTION_STATS.md) are sent only if you agree. Once a day, the app sends its version and whether you used it on three or more of the last seven days. You can turn this off under **⋯ → Settings → Connection settings → Share usage statistics**.
