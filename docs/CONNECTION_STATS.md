# Connection counts and troubleshooting

[한국어](CONNECTION_STATS.ko.md) · [Usage](USAGE.md#connection-report) · [Development](DEVELOPMENT.md#environment)

The current release and normal development builds have no collection endpoint. Run these commands in PowerShell at the project root. The trial stays on this PC and needs no firewall changes.

## Try it without a phone

```powershell
py -3.13 -B tools\connection_stats.py demo
```

Expect four synthetic attempts, two Wi-Fi successes, one Wi-Fi failure and one USB failure. The temporary receiver stops and its database disappears when the demo ends.

## Test with the source app

Close any running copy of iPhone Desk and [set up the source environment](DEVELOPMENT.md). Choose a private database path outside the checkout.

```powershell
$db = Join-Path $env:LOCALAPPDATA 'iPhoneDesk-local-trial.sqlite'
.\.venv\Scripts\python.exe -B tools\connection_stats.py trial $db
```

1. In **⋯ → Connection settings**, confirm **Share connection results** starts off. Earlier attempts stay excluded after you opt in.
2. Review the fields and destination. The trial uses `http://127.0.0.1` on a temporary port. Click **Agree and enable**, then start a connection.
3. Switch sharing off to discard queued results. An upload already in progress may complete. Closing the app stops the receiver and ends consent. Each trial needs a new opt-in.
4. Read the totals in PowerShell. To clear them, delete the chosen database file after the receiver stops.

```powershell
py -3.13 -B tools\connection_stats.py report $db --days 7 --daily
```

`--days` covers 1 to 30 UTC days including today. Omit `--daily` to combine days by version and transport. On startup and on each write the receiver removes rows older than the current 30-day window. The file remains while the receiver is stopped. The report command opens it read-only.

## Interpret the results

Success rate is **successes divided by successes plus failures**. The first decoded frame ready for display counts once, including in view-only mode. A connection that ends before that frame counts as one failure. A later interruption never adds a second result.

The counter excludes discovery, registration, cancellations, superseded selections and automatic retries. Only delivered results from consenting users count. Failed uploads are dropped. One person can make many attempts. These numbers cannot measure unique users, long-term stability or the share of people stuck at discovery.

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

## Receiver limits

The [receiver](../tools/connection_stats.py) accepts only `POST /v1/connections` with the app's exact format, an allowed numeric version, `usb` or `wifi`, and `ok` or `fail`. It increments daily SQLite counters. It stores no individual events, device identifiers, exact times, IP addresses or request bodies. There is no HTTP read endpoint.

Use `serve` to test just the receiver on this PC. Supply `--allow-version` once per accepted version. Starting the receiver does not configure an app. Other local programs can submit synthetic results.

Before considering public operation, decide who runs the service, its destination, retention policy and user notice. Keep this development server off the internet. Review HTTPS, rate limits, proxy and hosting access logs, backup retention and shutdown procedures. Changing the destination requires fresh consent. Change the consent preference key when changing fields or purpose.
