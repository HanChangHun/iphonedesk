# Developing iPhoneDesk

[README](../README.md) · [한국어](DEVELOPMENT.ko.md) · [Usage](USAGE.md) · [Contributing](CONTRIBUTING.md) · [Roadmap](ROADMAP.md)

## Environment

You need Windows x64 and Python 3.13. Run [app/Setup.cmd](../app/Setup.cmd) to create `.venv` and install the packages in [requirements.txt](../requirements.txt). Start the app with `app\iPhoneDesk.cmd`. Every command in this guide runs in PowerShell from the project folder.

When you run from source, device registrations and settings are saved in the project folder.

Edit package versions and hashes only in `requirements.txt`. Builds ship the list as `app/requirements.lock`. The updater looks for that name, so don't change it.

## Offline checks

```powershell
.\.venv\Scripts\python.exe -B tools\verify.py
# Repeat the checks with a minute of generated video.
.\.venv\Scripts\python.exe -B tools\verify.py --soak
```

[The verifier](../tools/verify.py) uses mock devices and generated video, so you don't need an iPhone. To run one suite, name a module from [tests/](../tests/), as in `.\.venv\Scripts\python.exe -B -m unittest tests.test_picker`.

Run [the repeat tap benchmark](../tools/bench_repeat.py) with `python tools/bench_repeat.py --taps 100` to compare a one-second interval with the default. Use `--live readers` to compare ways to read the same generated counters. The `--live report` and `--live stop` modes each run one Korean request with and without a secondary model, recording a series of scores or stopping at a threshold. **The live modes consume real Codex quota.** Totals include cached input and secondary model tokens. The benchmark automatically accepts the review and uses a simulated phone with no chat history.

`--soak` pauses the video for 2.6 seconds to check that input stops and then recovers. It says nothing about Wi-Fi performance. With `QT_QPA_PLATFORM=offscreen`, tests that need a real Windows window are skipped.

When you add an app module, list it in both [.gitignore](../.gitignore) and [APP_MODULES](../app/support.py). Otherwise it won't ship and the setup tests fail. New tests and docs need an entry in `.gitignore` too.

## Versioning

Before the first release candidate (RC), review all changes since the latest stable release. Group related improvements and choose one version based on the change with the greatest impact on users. Documentation-only changes leave the app version unchanged.

| Release | When to use it | Example after `3.1.4` |
| --- | --- | --- |
| Patch | Fixes, performance or reliability improvements, and refinements to existing features such as button layout or settings | `3.1.5` |
| Minor | A new capability, such as unlocking an iPhone from the PC, that preserves existing workflows | `3.2.0` |
| Major | A compatibility break that requires users to pair devices again, migrate data or change CLI or MCP calls | `4.0.0` |

Give a one-line reason for the version in the release commit. For a minor release, name the new task. For a major release, explain what breaks and what users need to do.

Publish the RC as a GitHub pre-release for testing. For example, if you find a bug in `3.1.5-rc.1`, fix it and increment only the RC number to `3.1.5-rc.2`. After verification, drop the suffix and release `3.1.5`. Never change or reuse a published version or tag.

## Build the Windows installer

You also need the 64-bit .NET Framework C# compiler. No signing key is needed. The installer goes in `.build/<version>/installer/`. The builder reuses the runtime and wheel manifest in `.build/cache/`.

Git ignores `.build/`. Both builders accept subfolders of `.build/` or paths outside the checkout. To rebuild the same version, use `--out` to specify a folder that doesn't exist yet. When dependencies change, you can use `--cache` and `--wheels` to select fresh caches. Keep signing keys and backups outside the checkout.

```powershell
.\.venv\Scripts\python.exe -B tools\build_release.py
```

On an upgrade, [Setup](../tools/bootstrap.py) verifies and reuses the previous version's libraries. If you change dependencies, do a clean install, review the new list with `package_inventory` and update `REUSE_HASH`.

Don't change the format of `update.json` or the original key behind `update.sig`. Older installations use them to check updates. The issue and expiry times and the release-key generation are signed separately in `update-proof.json`. See [how to verify a signature](SECURITY.md#verify-the-first-download).

If you distribute a fork, set your own project in [updates.py](../app/iphonedesk/updates.py) and your own public key in [update_key.py](../app/iphonedesk/update_key.py), and keep updates off until you do. Never use publisher key files in builds or tests.

### Saving a publisher passphrase

On a publishing PC, `.\.venv\Scripts\python.exe tools\sign_release.py --remember-passphrase pinned` saves the signing passphrase in Windows Credential Manager for later `--sign` runs. Other programs under the same account can read it too.

`--forget-passphrase pinned` removes it. To save or remove the passphrase for a delegated release key, use `release` instead of `pinned`, and register the new passphrase after each rotation. Restoring a backup or rotating a key always asks you to type the passphrase.

## Portable review build

The portable build goes in `.build/<version>/portable/`. Skip the download if `.build/wheels/` already contains the current set of locked wheels. Replace `2.4.1` in the examples with the version you're building.

```powershell
py -3.13 -m pip --isolated download --require-hashes --only-binary=:all: -r requirements.txt --dest .\.build\wheels
py -3.13 -B tools\build_portable.py
& '.\.build\2.4.1\portable\iPhoneDesk\runtime\python.exe' -I -B tools\verify.py --soak
```

[The builder](../tools/build_portable.py) writes a ZIP and a `.zip.sha256` file. Your settings, pairings and Apple developer images stay out of the archive.

A ZIP for your own review needs no signature. To publish one, keep the two files in the same folder on a trusted publishing PC and sign the ZIP. Change the version to match your build.

```powershell
$zip = '.\.build\2.4.1\portable\iPhoneDesk-2.4.1-Portable-x64.zip'
.\.venv\Scripts\python.exe -I -B tools\sign_release.py --sign-portable $zip
.\.venv\Scripts\python.exe -I -B tools\sign_release.py --verify $zip
```

Upload the ZIP, the checksum and the new `portable-update.json` together. Starting with 3.0, the portable app checks the signature and compares the ZIP size and SHA-256 on GitHub with this record.

In the release notes, list the installer first and say that the portable ZIP has to be updated by hand. Name the files like `iPhoneDesk-2.0.1-Setup-x64.exe` and `iPhoneDesk-2.0.1-Portable-x64.zip`.

### Publish a preview

Write the version like `3.1.4-rc.1`, then build and sign it like any other release. Publish it on GitHub as a pre-release. Only PCs with **Get preview versions** on or a preview installed are offered the update. Leave `main` alone until the final release, so that the docs and download links match the public version. Give the site check the current public version with `--published-version`.

## Demo assets

The demo videos are drawn from the app's real controls with sample screens and a scripted cursor, so you don't need an iPhone. Never use a recording of someone's own screen. Run these scripts with `.\.venv\Scripts\python.exe`.

| Command | Output |
| --- | --- |
| `tools\demo.py` | README GIFs, posters and [device pickers](devices.en.png) in both languages |
| `tools\demo.py --poster-only` | Only the posters and device pickers |
| `tools\demo.py --readme` | [English GIF](controls.en.gif), [Korean GIF](controls.ko.gif) and their posters |
| `tools\demo.py --site-video` | [English MP4](site/controls.en.mp4), [Korean MP4](site/controls.ko.mp4) and their posters using the project's PyAV dependency |
| `tools\demo_ai.py` | The AI chat examples in `docs/site/ai/`. Needs FFmpeg. `--posters-only` renders just the stills, and `--language ko` just Korean. |

After editing the main demo, run both `--readme` and `--site-video`. Both use the same scenes and update the [English](overview.en.png) and [Korean](overview.ko.png) posters. Add `--language en` or `--language ko` to render one language. Use `--out` with a separate folder to preview the files before replacing them.

If the website video changes, adjust the device outlines on both pages to match. The prompts in the AI examples must match in the demo code and on the website.

## Website

GitHub Pages publishes `docs/` from `main` with no build step. The [English](index.html) and [Korean](ko/index.html) pages share the same [styles](site/style.css) and [video controls](site/site.js). Keep file links relative.

```powershell
py -3.13 -B tools\verify_site.py
py -3.13 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

The first command checks that the download links match the app version. While you're preparing an unpublished version, pass the current public one, for example `--published-version 2.0.1`.

Then open `http://127.0.0.1:8000/` and `http://127.0.0.1:8000/ko/` and try the video, the AI examples, the FAQ and the language switch. If you switch languages with an answer open, the same one should open on the other page. Repeat on a narrow screen and with reduced motion.

The font is a subset of [Wanted Sans v1.0.3](https://github.com/wanteddev/wanted-sans/tree/v1.0.3) ([SIL Open Font License](site/wanted-sans-OFL.txt)). If you add Korean characters the subset doesn't have, install FontTools and Brotli, download the [original variable font](https://github.com/wanteddev/wanted-sans/blob/v1.0.3/packages/wanted-sans/fonts/variable/WantedSansVariable.ttf) and rebuild the subset.

```powershell
py -3.13 -m fontTools.subset WantedSansVariable.ttf --unicodes="U+0020-007E,U+00A0-00FF,U+2000-206F,U+2190-21FF" --text-file=docs/ko/index.html --flavor=woff2 --name-IDs="*" --name-languages="*" --no-recalc-timestamp --output-file=docs/site/wanted-sans.woff2
```

## Checks with a phone

Follow [the setup guide](../README.md#get-started) and connect your own iPhone. These commands print the number of media sessions without starting one.

```powershell
.\.venv\Scripts\python.exe app\probe.py
# After Wi-Fi registration, check the LAN path with the cable unplugged.
.\.venv\Scripts\python.exe app\probe.py --wifi
```

If you have more than one iPhone, select the phone in the app and click **Check sharing** instead. The [review guide](REVIEW.md) lists what to try by hand.

## Code

| Location | Contents |
| --- | --- |
| [app/](../app/) | App `desk.py`, CLI `deskctl.py`, status probe `probe.py`, version and list of shipped files `support.py` |
| [app/iphonedesk/](../app/iphonedesk/) | Connection `connection.py`, sharing `engine.py`, input queue `inputs.py`, unlocking with a passcode `unlock.py`, incoming video `video.py`, updates `updates.py`, Codex `chat.py`, Claude Code `claude.py`, attachments `attachments.py` and `documents.py` |
| [app/iphonedesk/ui/](../app/iphonedesk/ui/) | Main window `window.py`, device picker `picker.py`, screen and mouse `screen.py`, keyboard `keyboard.py`, menu language `language.py`, chat panel `chat.py`, formatted replies `chat_text.py`, attachment display `chat_files.py` |
| [app/iphonedesk/device/](../app/iphonedesk/device/) | USB and screen sharing `link.py`, Wi-Fi discovery `wireless.py` and `mdns.py`, Wi-Fi registration and recovery `pairing.py`, clipboard `clipboard.py`, video decoding `picture.py` |
| [app/iphonedesk/commands/](../app/iphonedesk/commands/) | CLI and MCP `cli.py`, local pipe `local_pipe.py`, permission checks `control.py`, tools for AI chat `chat.py`, PC folder tools `files.py`, web search `web.py` |
| [app/iphonedesk/media/](../app/iphonedesk/media/) | Screenshots, recording, diagnostic log, sound |
| [tests/](../tests/) | Offline tests. Mock windows and frames are in `fixtures.py`. |
| [tools/](../tools/) | Checks and build tools, C# source for the launchers and installer |

### Rules to keep when changing code

- Once the user cancels, switches devices or locks Windows, throw away any reply that arrives late. The old tunnel has to close before the next request runs. (`connection.py`)
- Each share gets a new input queue, and only the current queue may mark text as sent. (`inputs.py`)
- A still screen and a dead stream aren't the same thing. If the last frame is old, accept input only when the sender's count matches what was received. (`video.py`)
- Searching for devices never changes saved addresses or opens a tunnel. A Wi-Fi connection checks the device signature against the enrolled key, verifies the device identifier and never falls back to USB. (`wireless.py`, `wifi_trust.py`)
- An iPhone with its screen off can go silent for seconds. A click on **Use Wi-Fi** therefore tries the same address again for up to 8 seconds, and only a wrong signature rules one out. After that, the app searches or connects again only when the user asks. The last address that answered is kept in memory only and tried first. (`wireless.py`, `picker.py`)
- Search through Windows instead of opening the mDNS port in the app. Each version runs from a new path, so an open port would bring up the firewall prompt after every update. (`mdns.py`)
- Protect Wi-Fi keys with DPAPI for the current Windows account. A failed registration must leave the existing key in place. If registration is interrupted, remove only what that attempt added. (`pairing.py`)
- Prepare the developer image only when the user starts a connection. (`connection.py`)
- Every local command is checked again for its signature, approved tool, five-minute limit and sharing state. Input also needs control permission and a valid one-use screen ID, and it goes through the normal input queue. (`local_pipe.py`, `control.py`)
- Codex and Claude Code may reach the iPhone only with the permission issued to the current chat. The process that looks up models never receives chat content.
- AI chat requires individual approval for typing, Return, and every tap or swipe after typing in the same task, unless the user allowed that action for the chat or chose **Allow full access**. Per-chat choices are never saved. Cancel the request if the screen or permission changes during review. (`commands/chat.py`, `ui/chat_review.py`)
- PC folder tools follow every link in a path, then check on each call that it is still inside the chosen folder. They refuse hidden items, protected folders, scripts, AI instruction files and code that Obsidian plugins run, and have no way to delete a file. Stopping a task also cancels any save that hasn't happened yet. Local commands and MCP don't get them. (`commands/files.py`)
- Web search starts a separate CLI that has only a search tool and sends it only the query and the date. Codex has no option to leave out a global `AGENTS.md`, so it is told to ignore it. Only the sign-in values are taken from the user's `config.toml`, and there is no search if it names another model service. The chat that controls the iPhone never gets a web tool. Codex uses OpenAI's search index (`cached`) rather than the live mode, so it can't send information to an arbitrary address. An answer given without an actual search is discarded. (`commands/web.py`)
- Read attached documents by running `documents.py` as a separate process. It gets the contents, never a path. Pictures are encoded again, which removes their metadata. Never save a path or the contents in the chat history. (`attachments.py`)
- Turn the Markdown of a reply into text and formats directly. Never interpret HTML or images, and allow only `http` and `https` links. (`ui/chat_text.py`)
- A message sent during a task is saved to the chat only after the AI reports reading it. If the task stops, it goes back to the message box. (`chat.py`, `claude.py`, `ui/chat.py`)
- Change the model and effort in the running session. A fresh AI session gets up to 40 recent messages and selected older exchanges marked by author. The 24,000-character limit on restored text includes up to 2,400 characters of older excerpts across all turns. Replies may quote the iPhone screen, so treat the record as untrusted background only. On a provider switch, save the start of the agreed recent history in `sessions.context_start` and exclude everything before it from restoration. (`chat.py`, `chat_context.py`, `chat_history.py`)
- Folding the chat doesn't stop a running task. End the AI process and iPhone access as soon as the last task ends. Open the chat again when something needs approval. (`ui/chat.py`)
- Read the PC clipboard only when the user copies or pastes. Pause auto-copy from the AI's first input until its task ends, at most 60 seconds after its last input. For a local tool, pause it for 15 seconds after each input. Accept only new copies after that. (`clipboard.py`, `control.py`)
- Check the types on the iPhone clipboard before asking for content. Reading a formatted item as a whole can block the iPhone's clipboard for about a minute. Do it only when plain text isn't the first type, and not again in the same share for a kind that really got stuck. (`clipboard.py`)
- Only the passcode sheet may start an unlock. Before every key, check that it's the same share and ask the iPhone if it's still locked, and never retry. Keep the passcode out of files, logs and error text. (`unlock.py`, `ui/passcode.py`)
- Recordings and diagnostic logs share one millisecond clock. In `timeline.jsonl`, `ms` is the time since the video started, and `fps` and `preview_skipped` count the pictures decoded and skipped in the previous second. (`media/`)
- Don't change the identifiers used for update signatures, Windows credentials or local commands. PCs upgraded from 1.x also keep their install path and launcher.

The app uses internal [pymobiledevice3](https://github.com/doronz88/pymobiledevice3/tree/v11.78.1) APIs, so test any version change on a real phone. Early experiments drew on [agent-iphone](https://github.com/minpeter/agent-iphone).
