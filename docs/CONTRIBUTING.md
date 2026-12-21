# Contributing to iPhoneDesk

[한국어](CONTRIBUTING.ko.md) · [Open issues](https://github.com/HanChangHun/iphonedesk/issues) · [Roadmap](ROADMAP.md)

You can write issues and pull requests in English or Korean.

- [Report a bug](https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml) with steps to reproduce it.
- **[Report security issues privately](https://github.com/HanChangHun/iphonedesk/security/advisories/new).** Keep details out of public issues and pull requests.
- For a typo or a small bug fix, open a pull request against `main` from [your fork](https://github.com/HanChangHun/iphonedesk/fork).

## When to discuss a change first

Discuss [new features](https://github.com/HanChangHun/iphonedesk/issues/new?template=feature.yml) with a maintainer before coding. Do the same for changes to device access, dependencies, installation, updates or build and release permissions. Link the discussion in your pull request.

## Check your change

For **docs and translations**, preview both languages on GitHub and check the links.

To **run the tests without an iPhone**, open PowerShell in the project folder on Windows x64 with Python 3.13. The first setup needs internet access.

```powershell
.\app\Setup.cmd
.\.venv\Scripts\python.exe -B tools\verify.py
```

You can also [run a single test suite](DEVELOPMENT.md#offline-checks) or [check a feature on an iPhone](REVIEW.md).

## Send a pull request

Keep each pull request focused on one problem. In the [template](../.github/pull_request_template.md), explain what changed, what you tested and what you observed. Mention anything you couldn't check. Remove personal data, pairing files and credentials from the diff.

Only contribute work you can share under [GPL-3.0-or-later](../LICENSE). Keep third-party notices intact.
