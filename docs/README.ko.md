<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo.png">
    <img src="site/mark.png" width="104" height="104" alt="">
  </picture>
</p>

<h1 align="center">iPhoneDesk</h1>

<p align="center">PC 마우스와 키보드로 iPhone 무선 조작</p>

<p align="center">
  <a href="#시작하기"><img src="site/badges/windows.svg" alt="Windows 11 x64"></a>
  <a href="USAGE.ko.md#개발자-모드"><img src="site/badges/ios.svg" alt="iOS 27 이상"></a>
  <a href="../LICENSE"><img src="site/badges/license.svg" alt="GPL-3.0-or-later"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/HanChangHun/iphonedesk/releases/download/v2.4.3/iPhoneDesk-2.4.3-Setup-x64.exe">Windows용 다운로드</a></strong>
  &ensp;<a href="https://hanchanghun.github.io/iphonedesk/ko/#demo">시연 영상</a>
  &ensp;<a href="../README.md">English</a>
</p>

![Wi-Fi로 연결한 iPhone의 지도를 마우스로 움직이고 PC 키보드로 서울숲을 검색하는 모습](wifi.gif)

지도는 시연용 그림

## 시작하기

Windows 11 x64 PC, iOS 27 이상 iPhone, USB 데이터 케이블 필요

1. PC에 [Apple 기기](https://apps.microsoft.com/detail/9np83lwlpz9k?hl=ko-KR&gl=KR), iPhoneDesk 설치<br>
   Windows 게시자 경고가 나타나면 [실행 전 파일 확인](SECURITY.md#설치-파일-확인하기)
2. iPhone 잠금 해제 후 케이블 연결, [**신뢰**](https://support.apple.com/ko-kr/109054) 선택
3. iPhone **설정 → 개인정보 보호 및 보안 → 개발자 모드** 켜기, 재시동 후 승인<br>
   켜면 일부 보안 기능 약화, [Apple 안내](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) 먼저 확인 · [메뉴가 없을 때](USAGE.ko.md#개발자-모드)
4. iPhoneDesk에서 iPhone 선택 후 **USB 연결** 클릭

## Wi-Fi

등록은 처음 한 번만, 다음부터 케이블 없이 연결

1. iPhone과 PC를 같은 네트워크에 연결 (PC는 유선 LAN도 가능)
2. 케이블을 꽂은 채 **⋯ → 화면 공유 종료**, iPhone 다시 선택 후 **Wi-Fi 등록** 클릭
3. IP 주소가 나타나면 **Wi-Fi 연결** 클릭, 화면 확인 후 케이블 분리

등록한 PC에 무선 연결 권한이 남으므로 본인 PC와 믿을 수 있는 네트워크에서만 등록

다른 방법: [케이블 없이 등록](USAGE.ko.md#케이블-없이-등록하기) · [IP 주소로 찾기](USAGE.ko.md#등록한-iphone을-ip-주소로-찾기)

**3.0으로 업데이트한 뒤에는** 기존 Wi-Fi 기기를 한 번 [다시 등록](USAGE.ko.md#wi-fi)하세요. USB를 연결하고 **Wi-Fi 재등록**을 누르면 됩니다.

## 주요 조작법

| 동작 | PC에서 |
| --- | --- |
| 탭, 드래그 | 왼쪽 클릭, 드래그 |
| 스크롤, 확대와 축소 | 휠, `Ctrl` + 휠 |
| 홈 화면 | 휠 클릭 |
| 뒤로 가기 | 우클릭 |
| 앱 전환기 | `Ctrl + ↑` |
| 알림 센터 | `Ctrl + ↓` |
| 글 입력 | iPhone 입력란 클릭 후 PC 키보드 |
| PC에서 복사한 글, 이미지 붙여넣기 | `Ctrl + V` |
| iPhone에서 복사한 내용 가져오기 | [자동 복사](USAGE.ko.md#클립보드) 켜기 |
| 캡처, 녹화, 음량, 잠금, 공유 종료 | 오른쪽 사이드바 |

[전체 조작법](USAGE.ko.md#마우스와-키보드)

## AI로도 조작 가능

- 채팅으로 할 일 요청
- PC에 설치한 [Codex, Claude Code](USAGE.ko.md#ai와-대화하기) 사용
- 화면만 허용하거나 조작까지 허용
- 글 입력과 리턴 키, 같은 작업에서 입력 후 이어지는 터치는 매번 확인
- 대화, AI가 요청한 화면, 저장한 메모리 일부는 선택한 AI 업체로 전송

<p align="center">
  <a href="https://hanchanghun.github.io/iphonedesk/ko/#ai">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="site/ai/timer.ko.png">
      <img src="site/ai/preview.ko.gif" width="692" height="660" alt="iPhoneDesk에서 Codex가 타이머를 시작하고 Claude Code가 회의 메모를 요약한 뒤 Codex가 배터리를 가장 많이 쓴 앱을 찾는 모습">
    </picture>
  </a>
</p>

다른 PC 도구에서 조작: [로컬 명령과 MCP](COMMANDS.ko.md)

## 알아둘 점

- 잠금 해제, 암호 입력, 결제는 iPhone에서 직접
- 화면만 보려면 연결 전에 **보기 전용** 선택
- 창을 최소화하거나 닫으면 화면 공유 종료
- 앱 종료는 트레이 아이콘 우클릭 후 **종료**
- 클릭이 안 되면 `F5`, 일부 앱은 PC 입력 미지원
- 그 밖의 문제는 [문제 해결](USAGE.ko.md#문제-해결) 확인 후 [제보](https://github.com/HanChangHun/iphonedesk/issues/new/choose)

## 개발과 라이선스

- [기여 안내](CONTRIBUTING.ko.md) · [개발 안내](DEVELOPMENT.ko.md)
- iPhone 없이 테스트 실행 가능
- 이슈와 풀 리퀘스트는 한국어, 영어 모두 환영
- 보안 문제는 [비공개 제보](SECURITY.md#한국어)
- [GPL-3.0-or-later](../LICENSE), 외부 라이브러리는 각각의 라이선스 적용
