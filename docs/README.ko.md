<p align="center">
  <img src="logo.png" width="104" height="104" alt="">
</p>

<h1 align="center">iPhone Desk</h1>

<p align="center">
  <strong>PC에서 Wi-Fi로 iPhone을 조작하세요.</strong><br>
  USB로 한 번만 등록하면 마우스와 키보드를 그대로 쓸 수 있습니다.
</p>

<p align="center">
  <a href="#시작하기"><img src="site/badges/windows.svg" alt="Windows 11 x64"></a>
  <a href="USAGE.ko.md#개발자-모드"><img src="site/badges/ios.svg" alt="iOS 27 이상"></a>
  <a href="../LICENSE"><img src="site/badges/license.svg" alt="GPL-3.0-or-later"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/HanChangHun/iphonedesk/releases/download/v1.1.0/iPhoneDesk-1.1.0-Setup-x64.exe">Windows용 v1.1.0 다운로드</a></strong>
  &ensp;<a href="../README.md">English</a>
</p>

![Wi-Fi로 연결한 iPhone의 지도를 마우스로 움직이고 PC 키보드로 서울숲을 검색하는 모습](wifi.gif)

<details>
<summary>시연 순서를 글로 보기</summary>

왼쪽은 Windows에서 연 iPhone Desk이고 오른쪽은 iPhone입니다. 지도는 시연용으로 그렸습니다.

1. 마우스로 지도를 드래그하고 이전 검색어를 지웁니다.
2. 검색란을 클릭한 뒤 PC 키보드로 `서울숲`을 입력합니다.
3. 잠시 기다렸다가 iPhone에 검색 결과가 뜨면 **Seoul Forest**를 선택합니다.

[전체 시연 영상](https://hanchanghun.github.io/iphonedesk/ko/#demo)에서는 앱을 전환하는 모습도 볼 수 있습니다. [정지 화면](overview.png)과 [마우스와 키보드 조작법](USAGE.ko.md#마우스와-키보드)도 참고하세요.

</details>

## 시작하기

Windows 11 x64와 iOS 27 이상이 필요합니다. iPhone에서 개발자 모드를 켜야 합니다.

1. Windows에 [Apple 기기](https://apps.microsoft.com/detail/9np83lwlpz9k?hl=ko-KR&gl=KR)를 설치합니다. 위에서 받은 `iPhoneDesk-1.1.0-Setup-x64.exe`를 실행하고 **설치**를 누르세요. Python이 포함되어 있고, 처음 설치할 때 PyPI에서 약 154 MiB를 추가로 받습니다.
2. iPhone의 잠금을 풀고 USB 데이터 케이블로 연결하세요. [신뢰 요청](https://support.apple.com/ko-kr/109054)이 뜨면 본인 PC인지 확인하고 승인하세요.
3. [화면 공유](https://doronz88.github.io/pymobiledevice3/latest/guides/screen-mirroring/)에는 보기 전용도 **개발자 모드**가 필요합니다. 일부 보안 보호 수준이 낮아지므로 [Apple 안내](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device)를 먼저 확인하세요. iPhone의 **설정 → 개인정보 보호 및 보안 → 개발자 모드**에서 켜고 재시동한 뒤 다시 승인합니다. [메뉴가 보이지 않을 때](USAGE.ko.md#개발자-모드)
4. 시작 메뉴에서 **iPhone Desk**를 엽니다. **iPhone 찾기** 또는 `F5`로 목록을 갱신하고, 본인 iPhone을 골라 **USB 연결**을 누르세요. 첫 연결에는 인터넷이 필요할 수 있습니다.

한국어 Windows에서는 한국어로, 그 외에는 영어로 시작합니다. **⋯ → 언어 / Language**에서 PC 한/영 입력과 별도로 메뉴 언어를 바꿀 수 있습니다.

설치 파일에는 Windows 코드 서명이 없어 게시자 경고가 뜰 수 있습니다. 실행 전 [파일 확인 방법](SECURITY.md#한국어)을 참고하세요. 설치판은 매일 새 버전을 확인하고 서명을 검증한 뒤 앱을 닫을 때 업데이트합니다. 로그인할 때 기기 선택 화면을 열려면 **⋯ → Windows 로그인 시 실행**을 켜세요.

설치 없이 쓰려면 [포터블 ZIP](https://github.com/HanChangHun/iphonedesk/releases/download/v1.1.0/iPhoneDesk-1.1.0-windows-x64.zip)을 새 폴더에 풀고 `iPhone Desk.exe`를 실행하세요. 새 버전은 **⋯ → 업데이트 → 지금 확인**에서 확인할 수 있습니다.

## Wi-Fi

USB로만 쓰려면 이 단계를 건너뛰세요. 무선으로 쓰려면 먼저 USB로 연결한 뒤 **⋯ → 화면 공유 종료**를 누릅니다. 케이블은 그대로 꽂아 두세요.

1. iPhone과 PC를 같은 네트워크에 연결합니다. 신뢰하는 네트워크에서 사용하세요. PC는 유선 LAN에 연결해도 됩니다.
2. 목록에서 iPhone을 선택하고 **Wi-Fi 등록**을 눌러 승인합니다. 케이블을 빼도 이 PC에 무선 페어링 권한이 남습니다.
3. 기기 이름 아래에 IP 주소가 나타나면 **Wi-Fi 연결**을 누릅니다. 화면이 보이면 케이블을 빼세요. 다음부터는 iPhone의 잠금을 풀고 목록에서 기기를 선택하면 됩니다. `F5`를 누르면 목록을 새로고칩니다.

이름만 보이고 IP 주소가 뜨지 않으면 해당 iPhone을 선택하고 **⋯ → Wi-Fi 관리 → IP 주소로 찾기…**를 여세요. iPhone의 IPv4 주소를 한 번 저장하면 다음부터 이 PC에서 자동 검색과 함께 확인합니다.

기기가 계속 오프라인으로 표시되거나 무선 등록을 해제하려면 [Wi-Fi 사용법](USAGE.ko.md#wi-fi)을 참고하세요.

## 이렇게 써 보세요

- 화면 아래 중앙에서 위로 드래그하고 잠시 멈췄다가 놓으면 앱 전환기가 열립니다. `Ctrl + ↑`를 눌러도 됩니다.
- 휠로 스크롤하고 `Ctrl + 휠`로 확대하거나 축소하세요. 휠을 클릭하면 홈 화면으로 돌아갑니다.
- 검색란을 클릭하고 PC 한/영 키로 `서울숲`이나 `Seoul`을 입력해 보세요. 잠시 멈추면 글자가 iPhone에 들어갑니다.
- iPhone의 링크를 PC에서 쓰려면 **⋯ → 입력 설정 → [iPhone → PC 자동 복사](USAGE.ko.md#클립보드)**를 켜고, iPhone에서 링크를 복사한 뒤 Windows 앱에 붙여넣으세요.
- 왼쪽 아래 종 버튼이나 `Ctrl + ↓`로 알림 센터를 열고 닫을 수 있습니다.

## PC에서 다른 일을 하면서 조작하기

iPhone에서 계산기를 열고 iPhone Desk를 최소화한 뒤 로컬 Codex에 계산을 맡겨 보세요. [로컬 명령과 MCP](COMMANDS.ko.md)는 iPhone에서 화면을 받아 기기로 직접 입력을 보냅니다. PC에서는 쓰던 앱에서 마우스와 키보드를 계속 사용할 수 있습니다.

**⋯ → 입력 설정 → 로컬 명령 허용 · MCP**를 켜고 앱과 도구에 표시된 여섯 자리 번호를 대조하세요. 해당 도구에 화면만 허용하거나 조작까지 허용할 수 있습니다. 요청한 화면은 도구에 전달됩니다. 5분간 입력이 없거나 공유가 끝나면 권한이 꺼집니다. [직접 권한을 해제](USAGE.ko.md#앱-삭제와-pc-권한-해제)할 수도 있습니다.

## 알아둘 점

화면만 보려면 연결 전에 **보기 전용**을 선택하세요. 터치, 키보드, 클립보드 입력 없이 화면을 볼 수 있습니다.

잠금은 iPhone에서 직접 풀어야 합니다. 일부 앱은 PC 입력에 반응하지 않을 수 있습니다. 암호 입력과 결제는 iPhone에서 직접 하세요. PC로 글을 입력할 때는 iPhone 클립보드를 잠시 사용합니다.

**최소화해도 연결이 유지됩니다.** 공유를 끝내려면 **⋯ → 화면 공유 종료**를 누르거나 창을 닫으세요. 종료를 확인하지 못했다는 안내가 뜨면 iPhone의 기기 허브를 확인하세요. 화면은 움직이는데 여러 앱에서 클릭이 안 되면 `F5`로 입력을 다시 연결하세요.

기기 허브에는 [이 PC가 Mac으로 표시될 수 있습니다](USAGE.ko.md#기기-허브). v1.1.0은 오디오 전송과 Bluetooth 제어를 지원하지 않습니다.

개발판에서는 [화면 녹화, 스크린샷, 최근 30초 저장](USAGE.ko.md#녹화와-진단)과 [재생 오디오, 연결 복구](USAGE.ko.md#오디오와-연결-복구)를 사용할 수 있습니다. 현재 다운로드할 수 있는 v1.1.0에는 이 기능이 없습니다.

사용 중 문제가 생기면 [문제 해결 방법](USAGE.ko.md#문제-해결)을 확인하거나 [오류를 제보해 주세요](https://github.com/HanChangHun/iphonedesk/issues/new/choose).

## 기여하기

[기여 안내](CONTRIBUTING.ko.md)에서 iPhone 없이 테스트하는 방법을 확인할 수 있습니다. 직접 빌드하려면 [Windows 개발 안내](DEVELOPMENT.ko.md)를 참고하세요. 이슈와 풀 리퀘스트는 한국어와 영어 모두 환영합니다.

## 소스와 라이선스

iPhone Desk는 [GPL-3.0-or-later](../LICENSE)로 배포합니다. [이 버전의 소스](https://github.com/HanChangHun/iphonedesk/tree/v1.1.0)에는 앱과 설치 파일을 빌드하는 코드가 들어 있습니다. 외부 라이브러리에는 각각의 라이선스가 적용됩니다. [보안 문제 제보](SECURITY.md#한국어)
