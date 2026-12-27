# iPhoneDesk

Windows에서 Wi-Fi나 USB로 iPhone을 연결하세요. PC의 마우스와 키보드로 직접 조작하거나 Codex 또는 Claude Code에 앱 실행이나 타이머 설정을 맡길 수 있습니다.

<a href="https://github.com/HanChangHun/iphonedesk/releases/download/v3.0.1/iPhoneDesk-3.0.1-Setup-x64.exe">Windows용 다운로드</a> · [공식 사이트](https://hanchanghun.github.io/iphonedesk/ko/) · [English](../README.md)

<p>
  <a href="https://hanchanghun.github.io/iphonedesk/site/controls.ko.mp4">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="overview.ko.png">
      <img src="controls.ko.gif" width="928" alt="Windows에서 iPhone 앱을 전환하고 서울숲을 검색하는 시연 영상 보기">
    </picture>
  </a>
</p>

## 시작하기

Windows 11 x64와 iOS 27 이상이 필요합니다. 처음에는 USB 연결을 권장합니다. 개발자 모드가 이미 켜져 있다면 시험 기능인 [케이블 없이 등록하기](USAGE.ko.md#케이블-없이-등록하기)도 사용할 수 있습니다.

1. [설치 파일을 확인](SECURITY.md#설치-파일-확인하기)한 뒤 PC에 iPhoneDesk와 [Apple 기기](https://apps.microsoft.com/detail/9np83lwlpz9k?hl=ko-KR&gl=KR)를 설치합니다.
2. iPhone 잠금을 풀고 USB 데이터 케이블로 연결한 뒤 **신뢰**를 누릅니다.
3. [개발자 모드](USAGE.ko.md#개발자-모드)를 켜면 일부 보안 기능이 약해집니다. 안내를 확인한 뒤 **설정 → 개인정보 보호 및 보안**에서 개발자 모드를 켜고 재시동 후 승인합니다.
4. iPhoneDesk에서 iPhone을 선택하고 **USB 연결**을 누릅니다. 창을 최소화하거나 닫으면 화면 공유가 끝납니다.

## Wi-Fi

두 기기를 같은 네트워크에 연결합니다. 케이블을 꽂은 채 **⋯ → 화면 공유 종료**를 누르고 iPhone을 다시 선택한 뒤 **Wi-Fi 등록**을 누릅니다. IP 주소가 나타나면 **Wi-Fi 연결**을 누르고 화면이 보이면 케이블을 뽑습니다.

연결 권한이 PC에 남으므로 본인 PC와 신뢰할 수 있는 네트워크에서만 등록하세요. 3.0 이전 버전에서 업데이트했다면 [기기마다 한 번씩 다시 등록](USAGE.ko.md#wi-fi)하세요.

## AI로 조작하기

PC에 Codex CLI나 Claude Code를 설치하고 로그인하세요. [iPhoneDesk 채팅](USAGE.ko.md#ai와-대화하기)에서 Codex에 “10분 타이머를 시작해 줘”라고 하거나 Claude Code에 “열어 둔 메모를 요약해 줘”라고 요청할 수 있습니다.

AI에 화면만 보여 줄지, 조작까지 허용할지 선택할 수 있습니다. 대화 내용과 AI가 요청한 화면, 관련 메모리는 선택한 AI 제공자에게 전송됩니다.

<p>
  <a href="https://hanchanghun.github.io/iphonedesk/ko/#ai">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="site/ai/timer.ko.png">
      <img src="site/ai/preview.ko.gif" width="420" alt="AI로 타이머를 설정하고 메모와 배터리 사용량을 확인하는 모습">
    </picture>
  </a>
</p>

[조작법과 문제 해결](USAGE.ko.md) · [명령과 MCP](COMMANDS.ko.md) · [개발 안내](DEVELOPMENT.ko.md) · [GPL-3.0-or-later](../LICENSE)
