# iPhoneDesk

Windows 11 x64 PC의 마우스와 키보드로 USB나 Wi-Fi에 연결한 iPhone을 조작합니다. iOS 27 이상이 필요합니다.

<a href="https://github.com/HanChangHun/iphonedesk/releases/download/v3.0.1/iPhoneDesk-3.0.1-Setup-x64.exe">Windows용 다운로드</a> · [시연 영상](https://hanchanghun.github.io/iphonedesk/ko/#demo) · [English](../README.md)

![Wi-Fi로 연결한 iPhone에서 시연용 지도를 움직이고 PC 키보드로 검색하는 모습](wifi.gif)

## 시작하기

1. [설치 파일을 확인](SECURITY.md#설치-파일-확인하기)한 뒤 PC에 iPhoneDesk와 [Apple 기기](https://apps.microsoft.com/detail/9np83lwlpz9k?hl=ko-KR&gl=KR)를 설치합니다.
2. iPhone 잠금을 풀고 USB 데이터 케이블로 연결한 뒤 **신뢰**를 누릅니다.
3. [개발자 모드](USAGE.ko.md#개발자-모드)를 켜면 일부 보안 기능이 약해집니다. 안내를 확인한 뒤 **설정 → 개인정보 보호 및 보안**에서 개발자 모드를 켜고 재시동 후 승인합니다.
4. iPhoneDesk에서 iPhone을 선택하고 **USB 연결**을 누릅니다. 창을 최소화하거나 닫으면 화면 공유가 끝납니다.

## Wi-Fi

[Wi-Fi](USAGE.ko.md#wi-fi)를 쓰려면 케이블을 꽂은 채 화면 공유를 끝내고 **Wi-Fi 등록**을 누릅니다. 3.0으로 업데이트했다면 **Wi-Fi 재등록**을 누르세요. 연결 권한이 PC에 남으므로 본인 PC와 신뢰할 수 있는 네트워크에서만 등록하세요.

## AI로 조작하기

AI 기능을 쓰면 선택한 AI 업체에 대화 내용, AI가 요청한 화면, 저장된 메모리 일부를 보냅니다.

<a href="https://hanchanghun.github.io/iphonedesk/ko/#ai"><picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="site/ai/timer.ko.png">
  <img src="site/ai/preview.ko.gif" width="420" alt="AI로 타이머를 설정하고 메모와 배터리 사용량을 확인하는 모습">
</picture></a>

[조작법과 문제 해결](USAGE.ko.md) · [명령과 MCP](COMMANDS.ko.md) · [개발 안내](DEVELOPMENT.ko.md) · [GPL-3.0-or-later](../LICENSE)
