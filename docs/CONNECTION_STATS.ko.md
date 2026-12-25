# 사용 통계와 연결 진단

[English](CONNECTION_STATS.md) · [사용법](USAGE.ko.md) · [개발 환경](DEVELOPMENT.ko.md#개발-환경)

## 통계를 공유하는 경우

v2.0.1부터 처음 iPhone 화면이 나오면 통계를 공유할지 한 번 묻습니다. 동의해야만 보내며, **⋯ → 설정 → 연결 설정 → 사용 통계 공유**에서 언제든지 바꿀 수 있습니다.

하루에 iPhone 화면을 5분 이상 표시하면 그날 한 번 앱 버전과 최근 7일 중 3일 이상 썼는지만 보냅니다. 실제로 보내는 내용은 `{"version":"2.0.1","regular":true}`가 전부입니다. 화면, 입력, 클립보드, 기기 정보는 보내지 않습니다.

받는 곳은 `https://iphonedesk-activity.ehwjs1915.workers.dev/v1/activity`입니다. 주소가 바뀌면 다시 동의할 때까지 공유가 꺼집니다. 서버는 날짜와 앱 버전별 합계만 30일 동안 저장합니다. 지운 합계가 Cloudflare의 [복구용 기록](https://developers.cloudflare.com/d1/platform/limits/)에 최대 7일 더 남을 수 있습니다. 요청을 처리하는 Cloudflare는 접속 IP 주소를 볼 수 있습니다.

공유를 끄면 이 PC에 저장한 사용 시간과 날짜가 지워집니다. 이미 집계된 합계에서는 뺄 수 없습니다. 앱이 강제로 종료되면 공유가 꺼지므로 다시 켜야 합니다.

## 숫자 읽는 법

| 항목 | 기준 |
| --- | --- |
| 오늘 5분 이상 사용 | 오늘 iPhone 화면을 총 5분 이상 표시한 설치 수 |
| 그중 최근 7일에 3일 이상 | 그중 오늘을 포함해 최근 7일 동안 3일 이상 5분을 채운 설치 수 |
| 비율 | 두 번째 수를 첫 번째 수로 나눈 값 |

하루는 UTC 자정, **한국 시각으로 오전 9시**에 바뀝니다. 보기 전용으로 본 시간도 셉니다. 창을 최소화했거나, iPhone이 잠겼거나, 알림 센터가 열렸거나, 영상이 끊긴 시간은 빼고 셉니다.

공유에 동의한 앱만 집계합니다. PC나 Windows 계정이 다르거나, 설치판과 포터블판을 함께 쓰거나, 공유를 껐다가 다시 켜면 한 사람이 여러 번 집계될 수 있습니다. 같은 사람도 날마다 다시 집계되므로 날짜별 수를 더해도 전체 사용자 수가 되지 않습니다.

## iPhone 없이 보고서 확인하기

프로젝트 폴더의 PowerShell에서 실행하면 예시 숫자로 만든 보고서가 열립니다.

```powershell
$demo = Join-Path $env:TEMP "iPhoneDesk-demo-$(Get-Date -Format yyyyMMdd-HHmmss).html"
py -3.13 -B tools\connection_stats.py demo --html $demo --lang ko
Invoke-Item -LiteralPath $demo
```

## 소스판에서 직접 시험하기

실행 중인 iPhoneDesk를 종료하고 [개발 환경](DEVELOPMENT.ko.md)을 준비하세요. 이 시험은 PC 안에서만 동작하고 외부로 아무것도 보내지 않습니다.

```powershell
$db = Join-Path $env:LOCALAPPDATA 'iPhoneDesk-activity-trial.sqlite'
.\.venv\Scripts\python.exe -B tools\connection_stats.py trial $db
```

1. **⋯ → 설정 → 연결 설정 → 사용 통계 공유 → 자세히 보기**에서 주소가 `http://127.0.0.1`인지 확인하고 **동의함**을 누릅니다.
2. iPhone을 연결해 화면을 5분 넘게 표시합니다.
3. **⋯ → 종료**를 누르면 PowerShell에 그날의 결과가 나옵니다.

앱을 켤 때마다 다시 동의해야 합니다. 쌓인 결과는 `$db` 파일에 남으니 필요 없으면 직접 삭제하세요.

## 일별 추이 보기

앞에서 시험한 PowerShell 창에서 이어서 실행합니다.

```powershell
$chart = Join-Path $env:LOCALAPPDATA "iPhoneDesk-activity-$(Get-Date -Format yyyyMMdd-HHmmss).html"
py -3.13 -B tools\connection_stats.py report $db --days 7 --html $chart --lang ko
Invoke-Item -LiteralPath $chart
```

`--days`에는 1~30일을 지정합니다. `--html`을 빼면 터미널에만 표시하고, `--by-version`을 붙이면 터미널에서 앱 버전별로 나눠 보여 줍니다.

## 진단 코드

**⋯ → 설정 → 연결 설정 → 연결 진단 요약**에 나오는 코드입니다. `Last`는 직전 결과이며 `wifi / tunnel / timeout`처럼 동작 / 단계 / 결과 순서로 적힙니다. `Last error`는 마지막으로 실패한 연결이고, `Last`와 다를 때만 나옵니다. 앱은 이 내용을 어디에도 보내지 않습니다.

| 표시 | 확인할 사항 |
| --- | --- |
| `not_checked` / `not_found` | 검색이 끝나지 않았거나 기기를 찾지 못했습니다. |
| `trust_required` | USB로 연결하고 iPhone에서 이 PC를 신뢰하도록 승인하세요. |
| `unlock_required` | iPhone의 잠금을 풀고 다시 시도하세요. |
| `timeout` / `usb_read` | 잠금을 풀고 Apple 기기 앱에 iPhone이 보이는지 확인하세요. |
| `usb_service` / `device_mismatch` / `not_iphone` | 각각 USB 서비스, 선택한 기기, 기기 종류를 확인하세요. |
| `not_registered` / `pairing_unavailable` | Wi-Fi로 등록했는지, 페어링이 남아 있는지 확인하세요. |
| `network_unavailable` / `offline` | PC의 네트워크를 확인하고 iPhone의 잠금을 풀어 보세요. |
| `developer_mode_off` / `ios_unsupported` | 개발자 모드와 iOS 버전을 확인하세요. |
| `not_added` | iPhone을 고르고 **이 PC에 iPhone 추가**를 누르세요. |
| `media_busy` | iPhone의 카메라나 마이크가 사용 중입니다. 사용이 끝나면 다시 연결하세요. |
| `link_lost` / `no_frame` | 연결이 끊겼거나 화면이 오지 않았습니다. iPhone의 잠금을 풀고 케이블이나 네트워크를 확인한 뒤 다시 연결하세요. |
| `ios_version_unknown` / `not_ready` | iPhone을 다시 연결하고 앱에 나오는 안내를 따르세요. |
| `cancelled` / `error` | 연결을 취소했거나 다른 이유로 실패했습니다. 제보할 때 이 줄을 함께 적어 주세요. |
| `find` / `check` / `tunnel` / `developer_image` / `register` / `add` | 공유를 시작하기 전 단계입니다. 차례로 기기 찾기, 기기 확인, 연결, Apple 개발자 이미지 준비, Wi-Fi 등록, 기기 추가입니다. |
| `open_stream` / `first_frame` | 화면 공유를 시작하거나 첫 화면을 기다리던 단계입니다. 줄 끝에 결과가 있습니다. |

공개 이슈에는 필요한 줄만 붙여넣으세요. [진단 ZIP](USAGE.ko.md#녹화와-진단)과 설정 파일은 첨부하지 마세요.

## 로컬 수신기

`serve` 명령은 통계를 받는 쪽만 시험할 때 씁니다. 허용할 앱 버전마다 `--allow-version`을 지정하세요. 시험용이므로 인터넷에 노출하면 안 됩니다. 실제 서버는 [운영 안내](../tools/activity/README.md)를 보세요.

보내는 항목이나 용도를 바꿀 때는 동의 설정의 버전도 올려 이전 동의를 무효로 하세요.
