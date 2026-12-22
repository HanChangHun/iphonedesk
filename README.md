<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo.png">
    <img src="docs/site/mark.png" width="104" height="104" alt="">
  </picture>
</p>

<h1 align="center">iPhoneDesk</h1>

<p align="center">
  <strong>Control your iPhone over Wi-Fi with your Windows PC's mouse and keyboard.</strong>
</p>

<p align="center">
  <a href="#get-started"><img src="docs/site/badges/windows.svg" alt="Windows 11 x64"></a>
  <a href="docs/USAGE.md#developer-mode"><img src="docs/site/badges/ios.svg" alt="iOS 27 or later"></a>
  <a href="LICENSE"><img src="docs/site/badges/license.svg" alt="GPL-3.0-or-later"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/HanChangHun/iphonedesk/releases/download/v2.0.1/iPhoneDesk-2.0.1-Setup-x64.exe">Download v2.0.1 for Windows</a></strong>
  &ensp;<a href="docs/README.ko.md">한국어</a>
</p>

![The mouse pans a map on the iPhone over Wi-Fi. Typing 서울숲 on the PC finds Seoul Forest on both screens.](docs/wifi.gif)

The map is a mockup. The [full demo](https://hanchanghun.github.io/iphonedesk/#demo) also shows switching apps.

## AI chat

An AI model can see your iPhone's screen and control the phone through [Codex or Claude Code](docs/USAGE.md#ai-chat) on your PC. You decide whether it can only look or also control.

<p align="center">
  <a href="https://hanchanghun.github.io/iphonedesk/#ai">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/site/ai/timer.en.png">
      <img src="docs/site/ai/preview.en.gif" width="692" height="660" alt="In iPhoneDesk, Codex starts a timer, Claude Code summarizes a meeting note, and Codex finds the app that used the most battery.">
    </picture>
  </a>
</p>

## Get started

You need a Windows 11 x64 PC, an iPhone on iOS 27 or later and a USB data cable.

1. Install [Apple Devices](https://apps.microsoft.com/detail/9np83lwlpz9k) on the PC, then run the iPhoneDesk installer. It downloads about 154 MiB more. Windows may warn about an unknown publisher, so [check the file first](docs/SECURITY.md).
2. Unlock your iPhone, plug it in and [trust the computer](https://support.apple.com/en-us/109054).
3. On the iPhone, turn on **Settings → Privacy & Security → Developer Mode**, restart and confirm. It weakens some security protections, so read [Apple's guide](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) first. [Don't see the switch?](docs/USAGE.md#developer-mode)
4. Open iPhoneDesk, pick your iPhone and click **Use USB**.

Already have iPhoneDesk? Update it from [**⋯ → Updates**](docs/USAGE.md#windows-startup-and-updates).

## Wi-Fi

Pair the phone once over USB and you won't need the cable next time.

1. Put the iPhone and PC on the same network. The PC can use Ethernet.
2. Leave the cable plugged in and choose **⋯ → Stop sharing**. Select your iPhone and click **Set up Wi-Fi**.
3. When an IP address appears under the iPhone's name, click **Use Wi-Fi**. You can unplug the cable once the screen appears.

Pairing gives this PC lasting wireless access to the phone, so only do it on your own PC and a network you trust. You can also [pair without a cable](docs/USAGE.md#pair-without-a-cable) or [find a phone by IP address](docs/USAGE.md#find-a-paired-phone-by-ip-address).

## Controls

| Action | On the PC |
| --- | --- |
| Tap, drag | Left click, drag |
| Scroll, zoom | Wheel, `Ctrl` + wheel |
| Home | Click the wheel |
| App switcher | `Ctrl + ↑` |
| Notification Center | `Ctrl + ↓` |
| Back | Right click |
| Paste text or an image from the PC | `Ctrl + V` |
| Screenshot, recording, volume, lock, stop sharing | Right sidebar |

To type, click a text field on the phone and use your PC keyboard. To bring copied text back to the PC, turn on [auto-copy](docs/USAGE.md#clipboard). The rest is in the [user guide](docs/USAGE.md#mouse-and-keyboard).

## Local commands and MCP

Codex and other tools on your PC can control the iPhone through [local commands or MCP](docs/COMMANDS.md) while you use the mouse and keyboard for something else.

## Before you use it

- Unlock the phone, enter passwords and make payments on the iPhone itself.
- To watch without controlling the phone, check **View only** before connecting.
- **Minimizing or closing the window ends sharing.** To exit the app, choose **⋯ → Quit**.
- Some apps ignore input from the PC. If clicks stop working in several apps, press `F5`.

If something goes wrong, try [troubleshooting](docs/USAGE.md#troubleshooting) first, then [report a bug](https://github.com/HanChangHun/iphonedesk/issues/new/choose).

## Contribute

You can run the tests without an iPhone. See the [contributing guide](docs/CONTRIBUTING.md) and the [development guide](docs/DEVELOPMENT.md). Issues and pull requests are welcome in English or Korean.

## Source and license

iPhoneDesk is licensed under [GPL-3.0-or-later](LICENSE). Dependencies keep their own licenses. Please [report security issues privately](docs/SECURITY.md).
