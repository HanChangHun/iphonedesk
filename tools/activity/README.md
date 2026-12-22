# iPhoneDesk 사용 통계 운영 안내

통계 공유에 동의한 앱은 하루에 최대 한 번 [Worker](worker.mjs)로 보고를 보냅니다. 결과는 Cloudflare D1에 쌓이고, 운영자는 PC에서 HTML 보고서로 봅니다. 앱에는 조회 권한이나 비밀 키가 없습니다.

## 통계 보기

[Dashboard.cmd](Dashboard.cmd)를 실행하면 최근 30일의 결과를 조회해 브라우저에 엽니다. 처음에는 이 폴더의 터미널에서 `npm ci --ignore-scripts`와 `npm run login`을 먼저 실행하세요.

보고서는 `%LOCALAPPDATA%\iPhoneDesk-activity\dashboard.html`에 저장되고, 조회할 때마다 새로 바뀝니다. 조회에 실패하면 이전 보고서가 그대로 남으니 생성 시각을 확인하세요. 로그인 없이 열리는 파일이므로 공유 폴더에 두지 마세요.

[숫자를 세는 기준](../../docs/CONNECTION_STATS.ko.md#숫자-읽는-법)은 따로 정리해 두었습니다. 서버는 중복 보고나 가짜 요청을 구별하지 못하니, 이용 추이를 보는 데만 쓰고 결제나 권한 판정에는 쓰지 마세요.

## 로컬에서 검증하기

Node.js 24와 Python 3.13이 필요합니다. 저장소 루트의 PowerShell에서 실행하세요. 가상 데이터만 쓰고 운영 DB에는 접근하지 않습니다.

```powershell
Set-Location tools\activity
npm ci --ignore-scripts
npm test
npx wrangler deploy --dry-run
npm run demo
Invoke-Item -LiteralPath "$env:LOCALAPPDATA\iPhoneDesk-activity\demo.html"
```

## 처음 배포하기

1. Cloudflare Workers Free 계정을 준비합니다. 다른 요금제는 [백업 보관 기간](https://developers.cloudflare.com/d1/platform/limits/)이 다르므로 앱의 안내 문구도 맞춰야 합니다.
2. [설정 파일](wrangler.jsonc)의 이름 `iphonedesk-activity`와 요청 제한 네임스페이스를 다른 서비스에서 쓰고 있지 않은지 확인합니다. 같은 이름의 Worker가 있으면 덮어씁니다. `database_id`의 `local-only`는 바꾸지 않습니다.
3. `ALLOWED_VERSIONS`에 새 앱 버전을 쉼표로 구분해 추가합니다.
4. 이 폴더에서 아래 명령을 실행하고 브라우저에서 로그인합니다. 계정이 여러 개라면 `$env:CLOUDFLARE_ACCOUNT_ID`에 쓸 계정의 ID를 넣습니다. 계정 정보나 비밀 키를 파일에 적지 마세요.

   ```powershell
   npm run login
   npm run deploy
   ```

5. [앱 소스](../../app/iphonedesk/metrics.py)의 `COLLECTOR_HOST`에 배포된 호스트 이름만 넣습니다. `https://`와 경로는 뺍니다. 비워 두면 앱이 동의를 묻지 않고 통계도 보내지 않습니다.
6. 저장소 루트에서 `.\.venv\Scripts\python.exe -B tools\verify.py`를 실행하고 [앱을 빌드](../../docs/DEVELOPMENT.ko.md#windows-설치-파일-빌드)합니다.

배포 도구는 전용 D1이 없으면 만들고 [테이블](schema.sql)까지 준비합니다. 배포한 뒤 Cloudflare 대시보드에서 요청 로그가 꺼져 있고 예약 작업이 등록됐는지 확인하세요. 운영 서버에 시험용 보고를 보내지 마세요.

포크를 배포한다면 `COLLECTOR_HOST`를 비우거나 직접 운영하는 주소로 바꾸세요.

## 저장 범위

서버는 앱 버전과 반복 사용 여부만 받고, D1에는 날짜와 버전별 합계만 저장합니다. 접속 IP 주소는 [요청 횟수를 제한](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)할 때만 쓰고 저장하지 않습니다. 같은 네트워크에 있는 앱들은 한도를 함께 씁니다.

매일 UTC 자정에 최근 30일보다 오래된 합계를 지웁니다. 지운 합계는 D1의 복구 기록에 최대 7일 더 남을 수 있습니다. 예약 작업이 실패했다면 복구한 뒤 오래된 행이 지워졌는지 확인하세요.

수집 항목, 목적, 보관 기간을 바꿀 때는 [동의 화면](../../app/iphonedesk/ui/diagnostics.py)과 한국어, 영어 문서를 함께 고치고 동의 설정의 버전을 올립니다.

## 중단하기

급하게 멈춰야 하면 Cloudflare에서 Worker의 공개 경로만 끄세요. Worker를 삭제하면 자정 정리도 멈춥니다. 다음 앱 버전에서는 `COLLECTOR_HOST`를 비웁니다. 완전히 그만둘 때는 D1의 합계와 PC의 보고서도 지우세요.
