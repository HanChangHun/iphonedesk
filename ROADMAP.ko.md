# iPhone Desk 로드맵

[English](ROADMAP.md) · [기여 안내](CONTRIBUTING.ko.md) · [열린 이슈](https://github.com/HanChangHun/iphonedesk/issues)

Windows에서 다른 일을 하면서 iPhone도 편하게 조작하는 것이 목표입니다. 실제 기기에서 화면과 입력이 안정적으로 동작하는 일을 우선합니다. 아래 항목은 앞으로 검토할 방향이며 배포 시점은 테스트 결과에 따라 달라집니다.

## 지금 사용할 수 있는 기능

[Windows 앱](https://github.com/HanChangHun/iphonedesk/releases)은 USB나 등록한 Wi-Fi로 iPhone에 연결됩니다. 보기 전용, 마우스 제스처, PC 키보드 입력과 선택적 클립보드 동기화를 지원합니다. 로컬 명령은 사용자가 허용한 공유에서만 쓸 수 있습니다. [시작 조건](README.ko.md#시작하기)을 먼저 확인하세요.

[PR #5](https://github.com/HanChangHun/iphonedesk/pull/5)를 `main`에 병합해 [이슈 #1](https://github.com/HanChangHun/iphonedesk/issues/1)을 해결했습니다. [개발 환경](docs/DEVELOPMENT.ko.md#개발-환경)을 준비한 뒤 `.\.venv\Scripts\python.exe -B deskctl.py --version`을 실행하면 iPhone 연결 없이 버전을 확인할 수 있습니다. 1.0.0 설치 파일에는 아직 이 기능이 없습니다.

## 처음 참여할 때

| 분야 | 작업 | 확인 방법 |
| --- | --- | --- |
| 접근성 | [Ctrl+K 문장 작성란에 이름 지정](https://github.com/HanChangHun/iphonedesk/issues/2) | 메뉴 언어를 바꿔도 글이 유지되는지 확인합니다. |
| 문서 | [시연 GIF에 글로 된 설명 추가](https://github.com/HanChangHun/iphonedesk/issues/3) | 영상을 보지 않고도 순서를 따라갈 수 있는지 확인합니다. |
| 업데이트 | [자동 확인을 건너뛰는 조건 테스트](https://github.com/HanChangHun/iphonedesk/issues/4) | 가상 시계로 업데이트가 시작되는 시점을 확인합니다. |

지금 참여할 수 있는 작업은 [열린 입문 이슈](https://github.com/HanChangHun/iphonedesk/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)에서 확인하세요.

## 다음 우선순위

- **첫 연결.** Apple 기기 앱이 없는 경우, 신뢰를 승인하지 않은 경우, 잠금 상태, 개발자 모드 메뉴가 숨겨진 경우를 구분해 안내합니다. 새 Windows 계정에서 확인하고, 신뢰 승인은 iPhone에서 직접 하도록 유지합니다.
- **Wi-Fi 복구.** 절전, 주소 변경, 연결 끊김 이후의 다음 행동을 분명하게 안내합니다. 연결 전에 등록한 기기인지 다시 확인합니다. iPhone을 여러 대 등록한 환경도 점검합니다.
- **글 입력과 화질.** 서로 다른 화면 배율에서 한글과 영어를 빠르게 입력하거나 스크롤하고 창 크기를 바꿔 봅니다. 글자 누락과 중복을 화면 표시 지연과 구분합니다. 제보 시에는 가상 데이터를 사용합니다.
- **설치와 업데이트.** 이전 버전에서의 업그레이드, 다운로드 중단, 설정을 유지한 복구를 확인합니다. 기기 연결 없이 업데이트를 검사할 수 있도록 유지합니다.

## 추가로 살펴볼 내용

개발자 모드가 필요한 범위를 줄이면 첫 설정이 쉬워집니다. 현재 [화면 공유 방식](https://doronz88.github.io/pymobiledevice3/latest/guides/screen-mirroring/)은 보기 전용에도 개발자 모드가 필요합니다. 다른 방식은 필요한 권한과 실제 기기 동작을 검증한 뒤 지원 여부를 정합니다.

Windows와 iPhone에 집중합니다. 잠금 화면이나 앱 보호 기능을 우회하거나 인터넷에 원격 조작 포트를 여는 기능은 다루지 않습니다.

필요한 기능과 성공 여부를 확인할 방법을 적어 [제안해 주세요](https://github.com/HanChangHun/iphonedesk/issues/new/choose). [보안 문제는 비공개로 제보하세요](SECURITY.md#한국어).
