# Usage statistics and connection reports

[한국어](CONNECTION_STATS.ko.md) · [Usage](USAGE.md#connection-report) · [Development](DEVELOPMENT.md#environment)

Releases through v2.0.0 send no usage statistics. Later builds can send reports only with a configured destination and your explicit consent. The trial commands below run on this PC alone.

## Sharing statistics

When the first working iPhone video appears, a configured build asks once whether to share statistics. Declining or closing the prompt prevents another automatic invitation for that profile. You can change your choice in **⋯ → Connection settings → Share usage statistics**. Reports go only to the destination shown under **Show details**. In v2.0.1 this is `https://iphonedesk-activity.ehwjs1915.workers.dev/v1/activity`. A new destination requires fresh consent.

Cloudflare Workers processes HTTPS requests and can see your IP address. A short-lived rate limit restricts bursts of requests. D1 stores only aggregate counts by UTC day and version. A daily cleanup at midnight UTC removes counts outside the last 30 days. On the Free plan, [recovery history](https://developers.cloudflare.com/d1/platform/limits/) may retain deleted totals for up to seven more days. There is no individual report viewer. See the [operator and private dashboard guide](../tools/activity/README.md).

## Reading the counts

| Column | Meaning |
| --- | --- |
| Active | Profiles with at least five minutes of visible iPhone video that day while opted in. |
| Regular | The subset of active profiles that reached five minutes on at least three of the seven days ending on that date. |
| Share | Regular divided by Active for the same day. The chart shows `-` when there were no reports. |

Days start at midnight UTC. Two minutes in the morning and three in the afternoon qualify once if they fall in the same UTC day. A profile with five minutes each on Monday, Wednesday and Friday contributes to both counts on Friday. A profile last used on Thursday contributes to neither count on Friday.

View only and valid still video count. Hidden or minimized windows, the Lock Screen, Notification Center, interrupted video and fallback screenshots are excluded. The app samples display state roughly once a second and skips gaps over 2.5 seconds and intervals across sessions. It cannot tell whether anyone is watching.

The daily limit applies to one settings profile per edition. Installed and portable copies have separate counters. Using several PCs or accounts, or clearing settings, can count one person more than once. Turning sharing off clears local progress. Opting back in and qualifying again that day can produce another report. People who share a profile can count as one. Summing daily totals cannot give a unique user count. Only reports received from consenting profiles are included.

## Try the chart without an iPhone

Run this from the project root in PowerShell. `demo` uses six days of example totals and four synthetic reports for today, two of which qualify as regular. The temporary receiver and database disappear when the command finishes.

```powershell
$demo = Join-Path $env:TEMP "iPhoneDesk-demo-$(Get-Date -Format yyyyMMdd-HHmmss).html"
py -3.13 -B tools\connection_stats.py demo --html $demo
Invoke-Item -LiteralPath $demo
```

## Try the source app

Quit any running copy of iPhoneDesk. Prepare the [development environment](DEVELOPMENT.md) and choose a private location outside the repository for the database.

```powershell
$db = Join-Path $env:LOCALAPPDATA 'iPhoneDesk-activity-trial.sqlite'
.\.venv\Scripts\python.exe -B tools\connection_stats.py trial $db
```

1. Open **⋯ → Connection settings → Share usage statistics → Show details** to review the fields and destination. The trial uses `http://127.0.0.1` on a temporary port. Only time after **Agree** counts.
2. Connect an iPhone and keep the video visible for just over five minutes. Choose **⋯ → Quit** or right-click the system tray icon and choose **Quit** to see daily totals in PowerShell. Reconnecting that day produces no additional report.
3. The receiver stays active while the app is in the tray. Quitting stops the receiver and ends trial consent. Opt in again on the next run to resume the minutes and qualifying days saved in this checkout. Keep using the same database.
4. Turning **Share usage statistics** off stops counting and clears your local progress and qualifying days. It cannot recall a request already being sent or change earlier aggregates. The database and exported charts are separate. Delete them after quitting the app when you no longer need them.

## Review daily activity

```powershell
$chart = Join-Path $env:LOCALAPPDATA "iPhoneDesk-activity-$(Get-Date -Format yyyyMMdd-HHmmss).html"
py -3.13 -B tools\connection_stats.py report $db --days 7 --html $chart
Invoke-Item -LiteralPath $chart
```

Choose 1 to 30 days including today with `--days`. Add `--by-version` to split the console table by version. Omit `--html` and its path for console output alone. The standalone chart shows all versions combined for each day at export time and makes no network requests. Existing files are never overwritten. Add `--lang ko` for Korean labels.

## Storage and delivery

- The local usage entry in `window.ini` holds a reference day, today's progress capped at five minutes and seven daily qualification bits. The window advances on day changes while enabled and on the next opt-in. An unexpected exit can lose up to about 30 seconds of progress.
- Once the profile qualifies, the app saves the daily marker first. It then sends the version and one regular-use flag to the [Worker](../tools/activity/worker.mjs) or [local receiver](../tools/connection_stats.py) at `POST /v1/activity`. A sample body is `{"version":"2.0.1","regular":true}`. Failed deliveries are never retried.
- The local receiver stores two counts by UTC receipt day and version in SQLite. It keeps no individual records, identifiers, precise timestamps, IP addresses or request bodies. There is no HTTP read endpoint. Startup and new writes remove rows outside the last 30 days. Files persist while the receiver is stopped. The report command opens the database read-only.
- Past consent to connection counts and earlier aggregates are excluded. Connection attempts and failure reasons remain in the manual **Connection report** below. No screen, input, clipboard, device details or diagnostic report enter usage statistics.

## Diagnostic codes

Open **⋯ → Connection settings → Connection report** before closing the app. `Last` shows the most recent outcome. `Last error` keeps the previous connection failure visible after success or cancellation. Scan results reflect the latest completed scan. The app never uploads this text.

| Code | What to check |
| --- | --- |
| `not_checked` / `not_found` | The scan has not finished or no phone was found. |
| `trust_required` | Check that the iPhone trusts this PC over USB. |
| `unlock_required` | Unlock the iPhone on the device and try again. |
| `timeout` / `usb_read` | The response took too long or device details could not be read. Unlock the phone and check Apple Devices. |
| `usb_service` / `device_mismatch` / `not_iphone` | Check the USB service, device selection or device type respectively. |
| `not_registered` / `pairing_unavailable` | Register for Wi-Fi or check the pairing for the affected transport. |
| `network_unavailable` / `offline` | Check the PC network and phone reachability. |
| `developer_mode_off` / `ios_unsupported` | Check Developer Mode or the supported iOS version. |
| `open_stream` / `first_frame` | The app was starting the display service or waiting for video. Read the result at the end of the line. |

Paste only the relevant lines into a public issue. Leave out settings files and [recording ZIPs](USAGE.md#recording-and-diagnostics), which contain video.

## Local receiver

Use `serve` to test just the receiver on this PC. Supply `--allow-version` once per accepted version. Starting the receiver does not configure an app. Other local programs can submit synthetic results.

Keep this development server off the internet. The local trial requires approval on each run. Change the consent preference key when changing fields or purpose.

A build configured with an external receiver can remember consent after a clean exit with sharing enabled. It saves the destination in preferences and creates an empty file in the temporary folder. The app generates a fresh file name each time and never sends it to the receiver. On the next launch, counting resumes only if the destination matches and the app removes both the file and the saved permission. If the file is missing or preferences cannot be saved, sharing stays off.
