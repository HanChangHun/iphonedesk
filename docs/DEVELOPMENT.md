# Developing iPhoneDesk

[README](../README.md) · [한국어](DEVELOPMENT.ko.md) · [Usage](USAGE.md) · [Contributing](CONTRIBUTING.md) · [Roadmap](ROADMAP.md)

## Environment

Use Windows x64 and Python 3.13. Run [app/Setup.cmd](../app/Setup.cmd) in a writable checkout. It creates `.venv`, verifies SHA-256 hashes for Windows x64 wheels in [requirements.txt](../requirements.txt), installs them, checks dependencies and imports the app modules. It makes no changes to the phone. Run the commands below in PowerShell from the project root.

Launch the source build with `app\iPhoneDesk.cmd`. Keep the existing `.venv`, device registrations, Wi-Fi addresses and window preferences in the project root. If an MCP client runs the source CLI, update its script path to `app\deskctl.py`. The installed `deskctl.exe` path stays the same.

Edit package versions and hashes only in `requirements.txt`. GitHub reads this file for the [dependency graph](https://github.com/HanChangHun/iphonedesk/network/dependencies) when changes reach `main`. Existing commands such as `pip install -r requirements.lock` still work. Both Windows builds ship the full list as `app/requirements.lock` for compatibility with existing launchers and upgrades.

## Offline checks

```powershell
.\.venv\Scripts\python.exe -B tools\verify.py
# Repeat the checks with a minute of generated video.
.\.venv\Scripts\python.exe -B tools\verify.py --soak
```

The tests simulate input, video frames and device services. They cover gestures, typing, clipboard transfers and transitions between apps, Notification Center and the Lock Screen. They also check toolbar spacing, Windows resizing and FancyZones styles, Wi-Fi registration, LAN selection and cancellation. The picker tests cover duplicate names, IP changes, USB and Wi-Fi entries for the same device, and a selected phone disappearing. Check individual iPhone apps on a physical device.

[The verifier](../tools/verify.py) runs the [startup check](../app/selfcheck.py) and the offline suites. To run a single suite, try `.\.venv\Scripts\python.exe -B -m unittest tests.test_picker`.

| Area | Tests |
| --- | --- |
| Desktop | [Window and input](../tests/test_desk.py), [device picker and view-only mode](../tests/test_picker.py), [taskbar](../tests/test_taskbar.py) |
| AI chat | [Panel and permissions](../tests/test_chat_ui.py), [history](../tests/test_chat_history.py), [CLI processes](../tests/test_chat_process.py), [Codex](../tests/test_chat.py), [Claude Code](../tests/test_claude.py), [iPhone tools](../tests/test_chat_access.py) |
| Connections | [USB and CoreDevice](../tests/test_link.py), [wireless pairing and image preparation](../tests/test_pairing.py), [Wi-Fi discovery](../tests/test_wireless.py), [saved addresses](../tests/test_wifi_address.py), [late replies and session changes](../tests/test_sessions.py) |
| [Usage statistics and reports](CONNECTION_STATS.md) | [Reports and consent](../tests/test_diagnostics.py), [loopback delivery, revocation and aggregate storage](../tests/test_metrics.py) |
| Sharing | [Input queue](../tests/test_inputs.py), [stream recovery](../tests/test_stability.py), [picture quality](../tests/test_picture.py), [clipboard transfers](../tests/test_clipboard.py), [local commands](../tests/test_commands.py) |
| Distribution | [Setup and package contents](../tests/test_setup.py), [updates](../tests/test_updates.py), [startup and portable controls](../tests/test_preferences.py) |

[Shared fixtures](../tests/fixtures.py) provide hidden Qt windows, synthetic frames and mock services. Use the default Windows Qt backend for full coverage. With `QT_QPA_PLATFORM=offscreen`, the tests load installed Windows UI fonts if Qt cannot find any and skip checks that need native Win32 windows. The clipboard tests use test doubles for both the iPhone and Windows. [The verifier](../tools/verify.py) automatically discovers `test_*.py` files under [tests/](../tests/).

When adding an application module, list it in [APP_MODULES](../app/support.py) and allow the file in [.gitignore](../.gitignore). Both Windows builds use that list. The verifier sets up a temporary profile before loading modules and checks that they came from the expected application directory. USB and Wi-Fi registrations, address hints, window preferences and the update cache share that temporary profile during the test suite. The setup tests compare the bundle with local imports reachable from the app, CLI and startup check.

If you use Ruff, run `ruff check .` and `ruff format --check .` from the project root. [ruff.toml](../ruff.toml) sets the target to Python 3.13 and the line length to 110. Ruff is optional for development.

The optional [decoder test](../tools/soak.py) generates 1206 × 2622 HEVC frames in memory, scales them to 884 × 1922 at a target of 60 frames per second and inserts a 2.6-second pause. It checks input suspension, recovery, resumed video and clearing frames on shutdown. Separate tests check Hangul composition, language switching, minimize and restore, and idle screens with and without matching video reports. Measure network performance separately on a real phone.

## Build the Windows installer

Use the project environment on Windows x64 with Python 3.13 and the 64-bit .NET Framework C# compiler. The builder uses the pinned `packaging` library to choose the best matching wheel for the embedded interpreter. Pick a fresh output path and keep both output and cache outside the checkout.

```powershell
.\.venv\Scripts\python.exe -B tools\build_release.py --out ..\desk-setup --cache ..\desk-cache
```

The [builder](../tools/build_release.py) pins the embedded CPython archive and validates PyPI metadata against the lock. [Setup](../tools/bootstrap.py) verifies the previous dependency inventory and file contents before reusing the files and their hashes in the new installation. Before switching the launch pointer, it reads every file in the new directory and checks it against the new inventory.

When changing dependencies, review a clean install with `package_inventory` before replacing `REUSE_HASH`. A mismatch forces a fresh verified download.

[Update verification](../app/iphonedesk/updates.py) and the [publisher tool](../tools/sign_release.py) are separate. Building the installer requires no private key. Before distributing a fork, use your own project URL and verification key or disable updates. The [setup](../tests/test_setup.py) and [update](../tests/test_updates.py) tests use disposable folders and test keys.

After 1.0.0, keep the four fields in `update.json` and the original key for `update.sig`. The separate `update-proof.json` signs a digest of that exact manifest, issue and expiry times and the release-key generation. Delegation preserves the signature needed by installed clients. See [download verification](SECURITY.md#verify-the-first-download). Builds and tests must never use publisher key files or offline backups.

### Saving a publisher passphrase

On a trusted publishing PC, you can run `tools\sign_release.py --remember-passphrase pinned` with the project's Python interpreter. It verifies the local key before saving the passphrase in Windows Credential Manager for the current account on this PC. Subsequent `--sign` runs use that credential. Other processes running as the same user may also read it. Keep the passphrase and offline backup separately.

`--forget-passphrase pinned` removes only the saved passphrase. For a delegated release key, use `release` in place of `pinned` and register the new passphrase after rotation. Restoring backups and rotating keys still require interactive entry.

New installations use `iPhoneDesk.exe`. Upgrades from 1.x keep the existing installation path and old launcher so pinned shortcuts and `deskctl` registrations keep working. Preserve the identifiers used for update signatures, Windows credentials and local commands.

## Portable review build

Starting with 2.0.0, name the installer `iPhoneDesk-2.0.0-Setup-x64.exe` and the portable archive `iPhoneDesk-2.0.0-Portable-x64.zip`, substituting the release version. List the installer first in the release notes and label the ZIP for manual updates. The checksum filename appends `.sha256` to the archive name. Keep the original `-windows-x64.zip` links for 1.x releases.

Use CPython 3.13 for Windows x64 and the 64-bit .NET Framework C# compiler. Choose a new output directory. Only the wheel download needs network access.

```powershell
py -3.13 -m pip --isolated download --require-hashes --only-binary=:all: -r requirements.txt --dest ..\desk-wheels
py -3.13 -B tools\build_portable.py --wheels ..\desk-wheels --out ..\desk-review
& '..\desk-review\iPhoneDesk\runtime\python.exe' -I -B tools\verify.py --soak
```

[The builder](../tools/build_portable.py) copies specific app files, the Python runtime, standard library and verified wheel contents. It tests both Python and the [Windows launcher](../tools/windows/Launcher.cs) before generating a ZIP and SHA-256 file. It omits local app settings, pairings, Apple developer images and the development environment.

The builder verifies every wheel. It excludes `symbolicator-server`, used by upstream crash report tools, from the ZIP and its package list. Setup still retrieves the full dependency set from PyPI.

The portable build checks the release list only when you select **Updates → Check now**. The ZIP checksum is for file comparison. Use the [review guide](REVIEW.md) to check real hardware.

## README demo

Add `--readme` to rebuild only the [short Wi-Fi loop](wifi.gif) used in the README. The default command renders the full demo, poster and device pickers.

```powershell
.\.venv\Scripts\python.exe tools\demo.py
```

[The renderer](../tools/demo.py) uses the actual Qt controls off screen, drawn sample apps, a scripted cursor, Windows fonts and Pillow. It produces [the animation](demo.gif), [the still image](overview.png) and [the device picker](devices.en.png) with fictional names and addresses. It does not connect to an iPhone, read a clipboard or capture your desktop. Add `--poster-only` to regenerate the two still images.

## Website

The [English page](index.html) and [Korean page](ko/index.html) are plain HTML. Both use the same [styles](site/style.css) and [demo controls](site/site.js). GitHub Pages publishes `docs/` from `main`. Keep links to assets relative so both pages work under the project path. No front-end build or iPhone is needed.

From the repository root, check the download links and start a local preview. While preparing an unpublished build, pass the current public version to the checker, for example `--published-version 1.4.3`. Omit that option before release to verify that the links match the app version.

```powershell
py -3.13 -B tools\verify_site.py
py -3.13 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

Visit `http://127.0.0.1:8000/` and `http://127.0.0.1:8000/ko/`. Try the chapter buttons, pause playback and switch languages from an open FAQ. Check narrow screens and reduced motion. Use Ctrl+C to stop the server.

Both pages share a local subset of [Wanted Sans v1.0.3](https://github.com/wanteddev/wanted-sans/tree/v1.0.3) under the [SIL Open Font License](site/wanted-sans-OFL.txt). When adding Korean characters, rebuild the subset from the [original variable font](https://github.com/wanteddev/wanted-sans/blob/v1.0.3/packages/wanted-sans/fonts/variable/WantedSansVariable.ttf) with FontTools and Brotli. These tools are only needed to regenerate the font.

```powershell
py -3.13 -m fontTools.subset WantedSansVariable.ttf --unicodes="U+0020-007E,U+00A0-00FF,U+2000-206F,U+2190-21FF" --text-file=docs/ko/index.html --flavor=woff2 --name-IDs="*" --name-languages="*" --no-recalc-timestamp --output-file=docs/site/wanted-sans.woff2
```

Only regenerate the video when the demo changes. With FFmpeg and its libx264 encoder available, run `.\.venv\Scripts\python.exe tools\demo.py --site-video`. The website uses the same illustrated timeline as the GIF. Keep the device outlines in both pages aligned with the renderer. Never use a personal screen recording.

Run `.\.venv\Scripts\python.exe tools\demo_ai.py` on Windows to regenerate the chat examples in `docs/site/ai/` with FFmpeg. Use `--posters-only` to check the stills first or `--language ko` to render one language. The renderer uses the app's offscreen chat panel with a temporary history, illustrated screens and scripted replies. It does not connect to a phone or run either AI tool. Keep the prompts in the renderer, READMEs and pages in sync. Check the three example links, language switching and playback on a narrow screen.

## Checks with a phone

Follow [the setup guide](../README.md#get-started). With your own trusted iPhone connected, the following command queries the media service and prints a session count without a device identifier. It does not start sharing.

```powershell
.\.venv\Scripts\python.exe app\probe.py
# After Wi-Fi registration, check the LAN path with the cable unplugged.
.\.venv\Scripts\python.exe app\probe.py --wifi
```

If multiple phones match, select one in the app and click **Check sharing**. The command line will not guess which phone to query.

For a manual check, open [app/iPhoneDesk.cmd](../app/iPhoneDesk.cmd). Try a tap and a drag in a non-sensitive app, switch apps, and test the [city search](USAGE.md#your-first-click). Stop sharing and check the session count again. To test Wi-Fi separately, unplug USB, refresh the list and reconnect to the same phone.

**Test first-time wireless pairing separately.** Use a test iPhone you own that has never paired with this PC. Leave existing pairings intact. With USB disconnected, [start pairing](USAGE.md#pair-without-a-cable), cancel before entering the code and check that the PC disappears from the list. Start again and complete pairing. Check that sharing stays off until you click **Use Wi-Fi**. After an iPhone restart, check developer image preparation and reconnection. Keep codes and real device details out of the report.

## Code

| Location | Purpose |
| --- | --- |
| [desk.py](../app/desk.py), [deskctl.py](../app/deskctl.py), [probe.py](../app/probe.py), [selfcheck.py](../app/selfcheck.py) | Launch the app, CLI, status probe or offline startup check. |
| [support.py](../app/support.py) | Version, local profile paths and the Windows application allowlist. |
| [app/iphonedesk/](../app/iphonedesk/) | Connection worker and update verification. |
| [app/iphonedesk/ui/](../app/iphonedesk/ui/) | Qt windows, keyboard, display and taskbar integration. |
| [app/iphonedesk/device/](../app/iphonedesk/device/) | USB and Wi-Fi transport, video and clipboard. |
| [app/iphonedesk/commands/](../app/iphonedesk/commands/) | CLI, MCP, command permissions and local pipe. |
| [tests/](../tests/) | Offline tests and shared fixtures. |
| [tools/](../tools/), [tools/windows/](../tools/windows/) | Python checks and build scripts, C# launchers and installer. |
| [docs/](./) | Bilingual guides, website and demo assets. |

### Key files

- [language.py](../app/iphonedesk/ui/language.py) selects the interface language and translates status messages.
- [window.py](../app/iphonedesk/ui/window.py) coordinates the main window, session state, menus and Windows events.
- [Chat](../app/iphonedesk/ui/chat.py) stores text and model choices per conversation. The [settings menu](../app/iphonedesk/ui/chat_settings.py) requests model capabilities in a separate CLI process without a prompt. [Codex](../app/iphonedesk/chat.py) uses isolated dynamic tools and [Claude Code](../app/iphonedesk/claude.py) uses an in-process MCP server. Both call [PhoneAccess](../app/iphonedesk/commands/chat.py) with a grant unique to the selected chat. The offline tests use synthetic protocol messages and require no accounts.
- [picker.py](../app/iphonedesk/ui/picker.py) handles device selection, Wi-Fi rediscovery and registration prompts.
- [widgets.py](../app/iphonedesk/ui/widgets.py) contains the device list, setup steps, title bar and dialogs. [style.py](../app/iphonedesk/ui/style.py) defines the icons, palette and Qt style sheet.
- [keyboard.py](../app/iphonedesk/ui/keyboard.py) maps Windows keys and handles IME composition. [screen.py](../app/iphonedesk/ui/screen.py) paints frames and maps mouse and wheel events to iPhone gestures.
- [connection.py](../app/iphonedesk/connection.py) resolves one selection at a time. A cancellation, device switch or Windows session lock invalidates late replies. The worker closes the old tunnel before accepting the next request.
- [engine.py](../app/iphonedesk/engine.py) runs the connection worker and coordinates stream startup and cleanup.
- [inputs.py](../app/iphonedesk/inputs.py) gives each shared screen its own queue for mouse, keyboard and local commands. Only the current queue can acknowledge a draft or request input recovery.
- [recovery.py](../app/iphonedesk/recovery.py) separates an interrupted video service from a lost device connection. [Recovery tests](../tests/test_recovery.py) check retry cancellation, identity and stale-frame isolation.
- [Media controls](../app/iphonedesk/ui/media.py) send requests to [one media session](../app/iphonedesk/media/session.py) per share. [Capture](../app/iphonedesk/media/capture.py) bounds the replay buffer. [Movie](../app/iphonedesk/media/movie.py) uses a millisecond clock shared with [diagnostics](../app/iphonedesk/media/diagnostics.py). [Audio](../app/iphonedesk/media/audio.py) uses the system output service and Windows waveOut. Test [files](../tests/test_capture.py), [playback](../tests/test_audio.py) and [menus](../tests/test_media_ui.py) offline.
- [video.py](../app/iphonedesk/video.py) groups incoming packets and schedules keyframe requests. It distinguishes a still image from a failed stream and checks sender reports before allowing input on an older frame.
- [picture.py](../app/iphonedesk/device/picture.py) decodes HEVC, detects padding, scales frames to physical pixels and tracks motion for detail refresh.
- [cli.py](../app/iphonedesk/commands/cli.py) implements CLI and MCP over stdio. Within the current Windows logon, [local_pipe.py](../app/iphonedesk/commands/local_pipe.py) verifies a signature over a fresh challenge, process ID, client mode and command body on every request. [control.py](../app/iphonedesk/commands/control.py) checks the approved client, grant, five-minute deadline, session, frame and one-use view before queuing an action. Tests use randomized pipe names and a fake phone.
- [clipboard.py](../app/iphonedesk/device/clipboard.py) reads PC content on explicit commands and listens for new copies only while the selected phone permits it. It tracks the app’s own writes and checks the Windows clipboard sequence before replacing anything.
- [link.py](../app/iphonedesk/device/link.py) manages the USB connection, display service, input and pasteboard.
- [pairing.py](../app/iphonedesk/device/pairing.py) listens for one iPhone on the chosen private IPv4 address. It publishes the library’s record after code entry and PC approval, preserving existing records. A manual Wi-Fi connection can prepare a missing developer image once and verify the same phone again. Discovery, status checks and automatic retries skip installation.
- [wifi_address.py](../app/iphonedesk/device/wifi_address.py) keeps optional local IPv4 addresses per phone. A unicast DNS-SD query runs alongside multicast discovery. It asks for one service on the selected subnet and checks the reply against the local pairing record. Tests cover missing replies, changed addresses, unrelated responders, cancellation and private settings.
- [wireless.py](../app/iphonedesk/device/wireless.py) lists trusted USB phones and checks Bonjour advertisements against local registrations. Listing phones leaves saved addresses untouched and opens no tunnels. When several phones are registered, discovery retries missing phones within the same scan deadline. It checks the local route and device identity before starting a Wi-Fi session. It excludes the iPhone USB tether and never falls back to USB.

The app relies on internal APIs in [pymobiledevice3](https://github.com/doronz88/pymobiledevice3/tree/v11.78.1). Test any version change on hardware. Other dependencies include [Qt for Python](https://doc.qt.io/qtforpython-6/), [PyAV](https://pyav.org/) and [Pillow](https://python-pillow.org/).

The [agent-iphone](https://github.com/minpeter/agent-iphone) project inspired the initial experiments. iPhoneDesk runs without its executable. iPhoneDesk uses [GPL-3.0-or-later](../LICENSE).
