<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo.png">
    <img src="site/mark.png" width="104" height="104" alt="">
  </picture>
</p>

<h1 align="center">iPhoneDesk</h1>

<p align="center">
  <strong>iPhone을 Wi-Fi로 연결해 Windows PC의 마우스와 키보드로 조작하는 앱입니다.</strong>
</p>

<p align="center">
  <a href="#시작하기"><img src="site/badges/windows.svg" alt="Windows 11 x64"></a>
  <a href="USAGE.ko.md#개발자-모드"><img src="site/badges/ios.svg" alt="iOS 27 이상"></a>
  <a href="../LICENSE"><img src="site/badges/license.svg" alt="GPL-3.0-or-later"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/HanChangHun/iphonedesk/releases/download/v2.0.2/iPhoneDesk-2.0.2-Setup-x64.exe">Windows용 v2.0.2 다운로드</a></strong>
  &ensp;<a href="../README.md">English</a>
</p>

![Wi-Fi로 연결한 iPhone의 지도를 마우스로 움직이고 PC 키보드로 서울숲을 검색하는 모습](wifi.gif)

지도는 시연용 그림입니다. [전체 시연 영상](https://hanchanghun.github.io/iphonedesk/ko/#demo)에는 앱을 전환하는 모습도 나옵니다.

## AI 대화

PC에 설치한 [Codex나 Claude Code](USAGE.ko.md#ai와-대화하기)를 통해 AI 모델이 iPhone 화면을 보고 기기를 조작할 수 있습니다. 화면만 보여 줄지 조작까지 맡길지는 직접 고릅니다.

<p align="center">
  <a href="https://hanchanghun.github.io/iphonedesk/ko/#ai">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="site/ai/timer.ko.png">
      <img src="site/ai/preview.ko.gif" width="692" height="660" alt="iPhoneDesk에서 Codex가 타이머를 시작하고 Claude Code가 회의 메모를 요약한 뒤 Codex가 배터리를 가장 많이 쓴 앱을 찾는 모습">
    </picture>
  </a>
</p>

## 시작하기

Windows 11 x64 PC, iOS 27 이상을 설치한 iPhone, USB 데이터 케이블이 필요합니다.

1. PC에 [Apple 기기](https://apps.microsoft.com/detail/9np83lwlpz9k?hl=ko-KR&gl=KR) 앱을 설치하고 iPhoneDesk 설치 파일을 실행합니다. 약 154 MiB를 더 내려받습니다. Windows가 게시자 경고를 띄울 수 있으니 [파일을 먼저 확인](SECURITY.md#한국어)하세요.
2. iPhone의 잠금을 풀고 USB로 연결한 뒤 [신뢰 요청](https://support.apple.com/ko-kr/109054)을 승인합니다.
3. iPhone에서 **설정 → 개인정보 보호 및 보안 → 개발자 모드**를 켜고, 재시동한 뒤 한 번 더 승인합니다. 켜면 일부 보안 기능이 약해지므로 [Apple 안내](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device)를 먼저 읽어 보세요. [메뉴가 보이지 않을 때](USAGE.ko.md#개발자-모드)
4. iPhoneDesk를 열고 목록에서 iPhone을 골라 **USB 연결**을 누릅니다.

이미 쓰고 있다면 [**⋯ → 업데이트**](USAGE.ko.md#windows-자동-실행과-업데이트)에서 새 버전을 설치하세요.

## Wi-Fi

USB로 한 번 등록해 두면 다음부터는 케이블 없이 연결할 수 있습니다.

1. iPhone과 PC를 같은 네트워크에 연결합니다. PC는 유선 LAN이어도 됩니다.
2. 케이블을 꽂아 둔 채 **⋯ → 화면 공유 종료**를 누릅니다. 목록에서 iPhone을 고르고 **Wi-Fi 등록**을 누릅니다.
3. iPhone 이름 아래에 IP 주소가 뜨면 **Wi-Fi 연결**을 누릅니다. 화면이 나오면 케이블을 빼도 됩니다.

등록하면 이 PC에 무선 연결 권한이 남으니 본인 PC와 믿을 수 있는 네트워크에서만 등록하세요. [케이블 없이 등록](USAGE.ko.md#케이블-없이-등록하기)하거나 [IP 주소로 찾는](USAGE.ko.md#등록한-iphone을-ip-주소로-찾기) 방법도 있습니다.

## 주요 조작법

| 동작 | PC에서 |
| --- | --- |
| 탭, 드래그 | 왼쪽 버튼으로 클릭하거나 드래그 |
| 스크롤, 확대와 축소 | 휠, `Ctrl` + 휠 |
| 홈 화면 | 휠 클릭 |
| 앱 전환기 | `Ctrl + ↑` |
| 알림 센터 | `Ctrl + ↓` |
| 뒤로 가기 | 우클릭 |
| PC에서 복사한 글이나 이미지 붙여넣기 | `Ctrl + V` |
| 화면 캡처, 녹화, 음량, 잠금, 공유 종료 | 오른쪽 사이드바 |

글은 iPhone 입력란을 클릭하고 PC 키보드로 쓰면 됩니다. iPhone에서 복사한 내용을 PC로 가져오려면 [자동 복사](USAGE.ko.md#클립보드)를 켜세요. 나머지 조작법은 [사용법](USAGE.ko.md#마우스와-키보드)에 있습니다.

## 로컬 명령과 MCP

Codex 같은 PC 도구에서 [로컬 명령이나 MCP](COMMANDS.ko.md)로 iPhone을 조작할 수도 있습니다. 그동안 PC의 마우스와 키보드는 다른 일에 쓸 수 있습니다.

## 알아둘 점

- 잠금 해제, 암호 입력, 결제는 iPhone에서 직접 하세요.
- 화면만 보려면 연결하기 전에 **보기 전용**을 선택하세요.
- **창을 최소화하거나 닫으면 공유가 끝납니다.** 앱까지 끄려면 **⋯ → 종료**를 누르세요.
- PC 입력을 받지 않는 앱도 있습니다. 여러 앱에서 클릭이 안 되면 `F5`를 누르세요.

문제가 생기면 [문제 해결](USAGE.ko.md#문제-해결)을 먼저 살펴보고, 그래도 안 되면 [제보해 주세요](https://github.com/HanChangHun/iphonedesk/issues/new/choose).

## 기여하기

iPhone이 없어도 테스트를 실행할 수 있습니다. [기여 안내](CONTRIBUTING.ko.md)와 [개발 안내](DEVELOPMENT.ko.md)를 참고하세요. 이슈와 풀 리퀘스트는 한국어와 영어 모두 환영합니다.

## 소스와 라이선스

[GPL-3.0-or-later](../LICENSE)로 배포합니다. 외부 라이브러리에는 각각의 라이선스가 적용됩니다. 보안 문제는 [비공개로 제보](SECURITY.md#한국어)해 주세요.
