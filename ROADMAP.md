# iPhone Desk roadmap

[한국어](ROADMAP.ko.md) · [Contributing](CONTRIBUTING.md) · [Open issues](https://github.com/HanChangHun/iphonedesk/issues)

The goal is to use an iPhone from Windows while leaving the PC available for other work. We prioritize reliable viewing and input on real hardware. The items below describe direction. Release dates depend on testing.

## Available today

The [Windows app](https://github.com/HanChangHun/iphonedesk/releases) connects over USB or paired Wi-Fi. It supports view-only sessions, mouse gestures, Windows keyboard input, optional clipboard sync, and local commands during a share you explicitly authorize. [Check the requirements](README.md#get-started) before trying it.

[PR #5](https://github.com/HanChangHun/iphonedesk/pull/5) added offline version checks to `main` and resolved [issue #1](https://github.com/HanChangHun/iphonedesk/issues/1). After [source setup](docs/DEVELOPMENT.md#environment), run `.\.venv\Scripts\python.exe -B deskctl.py --version` with the phone unplugged. The 1.0.0 installer predates this change.

## Open for a first contribution

| Area | Task | How to check it |
| --- | --- | --- |
| Accessibility | [Name the Ctrl+K draft field](https://github.com/HanChangHun/iphonedesk/issues/2) | Switch languages while the text stays intact. |
| Documentation | [Write a text walkthrough of the demo](https://github.com/HanChangHun/iphonedesk/issues/3) | Follow the sequence with the animation hidden. |
| Updates | [Cover the daily check’s skip conditions](https://github.com/HanChangHun/iphonedesk/issues/4) | Use a mocked clock and check when the updater starts. |

Check the [live list](https://github.com/HanChangHun/iphonedesk/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) for work that is still open.

## Next priorities

- **First connection.** Help people distinguish a missing Apple Devices installation, an untrusted cable connection, a locked phone, and a missing Developer Mode switch. Test with a fresh Windows account and keep all trust decisions on the phone.
- **Wi-Fi recovery.** Make it clearer what to do after sleep, an address change, or a lost connection. Recheck the paired identity before reconnecting. Test with more than one registered phone.
- **Typing and image quality.** Compare rapid Korean and English input, scrolling, still text and window resizing across display scales. Track dropped or repeated characters separately from visual delay. Use generated content for reports.
- **Installation and updates.** Check upgrades from earlier releases, interrupted downloads and recovery without losing settings. Keep verification independent of device access.

## Ideas to investigate

A path with fewer Developer Mode requirements would make setup easier. The current [screen service](https://doronz88.github.io/pymobiledevice3/latest/guides/screen-mirroring/) requires Developer Mode even for viewing. Any alternative needs a documented permission model and tests on hardware before we promise support.

We focus on Windows and iPhone. Bypassing the lock screen or app protections and exposing a remote control port to the internet are outside the project’s scope.

[Suggest a change](https://github.com/HanChangHun/iphonedesk/issues/new/choose) with a concrete task and how you would tell whether it works. [Report a security issue privately](SECURITY.md).
