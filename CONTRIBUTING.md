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

## When to discuss a change first

**Report suspected vulnerabilities [privately](https://github.com/HanChangHun/iphonedesk/security/advisories/new).** Keep the report and its details out of public issues and pull requests. See [SECURITY.md](SECURITY.md).

You can submit a focused, low-risk fix directly. For a new feature or a sensitive change, discuss the scope with a maintainer in an existing issue or [open a proposal](https://github.com/HanChangHun/iphonedesk/issues/new/choose) before implementation. Link that discussion in the pull request.

- **Device access** covers pairing, Wi-Fi discovery, lock and view-only safeguards, and permissions for input, screen capture, clipboard sync or local commands (CLI and MCP).
- **Software delivery** covers dependency changes, installation, automatic updates, signature verification and the permissions of build or release workflows.

For sensitive changes, explain who gains access, what the app will trust and how it should respond if permission is denied or verification fails.

## What reviewers need

Even a one-line change should identify a concrete problem and show how someone else can verify the result. Keep unrelated cleanup separate.

| Change | What to include |
| --- | --- |
| Fix or feature | Describe what happened before and what happens now. Include a regression test or repeatable steps, the environment and the observed result. |
| Test | Explain what failure it catches and give the command and result. |
| Documentation or translation | Point to the step that was confusing or inaccurate. Name the page, example or link you checked and what you verified. |

For example, the [offline version check](https://github.com/HanChangHun/iphonedesk/pull/5) tests the output and exit code of `deskctl --version` and verifies that the command sends no request to the phone.

Distinguish simulated tests from hardware checks and mention what you could not verify.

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

1. Check [what reviewers need](#what-reviewers-need). Keep each pull request focused on one problem.
2. Check `git status --short`. This project tracks new files selectively to protect personal data. If a new file is missing, run `git check-ignore -v -- PATH` and review a narrow exception in [the ignore rules](.gitignore).
3. Stage only the intended files. Read `git diff --cached` and run `git diff --cached --check` before committing.
4. Target `HanChangHun/iphonedesk:main` and fill out the [pull request template](.github/pull_request_template.md) in English or Korean. Use a draft if you need feedback or help with testing.

Use fictional data for test fixtures and screenshots. Omit device names, addresses, identifiers, pairing records, clipboard text, personal captures, and signing material.

Contributions are distributed under [GPL-3.0-or-later](LICENSE). Include only work you have the right to contribute and preserve third-party notices.
