# Contributing to iPhoneDesk

[한국어](CONTRIBUTING.ko.md) · [Open issues](https://github.com/HanChangHun/iphonedesk/issues) · [Roadmap](ROADMAP.md)

Issues and pull requests are welcome in English or Korean.

- [Report a bug](https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml) with the steps that led to it.
- **[Report security issues privately](https://github.com/HanChangHun/iphonedesk/security/advisories/new).** Don't put the details in a public issue or pull request.
- Typos and small fixes don't need an issue. Open a pull request against `main` from [your fork](https://github.com/HanChangHun/iphonedesk/fork).

## When to discuss a change first

Before building a [new feature](https://github.com/HanChangHun/iphonedesk/issues/new?template=feature.yml), open an issue so we can agree on the scope. Do the same for changes to device access, dependencies, installation, updates or build and release permissions. Link the issue in your pull request.

## Check your change

If you changed docs or translations, preview both languages on GitHub and click through the links.

You can test code without an iPhone. On Windows x64 with Python 3.13, open PowerShell in the project folder and run the commands below. The first setup needs internet access.

```powershell
.\app\Setup.cmd
.\.venv\Scripts\python.exe -B tools\verify.py
```

You can also [run a single test suite](DEVELOPMENT.md#offline-checks) or [check a feature on an iPhone](REVIEW.md).

## Send a pull request

Stick to one problem per pull request. In the [template](../.github/pull_request_template.md), say what you changed and how you tested it. Make sure no personal data, pairing files or credentials ended up in the diff.

Only contribute work you're allowed to release under [GPL-3.0-or-later](../LICENSE), and keep third-party notices intact.
