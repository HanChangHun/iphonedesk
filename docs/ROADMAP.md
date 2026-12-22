# iPhoneDesk roadmap

[한국어](ROADMAP.ko.md) · [Contributing](CONTRIBUTING.md) · [Open issues](https://github.com/HanChangHun/iphonedesk/issues)

The goal is to make your iPhone easy to use from Windows while you get on with other work. Release dates depend on how testing goes.

## Available today

The [Windows app](https://github.com/HanChangHun/iphonedesk/releases) connects to an iPhone over USB or Wi-Fi so you can control it with your mouse and keyboard. You can also record the screen or let Codex or Claude Code control the phone.

## Next priorities

- **First connection**: When it fails, say why. A missing Apple Devices app, an unapproved trust request, a locked phone and a hidden Developer Mode switch each need a different fix.
- **Wi-Fi**: Give clearer next steps after sleep, an address change or a lost connection. Test with several phones registered.
- **Typing and picture quality**: Work out whether fast typing and scrolling really drop characters or the picture is just late. Test at different display scales.
- **Installs and updates**: Test upgrades from older versions and interrupted downloads, and make sure settings survive a repair.

## Ideas to investigate

Setup would be easier without Developer Mode, but the current [screen service](https://doronz88.github.io/pymobiledevice3/latest/guides/screen-mirroring/) requires it even for viewing. We'll look for another method and test it on real phones before deciding.

We won't build anything that bypasses the lock screen or app protections, or opens a remote control port to the internet.

If something's missing, [suggest it](https://github.com/HanChangHun/iphonedesk/issues/new/choose). [Report security issues privately](SECURITY.md).
