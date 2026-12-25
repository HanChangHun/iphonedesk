# Usage statistics and connection reports

[한국어](CONNECTION_STATS.ko.md) · [Usage](USAGE.md) · [Development](DEVELOPMENT.md#environment)

## Sharing statistics

From v2.0.1, the app asks once whether to share usage statistics, the first time your iPhone's screen appears. Nothing is sent unless you agree. You can change your answer any time under **⋯ → Settings → Connection settings → Share usage statistics**.

Once a day, after the iPhone's screen has been visible for at least five minutes, the app sends its version and whether that happened on three or more of the last seven days. `{"version":"2.0.1","regular":true}` is the entire message. Screens, input, clipboard contents and device details are never sent.

Reports go to `https://iphonedesk-activity.ehwjs1915.workers.dev/v1/activity`. If that address changes, sharing stays off until you agree again. The server keeps only daily totals by version, for 30 days. Deleted totals can stay in Cloudflare's [recovery history](https://developers.cloudflare.com/d1/platform/limits/) for up to seven more days. Cloudflare handles the requests and can see your IP address.

Turning sharing off clears the usage time and dates saved on your PC. It can't remove you from totals that were already counted. If the app is forced to close, sharing turns off until you turn it on again.

## Reading the counts

| Column | Meaning |
| --- | --- |
| Active | Installations that showed the iPhone's screen for at least five minutes that day |
| Regular | Active installations that did so on at least three of the seven days ending that day |
| Share | Regular divided by Active |

Days change at midnight UTC. Time in **View only** counts too. Time doesn't count while the window is minimized, the iPhone is locked, Notification Center is open or the video is interrupted.

Only apps with sharing turned on are counted. One person can be counted more than once, for example on two PCs or Windows accounts, in both the installed and portable apps, or after turning sharing off and on again. The same person is also counted again each day, so adding up daily totals doesn't give you the number of users.

## Try the chart without an iPhone

Run this in PowerShell from the project folder to open a report made from sample numbers.

```powershell
$demo = Join-Path $env:TEMP "iPhoneDesk-demo-$(Get-Date -Format yyyyMMdd-HHmmss).html"
py -3.13 -B tools\connection_stats.py demo --html $demo
Invoke-Item -LiteralPath $demo
```

## Try the source app

Quit any running copy of iPhoneDesk and prepare the [development environment](DEVELOPMENT.md). The trial stays on your PC and sends nothing to the internet.

```powershell
$db = Join-Path $env:LOCALAPPDATA 'iPhoneDesk-activity-trial.sqlite'
.\.venv\Scripts\python.exe -B tools\connection_stats.py trial $db
```

1. Open **⋯ → Settings → Connection settings → Share usage statistics → Show details**. Check that the address is `http://127.0.0.1` and click **Agree**.
2. Connect an iPhone and keep its screen visible for more than five minutes.
3. Choose **⋯ → Quit** to see the day's result in PowerShell.

You have to agree again every time you run the trial. Results stay in the `$db` file, so delete it when you no longer need it.

## Review daily activity

Continue in the same PowerShell window as the trial.

```powershell
$chart = Join-Path $env:LOCALAPPDATA "iPhoneDesk-activity-$(Get-Date -Format yyyyMMdd-HHmmss).html"
py -3.13 -B tools\connection_stats.py report $db --days 7 --html $chart
Invoke-Item -LiteralPath $chart
```

`--days` takes 1 to 30. Leave out `--html` to print only in the terminal, and add `--by-version` to split the terminal output by app version.

## Diagnostic codes

These codes appear in **⋯ → Settings → Connection settings → Connection report**. `Last` is the most recent result, written as action / step / result, for example `wifi / tunnel / timeout`. `Last error` is the last connection that failed and appears only when it differs from `Last`. The app never sends this report anywhere.

| Code | What to check |
| --- | --- |
| `not_checked` / `not_found` | The search hasn't finished or didn't find a phone. |
| `trust_required` | Connect over USB and trust this PC on the iPhone. |
| `unlock_required` | Unlock the iPhone and try again. |
| `timeout` / `usb_read` | Unlock the iPhone and check that Apple Devices sees it. |
| `usb_service` / `device_mismatch` / `not_iphone` | Check the USB service, the phone you selected or the device type, respectively. |
| `not_registered` / `pairing_unavailable` | Check that the phone is registered for Wi-Fi and still paired. |
| `network_unavailable` / `offline` | Check the PC's network and unlock the iPhone. |
| `developer_mode_off` / `ios_unsupported` | Check Developer Mode and the iOS version. |
| `not_added` | Select the iPhone and click **Add iPhone to this PC**. |
| `media_busy` | The iPhone's camera or microphone is in use. Stop using it and connect again. |
| `link_lost` / `no_frame` | The connection dropped or no picture arrived. Unlock the iPhone, check the cable or network and connect again. |
| `ios_version_unknown` / `not_ready` | Reconnect the iPhone and follow the message in the app. |
| `cancelled` / `error` | You cancelled the connection, or it failed for another reason. Include the line in your report. |
| `find` / `check` / `tunnel` / `developer_image` / `register` / `add` | Steps before sharing starts: finding and checking the phone, opening the connection, preparing Apple's developer image, registering for Wi-Fi and adding the phone. |
| `open_stream` / `first_frame` | The app was starting screen sharing or waiting for the first picture. The result is at the end of the line. |

Paste only the lines you need into a public issue. Don't attach [diagnostic ZIPs](USAGE.md#recording-and-diagnostics) or settings files.

## Local receiver

Use `serve` to test only the receiving end. Pass `--allow-version` once for each app version it should accept. It's for testing, so don't expose it to the internet. For the real server, see the [operator guide](../tools/activity/README.md) (in Korean).

If you change what is sent or why, raise the version of the consent setting too so earlier consent no longer counts.
