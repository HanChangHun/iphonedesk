# iPhoneDesk review

[한국어](REVIEW.ko.md) · [Download](https://github.com/HanChangHun/iphonedesk/releases)

A hands-on checklist for the installed and portable builds. Only one copy runs at a time, so quit the one you're using first.

## Before you start

| Build | How to run it |
| --- | --- |
| Installed | Run setup and click **Install**. |
| Portable | [Verify the ZIP](SECURITY.md#verify-the-first-download), extract it into a new folder and run `iPhoneDesk.exe`. |
| Source | With 64-bit Python 3.13, run `app\Setup.cmd`, then `app\iPhoneDesk.cmd`. |

Press `F1` to see the version. Use a test account and screens without personal information. Only the **Unlock with passcode** checks need the iPhone's passcode. Use a test iPhone or a temporary passcode if you can. No check needs a payment.

## Startup and updates

| Do this | Expected result |
| --- | --- |
| Open the app with no iPhone connected. Close and reopen the window while it searches. | The device picker appears first and the search finishes. |
| Turn **⋯ → Settings → General → Start with Windows** on, then off. (Installed) | It's off by default. Turning it off removes the shortcut from the Startup folder. Opening the app at sign-in never starts sharing. |
| Turn on **Automatically check for updates** and leave the app in the tray. Dismiss any banner. (Installed) | Checks run about every six hours, with a retry after about 15 minutes for ordinary errors. A dismissed banner returns only when you click **Check now**. |
| With an update available, quit and reopen the app, then click **Check now** and **Install & restart**. (Installed) | Quitting alone doesn't install it. **Install & restart** installs the update and reopens the app on the new version. |
| Choose **⋯ → Settings → General → Updates → Check now**. (Portable) | Only an update with a matching signed ZIP record enables **View on GitHub**. The app never downloads the ZIP automatically. |
| In an offline test, simulate GitHub rate-limit responses with and without a retry time. | The app shows the retry time in the PC’s local time. Clicking **Check now** before then sends no new request. If GitHub supplies no time, the app suggests trying again later. |

## AI chat

| Do this | Expected result |
| --- | --- |
| Make the window as wide as the desktop and open AI chat. Detach the chat, dock it again and shrink the window to 576×442. | Chat opens beside the iPhone screen. Long messages wrap, and the input field and close button stay visible. |
| Without an iPhone, pick a model, Effort and Fast, then restart the app. Start a new chat, then open one you've sent a message in. | Your choices are still there. New chats use your last settings, and earlier chats keep their own. |
| Allow screen only and open another chat. Switch providers and phones separately, then switch back. | The menu shows your last choice for each iPhone and provider. New combinations start with access off. |
| Allow control and wait five minutes. Restart the app, reconnect the same phone and send a message. | Control resumes when you send the message without another confirmation. |
| Select **iPhone access off**, reconnect and ask about the screen. | The AI cannot see the screen. The access menu has only four choices. |
| Choose **Allow screen and control**, ask for text in an empty note and decline. Ask again and approve. | Only the approved text appears. Return and any touches that follow need their own approval. |
| Go to the Home Screen on the iPhone while reviewing text. Request another entry and let the countdown expire. | Both prompts close without typing. The chat explains why the task stopped. |
| Click **Allow typing in this chat** in the typing prompt and ask for more text. Repeat in a new chat. | The same chat types without asking again but still asks before Return. The new chat asks before typing. |
| Choose **Allow full access** and ask for two lines in an empty note. | You confirm access only the first time. Typing, Return and taps go through without a prompt. |
| In both Codex and Claude Code, start a task that takes several steps. Correct it partway with **Send now**, then send a follow-up with `Ctrl + Enter`. | The correction changes the current task. The follow-up starts when that task ends. |
| Have the AI look at an iPhone screen and tell you one thing on it. During the next task, change the model and Effort, then ask about something else on that screen without looking again. | The current task ends normally. The next one uses the new settings and answers without another look. |
| In a chat with messages, switch to the other AI and click **Continue**. Repeat with **New chat**. | After **Continue**, the same chat stays open and the new AI knows the earlier replies. iPhone access follows the choice saved for the new AI. A new chat has none of the earlier content. |
| Start a new chat with a long first message and a task that needs several looks and taps. | The line below the last message shows states such as **Thinking…** and **Tapping…** with the elapsed time, then disappears when the task ends. The chat gets a short name. |
| Start a task and fold the chat. Wait for it to end and open the chat. Then start a task that types text with **Allow screen and control** and fold the chat again. | The task continues while folded and a notice appears when it ends. In the second task, the chat opens again with the approval prompt. |
| Open **⋯ → Settings → AI**. Sign out of one CLI and click **Check again**. | The account, plan and default model match what each CLI shows. The signed-out one tells you how to sign in. |
| Send two messages and stop the task before the AI reads them. | Both return to the message box, and the AI does nothing more. |
| Drop a PDF, a Word file and a Hangul (HWP) file from File Explorer on the chat. Paste a screenshot and a HEIC photo taken on the iPhone with `Ctrl + V`. Remove one and ask what's in the rest. Try both Codex and Claude Code. | The files appear above the message box, and the AI knows what is in the ones you kept. After you reopen the chat, only the names remain. |
| Ask for a reply with a heading, a list, a table and a link, then click the link. | The reply is formatted and the link opens in the default browser. Nothing is cut off in a narrow window. |
| Choose **Allow reading and writing** for a test folder and ask for a new note about what's on the iPhone screen. Switch to **Allow reading only** and ask for a change. | The first request creates the note and shows a saved message. After the switch, the AI can read the note but not change it. |
| Ask the AI to look up today's weather on the web. Turn on **Web search** under **⋯ → Settings → AI** and ask again. Ask once more and click **Stop task** during the search. Try both Codex and Claude Code. | While it's off, the AI explains how to turn it on. Once on, it searches without asking and answers with links to its sources. Stopping also ends the search at once. |

## Connection and controls

If you use both USB and Wi-Fi, check each one.

| Do this | Expected result |
| --- | --- |
| Select an offline iPhone and click **Find iPhone again**. | Finding it doesn't start sharing. |
| In **Find by IP address…**, save the address of a registered iPhone. Unplug USB and press `F5`. | The IP address appears and you can click **Use Wi-Fi**. |
| Open the same menu and click **Cancel**. Open it again, clear the field and click **Delete address**. | Canceling keeps the address. Deleting removes only the address. |
| Turn off the iPhone screen, wait a minute and click **Use Wi-Fi**. If it fails, turn the screen on and click again. | After a failure the app doesn't search or connect by itself, and **Use Wi-Fi** is ready to click. It connects once the screen is on. |
| Pair again, connect over Wi-Fi twice, then remove the iPhone from the Wi-Fi list. | The same iPhone appears both times. Removing it deletes only that phone’s app-specific Wi-Fi key, name and address. |
| Install a new version, start it for the first time, then find a registered iPhone and connect over Wi-Fi. | No Windows firewall prompt appears. |
| Switch the menu language and reopen the app. | The choice sticks and also changes the sidebar tooltips and tray menu. |
| Hide the sidebar, restart the app and connect. Bring it back from the bottom bar. | It stays hidden after the restart. The window keeps its size and position. |
| Connect in **View only** and try a Calculator digit. | The number doesn't change. Screenshots, recording and Stop sharing still work. |
| Tap `AC` in Calculator on the iPhone. Turn off View only and reconnect. As soon as the screen appears, click `2` once without pressing `F5`, then click `+ 3 =`. | The first click enters a single `2`. The result is `5`. |
| Clear Calculator, press 7 after two seconds and 3 after another 30. | Sharing stays on and it shows 73. |
| Press `Ctrl + ↑` and pick an app, then click the bell twice. | The app opens. Notification Center opens and closes, and the next click works. |
| Leave the Home Screen still for about 5 seconds, then press its top left and drag down. Do it once slowly and once quickly. | Notification Center comes all the way down and opens, with no message about canceled input. |
| Type `서울` in the World Clock search field and wait. Clear it and type `Seoul`. | Each word goes in once and the iPhone picture stays put. |
| Click the keyboard button in the bottom bar, write something and press `Esc`. | Nothing reaches the iPhone. |
| Copy text on the iPhone and paste it on the PC. Try Messages, Safari, Notes and Photos. | Text and photos reach the PC with a notice. If something can't be copied, the notice says why. |
| Copy text on the iPhone, close the window with **×** and copy something else. Open the window again and reconnect. | Only the first text reaches the PC. |
| Turn off **⋯ → Settings → Input → Auto-copy from iPhone** and copy text. Reconnect and copy again. | Neither text reaches the PC. |
| With auto-copy on, turn the iPhone display off while sharing, then wake and unlock it and copy new text. | Auto-copy is still on and the new text reaches the PC. |
| Leave Input settings open and allow AI chat to control the iPhone. Copy different text before a task, while the AI opens an app, and five seconds after the task ends. | The setting shows **paused** only while the AI uses the iPhone. Only the first and third copies reach the PC. |
| Copy a word on the PC and paste it with `Ctrl + V`. | It goes in once. |
| Scroll the city list and stop. Resize the window and look again. | Note any blur, ghosting, stutter or misplaced clicks. |
| Start recording and an AI task, and minimize the window for a minute. Open it, then lock Windows. | Sharing, recording and the AI task continue while minimized, and the picture moves again at once. Locking Windows ends sharing. |
| Detach the AI chat and minimize only the main window. Ask the AI in the chat to control the iPhone, then open the main window again. | The chat stays on the screen and control continues. If something needs approval, the main window opens again. |
| Close the window with **×**, then open it again from the system tray. | Sharing and tool access end and the device picker appears. Nothing reconnects by itself. |
| Run the app again while it's in the tray, then choose **⋯ → Quit**. | The existing window opens. Quitting finishes saving files, then removes the tray icon. |
| Choose **⋯ → Stop sharing**, then click **Check sharing** for the same iPhone. | There are no active sessions. |

## Local commands

Follow the [local command guide](COMMANDS.md) for these.

| Do this | Expected result |
| --- | --- |
| Compare the digits and allow screen only. Try from another tool too. | The screen is blocked before approval and for the other tool. The approved tool gets no `view`, and its input is rejected. |
| Turn local commands off and approve again with control. Give Codex a sum to work out while you type on the PC. | Your active window and pointer stay where they are. |
| Request only status and screens for five minutes. | Screens and input are blocked after five minutes. |
| Approve again, then lock and unlock Windows. | Sharing ends, and access is still off when you reconnect. |
| Choose **⋯ → Turn off local commands · MCP** and check status. | It says `access: false`, and an earlier screen can't be used for input. |

## Recording and reconnection

| Do this | Expected result |
| --- | --- |
| Shrink the window to its minimum size, rotate the screen and take a screenshot. | The buttons don't cover the picture. The PNG is full resolution at any window size. |
| Rotate the screen while recording. End recordings by stopping, disconnecting and quitting. | **REC** shows while recording. Each MP4 plays to the end and shows only the iPhone screen. |
| Under **⋯ → Settings → Screenshots and recording**, turn on **Also save a diagnostic ZIP**. Hide the sidebar and choose **⋯ → Start screen recording**, then **⋯ → Stop and save recording**. | The MP4 and diagnostic ZIP are in the same folder. `ms` in the ZIP matches the position in the video. |
| Choose **⋯ → Screenshot** with **Copy screenshots to clipboard** off, then again with it on. | Both captures save a PNG. Only the second copies the image to the Windows clipboard. |
| Click and hold speaker **+** and **−** and the lock button. | Volume changes for as long as you hold. The iPhone locks only once. |
| On USB and Wi-Fi, turn the display off for 10 seconds while sharing. Double-click the shared screen. Repeat with two quick clicks on the sun and two quick presses of `Ctrl + Shift + H`. | Each test sends one wake request. No click reaches the Lock Screen. Normal input waits for new video. An awake display or a view-only session never gets a wake request. |
| Before Face ID recognizes you, click a widget and drag the notification list using the left mouse button. Try scrolling and `Shift + wheel` too. | You can interact with items that iOS allows while locked. Protected actions still require authentication on the iPhone. |
| Click and drag before and after authentication and again after relocking. Turn the display off during a drag. | The drag ends when the display turns off. Keyboard input, paste and local commands remain blocked on the Lock Screen. |
| Try both `Ctrl + H` and the Home button before and after Face ID recognizes you. | Each press swipes up once from the bottom edge. The iPhone requests authentication if needed. The Lock Screen closes only after authentication. |
| While sharing, lock the iPhone and unlock it with Face ID. Then let the display sleep, wake it and unlock again. Tap and drag right after each unlock. | Both times, the first tap and drag work right away without pressing `F5`. |
| Raise and lower the volume on the Lock Screen and in Notification Center. Double-click the lock on the Lock Screen. | The volume changes without dismissing the screen or showing a typing hint. The display stays off after the double-click. |
| Cover the front camera. On USB and Wi-Fi, click **Unlock with passcode** with the display off, then on the Lock Screen, then after opening the passcode screen with `Ctrl + H`, then after opening it on the iPhone and entering two digits there. Repeat with a dark wallpaper. | You're asked for permission only once. Each time, one entry unlocks the iPhone and the box closes. A display that is on stays on. Nothing is typed into an app or the Home Screen, and the picture and window keep their size. |
| Before and after allowing it, press `Ctrl + H` on the Lock Screen and wait. Also drag up from the bottom edge with the mouse and hold still for a moment before letting go. Then start typing the passcode with the display off and on the Lock Screen. Also press Space first. | Before, only a hint to click **Unlock with passcode** appears. After, the box opens and takes the first character too. With a very dark wallpaper, `Ctrl + H` alone doesn't open it. The passcode is never visible as text. |
| Do the same with a four-digit passcode, a six-digit one, and one with upper and lower case letters and symbols. Then type with the Korean input method on. | Each passcode unlocks the iPhone. With the Korean input method on, the box still takes English letters. |
| Enter a wrong passcode once. Then unlock the iPhone, lock it again and enter a wrong passcode three times. Unlock it on the iPhone. | Each entry is tried once and the field is empty afterward. After the third, the button says **Unlock on the iPhone**. It works again after you unlock the iPhone. You can type a passcode on the iPhone as usual. |
| While typing in the passcode box, unlock the iPhone with Face ID and keep typing. Repeat with the cursor in the AI chat before you open the box. | The box closes. The rest isn't typed into the iPhone, the AI chat or the text editor. Click the picture to type again. |
| While the passcode is being entered, show your face to the iPhone. Repeat and click **Cancel**, unplug the cable or lock Windows instead. | Typing stops. The box closes and doesn't keep the passcode. |
| Open Notification Center over an app. Share in **View only** and lock the iPhone. | **Unlock with passcode** doesn't appear. |
| With the passcode box open, take a Windows screenshot and record the PC's screen. | The box isn't in the image or the video. |
| Turn **Play iPhone audio** on and off while media plays. | Sound and picture match. |
| Turn on auto-reconnect and briefly interrupt USB or Wi-Fi. Cancel during a retry. | It returns only to the same iPhone over the same connection. View only stays on and local command access is off. Canceling stops the retries. |
| On iOS 27.2 or later, open and close the camera on the iPhone while sharing over USB and then Wi-Fi. Repeat with the front camera and in View only. Also connect while the camera is already open. | The iPhone screen disappears, **Camera or mic in use** appears and the camera works. After you close it, sharing returns by itself over the same connection. View only stays on and local command access is off. |
| On the same iOS version, authenticate with Face ID inside an app while sharing over USB and then Wi-Fi. Try a banking app sign-in and password autofill. | Sharing doesn't pause and **Camera or mic in use** doesn't appear. You can keep controlling the iPhone right after authenticating, without reconnecting. |
| Press `Ctrl + Shift + C` twice, then open and close the camera on the iPhone. | **Screen sharing paused** appears and the second press doesn't reconnect. It changes to **Camera or mic in use** while the camera is open, and sharing returns by itself after you close it. |
| Press `Ctrl + Shift + C` and record in Voice Memos. Finish recording and click **Reconnect**. | The recording works. Nothing reconnects until you click **Reconnect**, which uses the same connection. |
| During **Camera or mic in use** and again during **Screen sharing paused**, close the window with **×** and open it again. Repeat by locking Windows. Then open and close the camera on the iPhone. | **Screen sharing paused** appears and nothing reconnects by itself. **Choose iPhone** returns to the device list. |
| Make a test call with someone who has agreed to it. | Note what you see during the call and how long sharing takes to return afterward. |

## If something goes wrong

Try [Troubleshooting](https://github.com/HanChangHun/iphonedesk/blob/main/docs/USAGE.md#troubleshooting) first. If the portable build won't start, `Check.cmd` checks its files and packages.

When you report a problem, include the connection type, the last thing you did and what happened. Leave out device names, IP addresses, identifiers, screenshots and clipboard contents.
