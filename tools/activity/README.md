# iPhoneDesk 사용 통계 운영 안내

Windows 앱은 동의한 설치에서 하루에 최대 한 번 HTTPS로 보고합니다. [Worker](worker.mjs)는 쓰기만 받습니다. 운영자는 Wrangler로 Cloudflare D1에 직접 접속해 PC 안에서만 열리는 HTML 보고서를 만듭니다. 앱에는 조회 권한이나 비밀 키를 넣지 않습니다.

## 로컬에서 검증하기

Node.js 24와 Python 3.13을 사용합니다. 저장소의 Windows 가상 환경이 있으면 통합 테스트에서 그 Python을 사용합니다. 아래 명령은 저장소 루트의 PowerShell에서 실행합니다.

```powershell
Set-Location tools\activity
npm ci --ignore-scripts
npm test
npx wrangler deploy --dry-run
npm run demo
Invoke-Item -LiteralPath "$env:LOCALAPPDATA\iPhoneDesk-activity\demo.html"
```

테스트는 모의 응답과 로컬 Workers 런타임에서 진행합니다. 앱 전송 코드, D1 집계, 자정 정리, 보고서까지 확인합니다. 데모는 가상 데이터만 사용하며 운영 DB에 접근하지 않습니다.

## 처음 배포하기

1. Cloudflare Workers Free 계정에서 사용할 `workers.dev` 하위 도메인을 확인합니다. 운영자만 해당 계정과 D1에 접근할 수 있게 관리하세요. [백업 보관 기간](https://developers.cloudflare.com/d1/platform/limits/)이 무료 요금제와 다른 환경이라면 배포 전에 앱 안내도 맞춰야 합니다.
2. [설정](wrangler.jsonc)의 이름 `iphonedesk-activity`를 Worker와 D1 전용으로 쓰는지 확인하세요. 같은 이름의 Worker가 있으면 배포 시 갱신됩니다. 요청 제한 네임스페이스도 다른 서비스와 겹치지 않아야 합니다. 설정은 JSON 형식으로 유지하고 `local-only` 값은 그대로 둡니다.
3. `ALLOWED_VERSIONS`에 새 앱 버전을 추가합니다. 이전 버전도 계속 받으려면 쉼표로 구분해 유지합니다. 버전은 숫자 세 부분으로 구성하며 각 부분은 1~4자리입니다. 미리보기 버전은 보고하지 않습니다.
4. 이 폴더에서 아래 명령을 실행합니다. 브라우저에서 계정에 로그인하고 권한을 승인합니다. 계정이 여러 개라면 `$env:CLOUDFLARE_ACCOUNT_ID`에 대상 계정 ID를 지정합니다. 계정 정보와 비밀 키를 소스나 설정 파일에 넣지 마세요.

```powershell
npm run login
npm run deploy
```

배포 도구가 전용 D1을 찾고 없으면 생성합니다. 계정과 DB의 ID는 임시 설정 파일에만 넣습니다. [테이블](schema.sql)을 준비하고 조회에 성공한 뒤 Worker와 정리 일정을 배포합니다. 운영 요청 로그와 추적, 미리보기 주소는 꺼져 있습니다. 배포 후 Cloudflare 대시보드에서 실행 로그, 계정 단위 로그 내보내기와 예약 작업 상태를 확인하세요.

5. 배포 결과에서 본인이 소유한 HTTPS 호스트를 확인합니다. [앱 소스](../../app/iphonedesk/metrics.py)의 `COLLECTOR_HOST`에 호스트 이름만 넣습니다. 프로토콜, 경로, 후행 슬래시는 빼세요. 빈 주소에서는 초대와 전송이 모두 꺼집니다. 앱은 `POST /v1/activity`를 사용하고 리디렉션을 따르지 않습니다. 운영 데이터에 가짜 보고를 섞지 마세요.
6. [앱 버전](../../app/support.py)이 허용 목록에 있는지 확인합니다. 저장소 루트에서 `.\.venv\Scripts\python.exe -B tools\verify.py`를 실행하고 [배포 절차](../../docs/DEVELOPMENT.ko.md#Windows-설치-파일-빌드)를 따릅니다. 이미 배포한 앱이나 과거 기록에는 적용되지 않습니다. 포크는 기존 운영자 주소를 지우거나 별도 수신 주소로 바꿔야 합니다.

## 통계 보기

로그인한 운영자 PC에서 [Dashboard.cmd](Dashboard.cmd)를 실행하면 새로 조회한 결과를 기본 브라우저에 엽니다. 터미널에서는 이 폴더에서 `npm run dashboard`를 실행합니다. 조회 명령은 리소스를 생성하거나 배포하지 않습니다.

- 보고서는 `%LOCALAPPDATA%\iPhoneDesk-activity\dashboard.html`에 저장합니다. 새로 조회하면 이전 파일을 교체합니다. 조회에 실패하면 기존 파일의 생성 시각을 확인하세요. 이 파일은 열람에 추가 로그인이 필요 없는 사본입니다. 공유 폴더에 두지 말고 필요가 없어지면 지우세요.
- UTC 자정(한국 시각 오전 9시)에 집계일이 바뀝니다. 최근 7일과 30일의 일별 설치 수, 버전별 보고 건수를 확인할 수 있습니다. [활성과 반복 사용의 정의](../../docs/CONNECTION_STATS.ko.md#숫자-읽는-법)를 참고하세요. 버전별 누계에는 한 설치가 여러 날 포함될 수 있습니다.
- 서버는 앱 버전과 반복 사용 여부만 받습니다. 접속 IP 주소와 분 단위 시각으로 만든 임시 값으로 [요청을 제한](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)합니다. 같은 네트워크의 여러 설치가 한도를 공유할 수 있습니다. D1에는 IP, 임시 값, 식별자, 원문을 저장하지 않습니다.
- 서버에서 동일 사용자의 중복 보고나 모방 요청을 식별할 수 없습니다. 전송 실패 시 앱이 재시도하지 않습니다. 이 수치는 동의한 설치의 이용 추이를 판단하는 데 사용합니다. 결제나 이용 권한 판정에는 쓰지 마세요.

## 중단 및 보관

긴급 중단 시 Cloudflare에서 해당 Worker의 공개 경로를 비활성화하세요. 자정 정리 작업은 유지하고 앱을 다시 배포할 때 수신 주소를 비웁니다. 완전히 종료할 때는 남아 있는 D1 합계와 운영자 PC의 보고서도 정리하세요. Worker를 먼저 삭제하면 자동 정리도 멈춥니다.

정리 작업은 UTC 자정마다 오늘을 포함한 30일만 남깁니다. 예약 실행이 실패하면 복구 후 오래된 행의 삭제 여부를 확인하세요. 조회도 최근 30일로 제한합니다. 무료 요금제의 D1 복구 기록에는 삭제 후 최대 7일간 합계가 남을 수 있습니다. 수집 항목, 목적이나 보관 정책을 바꿀 때는 [동의 화면](../../app/iphonedesk/ui/diagnostics.py)과 한영 문서를 갱신하고 동의 설정 버전을 올리세요.
