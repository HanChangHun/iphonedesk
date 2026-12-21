<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo.png">
    <img src="site/mark.png" width="104" height="104" alt="">
  </picture>
</p>

<h1 align="center">iPhoneDesk</h1>

<p align="center">
  <strong>PC에서 Wi-Fi로 iPhone을 조작하세요.</strong><br>
  Windows에서 마우스와 키보드로 조작하거나 AI 대화로 작업을 맡기세요.
</p>

<p align="center">
  <a href="#시작하기"><img src="site/badges/windows.svg" alt="Windows 11 x64"></a>
  <a href="USAGE.ko.md#개발자-모드"><img src="site/badges/ios.svg" alt="iOS 27 이상"></a>
  <a href="../LICENSE"><img src="site/badges/license.svg" alt="GPL-3.0-or-later"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/HanChangHun/iphonedesk/releases/download/v2.0.0/iPhoneDesk-2.0.0-Setup-x64.exe">Windows용 v2.0.0 다운로드</a></strong>
  &ensp;<a href="#ai-대화">AI 대화</a>
  &ensp;<a href="../README.md">English</a>
</p>

![Wi-Fi로 연결한 iPhone의 지도를 마우스로 움직이고 PC 키보드로 서울숲을 검색하는 모습](wifi.gif)

<details>
<summary>시연 순서를 글로 보기</summary>

왼쪽은 Windows에서 연 iPhoneDesk이고 오른쪽은 iPhone입니다. 지도는 시연용으로 그렸습니다.

1. 마우스로 지도를 드래그하고 이전 검색어를 지웁니다.
2. 검색란을 클릭한 뒤 PC 키보드로 `서울숲`을 입력합니다.
3. 잠시 기다렸다가 iPhone에 검색 결과가 뜨면 **Seoul Forest**를 선택합니다.

[전체 시연 영상](https://hanchanghun.github.io/iphonedesk/ko/#demo)에서는 앱을 전환하는 모습도 볼 수 있습니다. [정지 화면](overview.png)과 [마우스와 키보드 조작법](USAGE.ko.md#마우스와-키보드)도 참고하세요.

</details>

## AI 대화

사이드바의 반짝이 버튼을 누르면 iPhone 옆이나 별도 창에서 [Codex 또는 Claude Code와 대화](USAGE.ko.md#ai와-대화하기)할 수 있습니다. iPhoneDesk가 이 PC에 설치된 도구를 찾고 선택한 모델이 지원하는 옵션을 표시합니다. 새 대화에는 제공자와 모델별로 마지막에 선택한 **Effort**(추론 강도)와 **Fast**(빠른 응답) 설정이 적용됩니다. 기존 대화는 각각의 설정을 유지합니다.

<p align="center">
  <a href="https://hanchanghun.github.io/iphonedesk/ko/#ai">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="site/ai/timer.ko.png">
      <img src="site/ai/preview.ko.gif" width="692" height="660" alt="iPhoneDesk에서 Codex가 타이머를 시작하고 Claude Code가 회의 메모를 요약한 뒤 Codex가 배터리를 가장 많이 쓴 앱을 찾는 모습">
    </picture>
  </a>
</p>

아래 요청을 누르면 가상 iPhone 화면과 미리 작성한 대화로 만든 예시를 볼 수 있습니다.

- [시계에서 10분 타이머를 시작해 줘.](https://hanchanghun.github.io/iphonedesk/ko/#ai-timer) 타이머의 남은 시간이 줄어드는 모습을 확인하세요.
- [열어 둔 회의 메모를 결정 사항과 할 일로 나눠 줘.](https://hanchanghun.github.io/iphonedesk/ko/#ai-notes) 화면만 허용하면 원문을 그대로 두고 채팅에서 요약을 받을 수 있습니다.
- [설정에서 오늘 배터리를 가장 많이 쓴 앱을 찾아 줘.](https://hanchanghun.github.io/iphonedesk/ko/#ai-battery) AI가 찾은 앱과 사용량을 설정 화면에서 대조해 보세요.

처음에는 AI가 iPhone에 접근할 수 없습니다. 화면을 읽게 하려면 **화면만 허용**을, 탭이나 쓸기, 글 입력까지 맡기려면 **화면과 조작 허용**을 선택하세요. 대화 내용은 선택한 AI 모델에 전송됩니다. 화면 접근을 허용하면 AI가 요청한 화면도 전송됩니다.

화면을 공유하는 동안 같은 제공자의 다른 대화로 옮겨도 권한이 유지됩니다. 제공자를 바꾸거나 대화창을 닫거나 공유를 끝내면 권한이 해제됩니다. 5분간 조작이 없어도 해제되며, 언제든 직접 끌 수 있습니다.

## 시작하기

Windows 11 x64와 iOS 27 이상이 필요합니다. iPhone에서 개발자 모드를 켜야 합니다.

설치 파일에는 Windows 코드 서명이 없어 게시자 경고가 뜰 수 있습니다. 실행 전 [파일 확인 방법](SECURITY.md#한국어)을 참고하세요.

1. Windows에 [Apple 기기](https://apps.microsoft.com/detail/9np83lwlpz9k?hl=ko-KR&gl=KR)를 설치합니다. 위에서 받은 `iPhoneDesk-2.0.0-Setup-x64.exe`를 실행하고 **설치**를 누르세요. Python이 포함되어 있고, 처음 설치할 때 PyPI에서 약 154 MiB를 추가로 받습니다.
2. iPhone의 잠금을 풀고 USB 데이터 케이블로 연결하세요. [신뢰 요청](https://support.apple.com/ko-kr/109054)이 뜨면 본인 PC인지 확인하고 승인하세요.
3. [화면 공유](https://doronz88.github.io/pymobiledevice3/latest/guides/screen-mirroring/)에는 보기 전용도 **개발자 모드**가 필요합니다. 일부 보안 보호 수준이 낮아지므로 [Apple 안내](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device)를 먼저 확인하세요. iPhone의 **설정 → 개인정보 보호 및 보안 → 개발자 모드**에서 켜고 재시동한 뒤 다시 승인합니다. [메뉴가 보이지 않을 때](USAGE.ko.md#개발자-모드)
4. 시작 메뉴에서 **iPhoneDesk**를 엽니다. **USB 찾기** 또는 `F5`로 목록을 갱신하고, 본인 iPhone을 골라 **USB 연결**을 누르세요. 첫 연결에는 인터넷이 필요할 수 있습니다.

v1.2.0 이하에서 업데이트하려면 **⋯ → 업데이트 → 지금 확인**을 누르고 설치 준비가 끝나면 앱을 닫으세요. v1.3.0부터는 [**설치 및 다시 시작**](USAGE.ko.md#windows-자동-실행과-업데이트)을 눌러 업데이트합니다.

## Wi-Fi

개발자 모드가 켜져 있다면 신뢰하는 네트워크에서 [케이블 없이 등록](USAGE.ko.md#케이블-없이-등록하기)할 수 있습니다. USB로 등록하려면 **⋯ → 화면 공유 종료**를 누르고 케이블을 그대로 꽂아 두세요.

1. iPhone과 PC를 같은 네트워크에 연결합니다. 신뢰하는 네트워크에서 사용하세요. PC는 유선 LAN에 연결해도 됩니다.
2. 목록에서 iPhone을 선택하고 **Wi-Fi 등록**을 눌러 승인합니다. 케이블을 빼도 이 PC에 무선 페어링 권한이 남습니다.
3. 기기 이름 아래에 IP 주소가 나타나면 **Wi-Fi 연결**을 누릅니다. 화면이 보이면 케이블을 빼세요. 다음부터는 iPhone의 잠금을 풀고 목록에서 기기를 선택하면 됩니다. `F5`를 누르면 목록을 새로고칩니다.

이름만 보이고 IP 주소가 뜨지 않으면 해당 iPhone을 선택하고 **⋯ → Wi-Fi 관리 → IP 주소로 찾기…** 메뉴를 여세요. iPhone의 IPv4 주소를 한 번 저장하면 다음부터 이 PC에서 자동 검색과 함께 확인합니다.

기기가 계속 오프라인으로 표시되거나 무선 등록을 해제하려면 [Wi-Fi 사용법](USAGE.ko.md#wi-fi)을 참고하세요.

## 이렇게 써 보세요

- 화면 아래 중앙에서 위로 드래그하고 잠시 멈췄다가 놓으면 앱 전환기가 열립니다. `Ctrl + ↑`를 눌러도 됩니다.
- 휠로 스크롤하고 `Ctrl + 휠`로 확대하거나 축소하세요. 휠을 클릭하면 홈 화면으로 돌아갑니다.
- 검색란을 클릭하고 PC 한/영 키로 `서울숲`이나 `Seoul`을 입력해 보세요. 잠시 멈추면 글자가 iPhone에 들어갑니다.
- iPhone의 링크를 PC에서 쓰려면 **⋯ → 입력 설정**에서 [**iPhone → PC 자동 복사**](USAGE.ko.md#클립보드)를 켜고, iPhone에서 링크를 복사한 뒤 Windows 앱에 붙여넣으세요.
- 왼쪽 아래 종 버튼이나 `Ctrl + ↓`로 알림 센터를 열고 닫을 수 있습니다.
- 공유 중에 오른쪽 사이드바의 카메라를 누르면 원본 크기의 PNG가 저장됩니다. **×**가 표시된 모니터를 누르면 공유가 끝납니다.
- 카메라 아래의 원형 버튼으로 [iPhone 화면 녹화](USAGE.ko.md#녹화와-진단)를 시작합니다. 사각형으로 바뀐 버튼을 다시 누르면 무음 MP4가 저장됩니다.
- 오른쪽 사이드바 맨 아래에서 **사이드바 숨기기**를 누르세요. 다시 열려면 하단 바 오른쪽 끝에서 **사이드바 열기**를 누르세요.
- 스피커 **+** 또는 **−** 버튼을 누르거나 길게 눌러 iPhone 음량을 조절하세요. 그 아래 자물쇠를 누르면 iPhone이 잠깁니다.

## PC에서 다른 일을 하면서 조작하기

iPhone에서 계산기를 열고 iPhoneDesk 창을 열어 둔 채 로컬 Codex에 계산을 맡겨 보세요. [로컬 명령과 MCP](COMMANDS.ko.md)는 iPhone에서 화면을 받아 기기로 직접 입력을 보냅니다. PC에서는 쓰던 앱에서 마우스와 키보드를 계속 사용할 수 있습니다.

**⋯ → 입력 설정 → 로컬 명령 허용 · MCP**를 켜고 앱과 도구에 표시된 여섯 자리 번호를 대조하세요. 해당 도구에 화면만 허용하거나 조작까지 허용할 수 있습니다. 요청한 화면은 도구에 전달됩니다. 5분간 입력이 없거나 공유가 끝나면 권한이 꺼집니다. [직접 권한을 해제](USAGE.ko.md#앱-삭제와-pc-권한-해제)할 수도 있습니다.

## 알아둘 점

화면만 보려면 연결 전에 **보기 전용**을 선택하세요. 터치, 키보드, 클립보드 입력 없이 화면을 볼 수 있습니다.

잠금은 iPhone에서 직접 풀어야 합니다. 일부 앱은 PC 입력에 반응하지 않을 수 있습니다. 암호 입력과 결제는 iPhone에서 직접 하세요. PC로 글을 입력할 때는 iPhone 클립보드를 잠시 사용합니다.

**창을 최소화하거나 닫으면 공유가 끝납니다.** 창을 닫아도 iPhoneDesk는 Windows 시스템 트레이에 남습니다. 트레이 아이콘을 클릭하거나 앱을 다시 실행하면 [창이 다시 열립니다](USAGE.ko.md#창-조작). 공유하려면 직접 연결하세요. 앱을 완전히 종료하려면 **⋯ → 종료**를 누르거나 트레이 아이콘을 우클릭한 뒤 **종료**를 선택하세요.

공유 종료를 확인하지 못했다는 안내가 뜨면 iPhone의 기기 허브를 확인하세요. 화면은 움직이는데 여러 앱에서 클릭이 안 되면 `F5`로 입력을 다시 연결하세요.

기기 허브에는 [이 PC가 Mac으로 표시될 수 있습니다](USAGE.ko.md#기기-허브). 블루투스 연결은 필요하지 않습니다.

자세한 설정은 [사용법](USAGE.ko.md)을 참고하세요. 문제가 생기면 [문제 해결 방법](USAGE.ko.md#문제-해결)을 확인하거나 [오류를 제보해 주세요](https://github.com/HanChangHun/iphonedesk/issues/new/choose).

## 기여하기

[기여 안내](CONTRIBUTING.ko.md)에서 iPhone 없이 테스트하는 방법을 확인할 수 있습니다. 직접 빌드하려면 [Windows 개발 안내](DEVELOPMENT.ko.md)를 참고하세요. 이슈와 풀 리퀘스트는 한국어와 영어 모두 환영합니다.

## 소스와 라이선스

iPhoneDesk는 [GPL-3.0-or-later](../LICENSE)로 배포합니다. [이 버전의 소스](https://github.com/HanChangHun/iphonedesk/tree/v2.0.0)에는 앱과 설치 파일을 빌드하는 코드가 들어 있습니다. 외부 라이브러리에는 각각의 라이선스가 적용됩니다. [보안 문제 제보](SECURITY.md#한국어)
