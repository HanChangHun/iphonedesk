<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo.png">
    <img src="docs/site/mark.png" width="104" height="104" alt="">
  </picture>
</p>

<h1 align="center">iPhoneDesk</h1>

<p align="center">
  <strong>iPhoneDesk lets you control your iPhone over Wi-Fi with your Windows PC’s mouse and keyboard.</strong>
</p>

<p align="center">
  <a href="#get-started"><img src="docs/site/badges/windows.svg" alt="Windows 11 x64"></a>
  <a href="docs/USAGE.md#developer-mode"><img src="docs/site/badges/ios.svg" alt="iOS 27 or later"></a>
  <a href="LICENSE"><img src="docs/site/badges/license.svg" alt="GPL-3.0-or-later"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/HanChangHun/iphonedesk/releases/download/v2.0.0/iPhoneDesk-2.0.0-Setup-x64.exe">Download v2.0.0 for Windows</a></strong>
  &ensp;<a href="docs/README.ko.md">한국어</a>
</p>

![The mouse pans a map on the iPhone over Wi-Fi. Typing 서울숲 on the PC finds Seoul Forest on both screens.](docs/wifi.gif)

<details>
<summary>What happens in the demo?</summary>

The window on the left controls the iPhone on the right. The map is an illustration.

1. Drag the map with the mouse and clear the previous search.
2. Click the search field and type `서울숲` with the PC keyboard.
3. Pause for the text to appear on the iPhone, then select **Seoul Forest**.

The [full demo](https://hanchanghun.github.io/iphonedesk/#demo) also shows how to switch apps. You can [view a still image](docs/overview.png) or [read the controls](docs/USAGE.md#mouse-and-keyboard).

</details>

## AI chat

An AI model can view your iPhone’s screen and control the device through [Codex or Claude Code](docs/USAGE.md#ai-chat) running on your PC.

<p align="center">
  <a href="https://hanchanghun.github.io/iphonedesk/#ai">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/site/ai/timer.en.png">
      <img src="docs/site/ai/preview.en.gif" width="692" height="660" alt="In iPhoneDesk, Codex starts a timer, Claude Code summarizes a meeting note, and Codex finds the app that used the most battery.">
    </picture>
  </a>
</p>

## Get started

You need Windows 11 x64 and an iPhone running iOS 27 or later with Developer Mode enabled.

The installer is not code-signed, so Windows may show an unknown publisher warning. [Verify the download](docs/SECURITY.md) before running it.

1. Install [Apple Devices](https://apps.microsoft.com/detail/9np83lwlpz9k) on Windows. Run `iPhoneDesk-2.0.0-Setup-x64.exe` and click **Install**. The installer includes Python and downloads about 154 MiB of dependencies from PyPI on first setup.
2. Connect your unlocked iPhone with a USB data cable. [Trust the computer](https://support.apple.com/en-us/109054) only if you recognize it.
3. The [screen service](https://doronz88.github.io/pymobiledevice3/latest/guides/screen-mirroring/) requires **Developer Mode** even for viewing. This reduces some security protections. Read [Apple’s guide](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) first. On your iPhone, open **Settings → Privacy & Security → Developer Mode**, turn it on, restart and confirm. [Switch missing?](docs/USAGE.md#developer-mode)
4. Open **iPhoneDesk** from Start. Click **Find USB** or press `F5` to refresh, select your iPhone, then click **Use USB**. The first connection may need internet access.

Upgrading from v1.2.0 or earlier? Choose **⋯ → Updates → Check now** and close the app once the update is ready. From v1.3.0, choose [**Install & restart**](docs/USAGE.md#windows-startup-and-updates) to install an update.

## Wi-Fi

If Developer Mode is already on, try [pairing without a cable](docs/USAGE.md#pair-without-a-cable) on a trusted network. To register over USB, choose **⋯ → Stop sharing** and leave the cable plugged in.

1. Put the iPhone and PC on the same trusted network. The PC can use Ethernet.
2. Select your iPhone, click **Set up Wi-Fi** and confirm. This gives the PC a pairing that remains after you unplug the cable.
3. When you see the iPhone’s IP address, click **Use Wi-Fi**. Unplug the cable once the screen appears. Next time, unlock the phone and choose it from the list. Press `F5` to refresh.

If the phone is listed without an address, select it and open **⋯ → Manage Wi-Fi → Find by IP address…**. Enter the iPhone’s local IPv4 address once. This PC checks that address alongside automatic discovery each time.

See the [Wi-Fi guide](docs/USAGE.md#wi-fi) if the phone stays offline or you want to remove a pairing.

## Controls

- Drag up from the bottom center, pause, then release to switch apps. You can also press `Ctrl + ↑`.
- Scroll with the wheel. Hold `Ctrl` while scrolling to zoom. Click the wheel to go Home.
- You can switch input languages in Windows. When you pause typing, iPhoneDesk sends the text to your iPhone.
- To bring a link over from your iPhone, turn on **⋯ → Input settings → [Auto-copy from iPhone](docs/USAGE.md#clipboard)**. Copy the link on the phone and paste it into a Windows app.
- Click the bell at the bottom left or press `Ctrl + ↓` to open and close Notification Center.
- While sharing, click the camera in the right sidebar to save a full-resolution PNG or the monitor with an **×** to end sharing.
- Click the circle below the camera to [record your iPhone screen](docs/USAGE.md#recording-and-diagnostics). Click the square to stop and save a silent MP4.
- Click **Hide sidebar** at the bottom of the sidebar. Click **Show sidebar** in the same corner of the bottom bar to bring it back.
- Click or hold the **+** or **−** speaker button to adjust iPhone volume. Click the padlock below them to lock your iPhone.

## Local commands and MCP

[Local commands and MCP](docs/COMMANDS.md) let approved tools control your iPhone while you use your mouse and keyboard in other Windows apps.

## Before you use it

To watch without sending touch, keyboard or clipboard input, check **View only** before connecting.

Unlock the iPhone itself. Some apps ignore remote input. Enter passwords and handle payments on the phone. PC typing temporarily uses the iPhone clipboard.

**Minimizing or closing the window ends sharing.** Closing leaves iPhoneDesk in the Windows system tray. Click its icon or launch iPhoneDesk again to [reopen the window](docs/USAGE.md#window-controls). Sharing stays off until you reconnect. To exit, choose **⋯ → Quit** or right-click the tray icon and choose **Quit**.

If the app cannot confirm shutdown, check Device Hub on your iPhone. If clicks stop working across apps while the picture still moves, press `F5` to reconnect input.

Device Hub may [show this PC as a Mac](docs/USAGE.md#device-hub). A Bluetooth connection is not required.

See the [user guide](docs/USAGE.md) for settings. If you run into a problem, try the [troubleshooting guide](docs/USAGE.md#troubleshooting) or [report a bug](https://github.com/HanChangHun/iphonedesk/issues/new/choose).

## Contribute

The [contributing guide](docs/CONTRIBUTING.md) explains how to run the tests without an iPhone. To build the app, follow the [Windows development guide](docs/DEVELOPMENT.md). We welcome issues and pull requests in English or Korean.

## Source and license

iPhoneDesk is licensed under [GPL-3.0-or-later](LICENSE). The [source for this version](https://github.com/HanChangHun/iphonedesk/tree/v2.0.0) includes the app and installer build scripts. Dependencies retain their own licenses. [Report a security issue](docs/SECURITY.md)
