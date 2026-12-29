# iPhoneDesk

Control your iPhone from Windows over Wi-Fi or USB. Use your mouse and keyboard, or ask Codex or Claude Code to open apps and set timers.

<a href="https://github.com/HanChangHun/iphonedesk/releases/download/v3.0.3/iPhoneDesk-3.0.3-Setup-x64.exe">Download for Windows</a> · [Website](https://hanchanghun.github.io/iphonedesk/) · [한국어](docs/README.ko.md)

<p>
  <a href="https://hanchanghun.github.io/iphonedesk/site/controls.en.mp4">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/overview.en.png">
      <img src="docs/controls.en.gif" width="928" alt="Watch the illustrated demo of switching apps and searching for Seoul Forest on an iPhone from Windows.">
    </picture>
  </a>
</p>

## Get started

Requires Windows 11 x64 and iOS 27 or later. For first-time setup, we recommend USB. If Developer Mode is already on, you can also try [pairing without a cable](docs/USAGE.md#pair-without-a-cable) (experimental).

1. [Verify the installer](docs/SECURITY.md#verify-the-first-download), then install iPhoneDesk and [Apple Devices](https://apps.microsoft.com/detail/9np83lwlpz9k).
2. Unlock the iPhone, connect a USB data cable and tap **Trust**.
3. Review [Developer Mode](docs/USAGE.md#developer-mode) first. It weakens some security protections. Enable it under **Settings → Privacy & Security**, restart and confirm.
4. Select the iPhone in iPhoneDesk and click **Use USB**. Minimize or close the window to stop sharing.

## Wi-Fi

Connect both devices to the same network. Keep the cable connected, choose **⋯ → Stop sharing**, select your iPhone and click **Set up Wi-Fi**. When an IP address appears, click **Use Wi-Fi**. Unplug the cable once you see the screen.

Pair only on your own PC and a trusted network. The PC retains access. If you upgraded from a version before 3.0, [pair each iPhone again](docs/USAGE.md#wi-fi).

## Control your iPhone with AI

Install Codex CLI or Claude Code on your PC and sign in. In [iPhoneDesk chat](docs/USAGE.md#ai-chat), try asking “Start a 10-minute timer” or “Summarize the note I have open.”

You choose whether the AI can see the screen or also control the phone. Your AI provider receives your messages, requested screenshots and relevant saved memories.

<p>
  <a href="https://hanchanghun.github.io/iphonedesk/#ai">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/site/ai/timer.en.png">
      <img src="docs/site/ai/preview.en.gif" width="420" alt="AI demos for timers, notes and battery use">
    </picture>
  </a>
</p>

[Controls and troubleshooting](docs/USAGE.md) · [Commands and MCP](docs/COMMANDS.md) · [Development](docs/DEVELOPMENT.md) · [GPL-3.0-or-later](LICENSE)
