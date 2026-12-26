<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo.png">
    <img src="docs/site/mark.png" width="104" height="104" alt="">
  </picture>
</p>

<h1 align="center">iPhoneDesk</h1>

<p align="center">Wireless mouse and keyboard control for your iPhone, from a Windows PC</p>

<p align="center">
  <a href="#get-started"><img src="docs/site/badges/windows.svg" alt="Windows 11 x64"></a>
  <a href="docs/USAGE.md#developer-mode"><img src="docs/site/badges/ios.svg" alt="iOS 27 or later"></a>
  <a href="LICENSE"><img src="docs/site/badges/license.svg" alt="GPL-3.0-or-later"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/HanChangHun/iphonedesk/releases/download/v3.0.1/iPhoneDesk-3.0.1-Setup-x64.exe">Download for Windows</a></strong>
  &ensp;<a href="https://hanchanghun.github.io/iphonedesk/#demo">Demo video</a>
  &ensp;<a href="docs/README.ko.md">한국어</a>
</p>

![The mouse pans a map on the iPhone over Wi-Fi. Typing 서울숲 on the PC finds Seoul Forest on both screens.](docs/wifi.gif)

Map is a mockup

## Get started

Windows 11 x64 PC, iPhone on iOS 27 or later, USB data cable

1. Install [Apple Devices](https://apps.microsoft.com/detail/9np83lwlpz9k) and iPhoneDesk on the PC<br>
   Publisher warning from Windows: [check the file first](docs/SECURITY.md#verify-the-first-download)
2. Unlock the iPhone, plug it in and tap [**Trust**](https://support.apple.com/en-us/109054)
3. On the iPhone, turn on **Settings → Privacy & Security → Developer Mode**, restart and confirm<br>
   Weakens some security protections, so read [Apple's guide](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) first · [No switch?](docs/USAGE.md#developer-mode)
4. In iPhoneDesk, select the iPhone and click **Use USB**

## Wi-Fi

One-time pairing, no cable after that

1. iPhone and PC on the same network (Ethernet is fine for the PC)
2. With the cable still in, choose **⋯ → Stop sharing**, select the iPhone again and click **Set up Wi-Fi**
3. When an IP address appears, click **Use Wi-Fi**, then unplug once you see the screen

Lasting wireless access for the paired PC, so only on your own PC and a network you trust

Other ways: [pair without a cable](docs/USAGE.md#pair-without-a-cable) · [find by IP address](docs/USAGE.md#find-a-paired-phone-by-ip-address)

**After upgrading to 3.0**, [pair each existing Wi-Fi device again](docs/USAGE.md#wi-fi). Connect it over USB and click **Pair again**.

## Controls

| Action | On the PC |
| --- | --- |
| Tap, drag | Left click, drag |
| Scroll, zoom | Wheel, `Ctrl` + wheel |
| Home | Click the wheel |
| Back | Right click |
| App switcher | `Ctrl + ↑` |
| Notification Center | `Ctrl + ↓` |
| Type | Click a text field on the iPhone, then use the PC keyboard |
| Paste text or an image from the PC | `Ctrl + V` |
| Bring copied text and images back to the PC | Turn on [auto-copy](docs/USAGE.md#clipboard) |
| Screenshot, recording, volume, lock, stop sharing | Right sidebar |

[All controls](docs/USAGE.md#mouse-and-keyboard)

## Also works with AI

- Ask in chat
- Uses [Codex or Claude Code](docs/USAGE.md#ai-chat) on your PC
- Screen only, or screen and control
- Review each text entry, Return key press and touch after typing in the same task
- Chat, the screens the AI requests and some saved memories go to the AI provider you pick

<p align="center">
  <a href="https://hanchanghun.github.io/iphonedesk/#ai">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/site/ai/timer.en.png">
      <img src="docs/site/ai/preview.en.gif" width="692" height="660" alt="In iPhoneDesk, Codex starts a timer, Claude Code summarizes a meeting note, and Codex finds the app that used the most battery.">
    </picture>
  </a>
</p>

From other tools on your PC: [local commands and MCP](docs/COMMANDS.md)

## Good to know

- Unlocking, passwords and payments on the iPhone itself
- **View only** before connecting, to watch without control
- Sharing ends when you minimize or close the window
- To quit, right-click the tray icon and choose **Quit**
- Clicks not working: `F5`. Some apps ignore PC input
- Anything else: [troubleshooting](docs/USAGE.md#troubleshooting), then [report a bug](https://github.com/HanChangHun/iphonedesk/issues/new/choose)

## Development and license

- [Contributing guide](docs/CONTRIBUTING.md) · [Development guide](docs/DEVELOPMENT.md)
- Tests run without an iPhone
- Issues and pull requests welcome in English or Korean
- Security issues: [report privately](docs/SECURITY.md)
- [GPL-3.0-or-later](LICENSE), dependencies under their own licenses
