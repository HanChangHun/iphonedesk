# <img src="docs/logo.png" width="42" alt="" align="absmiddle"> iPhone Desk

Open iPhone apps on Windows, swipe with your mouse, and type with your PC keyboard. Connect by USB the first time, then keep the cable or switch to Wi-Fi.

**[Download for Windows x64 · 1.0.0](https://github.com/HanChangHun/iphonedesk/releases/download/v1.0.0/iPhoneDesk-1.0.0-Setup-x64.exe)** · [Website and demo](https://hanchanghun.github.io/iphonedesk/) · [Release notes and checksum](https://github.com/HanChangHun/iphonedesk/releases/tag/v1.0.0) · [한국어](docs/README.ko.md)

Windows 11 x64 · iOS 27 or later · Developer Mode required

![A Windows mouse opens the iPhone app switcher, switches from Notes to Maps, searches for 서울숲 and moves the map.](docs/demo.gif)

iPhone Desk is on the left and the iPhone is on the right. The note and map are illustrations. [Watch the GIF](docs/demo.gif?raw=true) · [Still image](docs/overview.png)

<details>
<summary>Follow the demo in text</summary>

1. With Notes open in iPhone Desk, drag up from the bottom center of the iPhone screen. Pause, then release to open the app switcher.
2. Drag the cards to the right, then click the Maps card.
3. Click the search field, type `서울숲` on your PC keyboard and pause briefly. Click **Seoul Forest** in the results.
4. Drag the map down and to the left to see more of the area.
5. Click **App Switcher** on the bottom toolbar, then click the Notes card to return to your note.

[Mouse and keyboard controls](docs/USAGE.md#mouse-and-keyboard)

</details>

[Get started](#get-started) · [Wi-Fi](#wi-fi) · [Controls](docs/USAGE.md) · [Local Codex](docs/COMMANDS.md) · [Troubleshooting](docs/USAGE.md#troubleshooting)

## Get started

1. Install [Apple Devices](https://apps.microsoft.com/detail/9np83lwlpz9k) on Windows. Run `iPhoneDesk-1.0.0-Setup-x64.exe` and click **Install**. The installer includes Python and downloads about 154 MiB of dependencies from PyPI on first setup.
2. Connect your unlocked iPhone with a USB data cable. [Trust the computer](https://support.apple.com/en-us/109054) only if you recognize it.
3. The [screen service](https://doronz88.github.io/pymobiledevice3/latest/guides/screen-mirroring/) requires **Developer Mode** even for viewing. This reduces some security protections. Read [Apple’s guide](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) first. On your iPhone, open **Settings → Privacy & Security → Developer Mode**, turn it on, restart and confirm. [Switch missing?](docs/USAGE.md#developer-mode)
4. Open **iPhone Desk** from Start. Click **Find iPhone** or press `F5` to refresh, select your iPhone, then click **Use USB**. The first connection may need internet access.

The app starts in Korean on Korean Windows installations and in English elsewhere. Use **⋯ → Language / 언어** to change it without changing your keyboard.

**Automatic updates** check daily, verify the release signature and file, and install when you close the app. Choose **⋯ → Updates** to turn them off or check now. The first installer has no Windows code signature, so Windows may show an unknown publisher warning. [Verification and updates](docs/SECURITY.md)

## Wi-Fi

Keep using USB if you prefer. For wireless control, first connect over USB and choose **⋯ → Stop sharing**. Leave the cable plugged in.

1. Put the iPhone and PC on the same trusted network. The PC can use Ethernet.
2. Select your iPhone, click **Set up Wi-Fi** and confirm. This gives the PC a pairing that remains after you unplug the cable.
3. When you see the iPhone’s IP address, click **Use Wi-Fi**. Unplug the cable once the screen appears. Next time, unlock the phone and choose it from the list. Press `F5` to refresh.

If the phone is listed without an address, select it and open **⋯ → Manage Wi-Fi → Find by IP address…**. Enter the iPhone’s local IPv4 address once. This PC checks that address alongside automatic discovery each time.

[Choose a device](docs/USAGE.md#choose-an-iphone) · [Wireless access and unpairing](docs/USAGE.md#wi-fi)

## Try it

- Drag up from the bottom center, pause, then release to switch apps. You can also press `Ctrl + ↑`.
- Scroll with the wheel. Hold `Ctrl` while scrolling to zoom. Click the wheel to go Home.
- Click a search field and type `서울숲` or `Seoul`. Switch languages in Windows and pause briefly to send the text.
- To bring a link over from your iPhone, turn on **⋯ → Input settings → [Auto-copy from iPhone](docs/USAGE.md#clipboard)**. Copy the link on the phone and paste it into a Windows app.
- Click the bell at the bottom left or press `Ctrl + ↓` to open and close Notification Center.

## Keep working on your PC

With Calculator open on your iPhone, minimize iPhone Desk and ask local Codex to check a sum. [Local commands and MCP](docs/COMMANDS.md) use the phone’s video and input directly. Your Windows pointer and keyboard stay with the app you are using.

Choose **⋯ → Input settings → Allow local commands · MCP** for each share. In **v1.0.0**, other apps in this Windows sign-in session can use that access. In **development builds**, [compare the codes and choose access for one tool](docs/COMMANDS.md). An image requested by an agent goes to its conversation.

[Uninstall and revoke access](docs/USAGE.md#uninstall-and-revoke-access)

## Before you use it

To watch without sending touch, keyboard or clipboard input, check **View only** before connecting.

Unlock the iPhone itself. Some apps ignore remote input. Enter passwords and handle payments on the phone. PC typing temporarily uses the iPhone clipboard.

**Minimizing keeps the connection open.** Choose **⋯ → Stop sharing** or close the window to end it. If the app cannot confirm shutdown, check Device Hub on your iPhone. If clicks stop working across apps while the picture still moves, press `F5` to reconnect input.

Device Hub may [show this PC as a Mac](docs/USAGE.md#device-hub). Audio and Bluetooth control are not supported.

[Controls and troubleshooting](docs/USAGE.md) · [Development](docs/DEVELOPMENT.md) · [Report an issue](https://github.com/HanChangHun/iphonedesk/issues)

## Contribute

We develop iPhone Desk here on `main`. [Browse open issues](https://github.com/HanChangHun/iphonedesk/issues) or check the [roadmap](docs/ROADMAP.md). You can [run the offline tests](docs/CONTRIBUTING.md#run-a-test) without an iPhone. English and Korean are both welcome.

[Contributing guide](docs/CONTRIBUTING.md) · [Report a bug](https://github.com/HanChangHun/iphonedesk/issues/new/choose) · [Report a security issue privately](docs/SECURITY.md)

## Source and license

iPhone Desk is licensed under [GPL-3.0-or-later](LICENSE). The [source for this version](https://github.com/HanChangHun/iphonedesk/tree/v1.0.0) includes the app and installer build scripts. Dependencies retain their own licenses. [Report a security issue](docs/SECURITY.md)
