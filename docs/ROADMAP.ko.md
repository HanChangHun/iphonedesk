# iPhoneDesk 로드맵

[English](ROADMAP.md) · [기여 안내](CONTRIBUTING.ko.md) · [열린 이슈](https://github.com/HanChangHun/iphonedesk/issues)

Windows에서 다른 일을 하면서 iPhone도 편하게 쓰는 것이 목표입니다. 배포 시점은 테스트 결과를 보고 정합니다.

## 지금 사용할 수 있는 기능

[Windows 앱](https://github.com/HanChangHun/iphonedesk/releases)에서 iPhone을 USB나 Wi-Fi로 연결해 마우스와 키보드로 조작할 수 있습니다. 화면을 녹화하거나 Codex, Claude Code에 조작을 맡길 수도 있습니다.

## 다음 우선순위

- **첫 연결**: 연결이 안 되면 원인과 할 일을 알려 줍니다. Apple 기기 앱이 없는지, 신뢰를 승인하지 않았는지, iPhone이 잠겼는지, 개발자 모드 메뉴가 숨겨졌는지 구분합니다.
- **Wi-Fi**: 절전에서 돌아오거나 주소가 바뀌거나 연결이 끊겼을 때 할 일을 더 분명하게 안내합니다. iPhone을 여러 대 등록한 환경도 시험합니다.
- **글 입력과 화질**: 빠르게 입력하거나 스크롤할 때 입력이 빠지는지, 화면만 늦는지 구분합니다. 화면 배율도 바꿔 가며 확인합니다.
- **설치와 업데이트**: 이전 버전에서 올리는 경우와 다운로드가 끊긴 경우를 시험하고, 복구할 때 설정이 남는지 확인합니다.

## 추가로 살펴볼 내용

개발자 모드 없이 쓸 수 있으면 첫 설정이 쉬워집니다. 하지만 지금 쓰는 [화면 공유 방식](https://doronz88.github.io/pymobiledevice3/latest/guides/screen-mirroring/)은 화면만 볼 때도 개발자 모드가 필요합니다. 다른 방식이 있는지 찾아보고 실제 기기에서 확인한 뒤 결정하겠습니다.

잠금 화면이나 앱 보호 기능을 우회하는 기능, 인터넷에 원격 조작 포트를 여는 기능은 만들지 않습니다.

필요한 기능이 있다면 [제안해 주세요](https://github.com/HanChangHun/iphonedesk/issues/new/choose). [보안 문제는 비공개로 제보해 주세요](SECURITY.md#한국어).
