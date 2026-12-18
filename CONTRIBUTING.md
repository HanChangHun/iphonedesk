# Contributing to iPhone Desk

[한국어](CONTRIBUTING.ko.md) · [Roadmap](ROADMAP.md) · [Development guide](docs/DEVELOPMENT.md)

We develop iPhone Desk here on `main`. Anyone can propose a fix in English or Korean. You can read the source, build the app, and run the offline tests without a private repository, a signing key, or a physical iPhone.

## Pick a first task

Browse [open good first issues](https://github.com/HanChangHun/iphonedesk/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22). Each one names the files to read and a way to check the result. If someone has already started, ask how to help or pick another issue. A short comment about what you plan to try helps avoid duplicate work.

| If you have… | You can start with… |
| --- | --- |
| A browser | Improve an explanation, test a link, or compare the [English](README.md) and [Korean](README.ko.md) instructions. GitHub’s editor can open a pull request from your fork. |
| Windows x64 and Python 3.13 | Exercise the simulated phone, UI, installer, or update tests. |
| A compatible iPhone | Confirm a specific behavior on hardware using the [test checklist](docs/REVIEW.md). Start with Calculator and avoid sensitive information. |

For a small fix, open a pull request directly. For a new feature or a change to pairing, input permissions, or update behavior, [start a discussion in an issue](https://github.com/HanChangHun/iphonedesk/issues/new/choose) so people can review the trade-offs first.

## Run a test

Fork [HanChangHun/iphonedesk](https://github.com/HanChangHun/iphonedesk/fork), clone your fork, and open PowerShell in the project root. Create a branch from the current public `main`. The branch name below is an example.

```powershell
git switch -c fix/short-description
.\Setup.cmd
.\.venv\Scripts\python.exe -B -m unittest test_commands.ProtocolTests
```

Setup needs internet access the first time. It creates a local environment and verifies the pinned downloads. You can run the example with the phone unplugged. Run the closest tests for your change, then the full offline suite when possible.

```powershell
.\.venv\Scripts\python.exe -B tools\verify.py
```

For video changes, add `--soak` for a minute of synthetic frames. The [module map](docs/DEVELOPMENT.md#code) connects each feature to its implementation. For documentation or [website changes](docs/DEVELOPMENT.md#website), preview the affected pages and check both languages. The [English](https://hanchanghun.github.io/iphonedesk/) and [Korean](https://hanchanghun.github.io/iphonedesk/ko/) pages work in a browser. A documentation fix does not require Python.

## Send a pull request

1. Keep the change focused. Add a regression test for a bug, or explain how to reproduce it.
2. Check `git status --short`. This project tracks new files selectively to protect personal data. If a new file is missing, run `git check-ignore -v -- PATH` and review a narrow exception in [the ignore rules](.gitignore).
3. Stage only the intended files. Read `git diff --cached` and run `git diff --cached --check` before committing.
4. Target `HanChangHun/iphonedesk:main`. Describe the user-visible effect, link the issue, and list the checks you ran. Distinguish simulated tests from a real USB or Wi-Fi session. A draft is welcome if you want feedback.

Use fictional data for test fixtures and screenshots. Omit device names, addresses, identifiers, pairing records, clipboard text, personal captures, and signing material. Report security concerns [privately](https://github.com/HanChangHun/iphonedesk/security/advisories/new) as described in [SECURITY.md](SECURITY.md).

Contributions are distributed under [GPL-3.0-or-later](LICENSE). Include only work you have the right to contribute and preserve third-party notices.
