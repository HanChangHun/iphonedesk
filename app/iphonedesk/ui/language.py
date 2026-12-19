"""Desktop captions. Device names, addresses and the user's text never go through this table."""

import ctypes
import re


def windows_language():
    """The Windows display language is independent of the current keyboard layout."""
    try:
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):
        return "en"
    return "ko" if (langid & 0x3FF) == 0x12 else "en"  # PRIMARYLANGID == LANG_KOREAN


class Language:
    def __init__(self, choice):
        self.choice = choice if choice in ("ko", "en") else "auto"
        self.code = windows_language() if self.choice == "auto" else self.choice

    def __call__(self, source):
        if self.code == "ko" or not source:
            return source
        if source in ENGLISH:
            return ENGLISH[source]
        # Only the worker's own formatted messages need substitution.
        stamp = re.fullmatch(r"(\d\d:\d\d:\d\d  ·  )(.+)", source)
        if stamp:
            return stamp[1] + self(stamp[2])
        sessions = re.fullmatch(
            r"활성 미디어 세션 (\d+)개가 있습니다\. iPhone에서 연결 기록을 확인하세요\.", source
        )
        if sessions:
            count = sessions[1]
            noun = "session" if count == "1" else "sessions"
            return f"{count} active media {noun}. Check your iPhone’s connection history."
        for prefix in ERROR_PREFIXES:
            if source.startswith(prefix):
                return ENGLISH[prefix] + source[len(prefix) :]
        if source.endswith(PASTE_SUFFIX):
            return self(source.removesuffix(PASTE_SUFFIX)) + ENGLISH[PASTE_SUFFIX]
        return source


PASTE_SUFFIX = "  ·  붙여넣기 키 전송"
ERROR_PREFIXES = (
    "USB 연결을 확인해 주세요. (",
    "전송 결과를 확인하지 못했습니다. (",
    "iPhone 잠금과 USB 연결을 확인해 주세요. (",
)

ENGLISH = {
    "이전 영상만 보관 · F9": "Buffer paused · F9",
    "미저장 기록 지우기": "Discard unsaved replay",
    "영상이 멈추기 전의 기록만 남았습니다. F9로 저장하세요.": "Only the pre-stall replay remains. Press F9 to save it.",
    "선택한 iPhone과 달라서 다시 연결하지 않았습니다.": "The iPhone did not match your selection. Reconnection stopped.",
    "이전 공유가 끝나기를 기다리고 있습니다.": "Waiting for the previous sharing session to end.",
    "재생 오디오를 사용할 수 없습니다. 화면 공유는 계속됩니다.": "Audio is unavailable. Screen sharing will continue.",
    "영상을 저장했습니다. 메뉴에서 저장 폴더를 열 수 있습니다.": "Video saved. Open the folder from the menu.",
    "영상과 진단 ZIP을 저장했습니다. 공유하기 전에 영상을 확인하세요.": "Video and diagnostic ZIP saved. Review the video before sharing.",
    "영상은 저장했지만 진단 ZIP을 만들지 못했습니다. 디스크 공간을 확인하세요.": "Video saved. Couldn’t create the ZIP. Check free space.",
    "영상을 저장하지 못했습니다. 저장 폴더와 디스크 공간을 확인하세요.": "Couldn’t save the video. Check the folder and free space.",
    "최근 화면을 보관하지 못해 버퍼를 비웠습니다.": "Couldn’t buffer video. The replay buffer has been cleared.",
    "아직 저장할 화면이 없습니다. 잠시 후 다시 시도하세요.": "No frames to save yet. Try again in a moment.",
    "이전 파일을 저장하고 있습니다. 잠시 후 다시 시도하세요.": "Still saving the previous file. Try again in a moment.",
    "원본 크기 PNG를 저장했습니다. 메뉴에서 저장 폴더를 열 수 있습니다.": "Full-resolution PNG saved. Open the folder from the menu.",
    "스크린샷을 저장하지 못했습니다. iPhone 화면 상태와 저장 폴더를 확인하세요.": "Couldn’t save a screenshot. Check the iPhone screen and destination folder.",
    "최근 화면을 저장하고 있습니다.": "Saving the replay…",
    "잠금이 해제된 앱에서 새 화면을 받은 뒤 다시 시도하세요.": "Wait for a new frame from an unlocked app and try again.",
    "화면 상태가 바뀌어 녹화와 재생을 중지하고 미저장 버퍼를 비웠습니다.": "Screen state changed. Recording and audio stopped. Unsaved replay cleared.",
    "같은 iPhone에 다시 연결하고 있습니다. 취소하면 재시도를 멈춥니다.": "Reconnecting to the same iPhone. Cancel to stop trying.",
    "영상을 기다리고 있습니다. 입력을 일시 중지했습니다.": "Waiting for video. Input paused.",
    "대체 화면 · 입력 일시 중지": "Still preview · Input paused",
    "영상에 개인 정보가 담길 수 있습니다. 공유하기 전에 직접 확인하세요.": "The video can show private information. Review it before sharing.",
    "새 영상이 도착해 화면 공유를 재개했습니다.": "Live video has resumed.",
    "녹화 및 스크린샷": "Recording and screenshots",
    "원본 크기 PNG 저장": "Save full-resolution PNG",
    "최근 30초 보관": "Buffer the last 30 seconds",
    "진단 옵션": "Diagnostics",
    "터치와 드래그 표시": "Show taps and drags",
    "FPS와 디코딩 시간 표시": "Show FPS, decode time and skips",
    "진단 ZIP 함께 저장": "Also save a diagnostic ZIP",
    "저장 위치를 열지 못했습니다.": "Couldn’t open the saved item.",
    "iPhone 버튼": "iPhone buttons",
    "음량 높이기": "Volume up",
    "음량 낮추기": "Volume down",
    "Siri 호출": "Activate Siri",
    "iPhone 잠그기": "Lock iPhone",
    "홈 바 클릭과 더블클릭": "Click or double-click the Home bar",
    "연결 설정": "Connection settings",
    "사용 통계 공유": "Share usage statistics",
    "통계 전송 꺼짐 (서버 미설정)": "Sharing off (no server)",
    "이 PC에서만 시험합니다. 앱을 닫으면 수신기가 멈추고 동의도 만료됩니다. 집계 파일은 직접 삭제할 수 있습니다.": (
        "This test stays on this PC. Closing the app stops the receiver and ends your consent. "
        "You can delete the totals file yourself."
    ),
    "하루에 iPhone 화면을 5분 이상 표시하면 앱 버전과 최근 7일 중 3일 이상 이 기준을 채웠는지만 하루 한 번 보냅니다. 날짜는 UTC 기준입니다.": (
        "After 5 minutes of visible iPhone video in a UTC day, we send the app version and whether "
        "you reached 5 minutes on at least 3 of the last 7 days. We send this once a day."
    ),
    "화면, 입력, 기기 식별자와 진단 요약은 보내지 않습니다. 오늘의 누적 시간과 최근 7일의 사용 여부는 이 PC에만 저장합니다. 연결 설정에서 공유를 끄면 지웁니다.": (
        "We exclude the screen, input, device IDs and diagnostic reports. Today’s total and 7 days of "
        "activity flags stay on this PC. Turn sharing off in Connection settings to clear them."
    ),
    "서버는 접속 IP를 볼 수 있으며 일별 합계만 30일간 보관합니다. 동의하지 않아도 모든 기능을 쓸 수 있습니다.": (
        "The server can see your IP in transit and keeps only daily totals for 30 days. "
        "All features work without sharing."
    ),
    "동의하고 켜기": "Agree and enable",
    "설정을 저장하지 못했습니다. 이번 실행에서는 통계를 보내지 않습니다.": (
        "Couldn’t save this preference. Sharing is off for this run."
    ),
    "연결 진단 요약": "Connection report",
    "연결 진단 요약…": "Connection report…",
    "요약 복사": "Copy report",
    "복사 완료": "Copied",
    "GitHub 공개 제보": "Public GitHub form",
    "브라우저 열기 실패": "Browser unavailable",
    "이번 실행 중 기기 검색 결과와 직접 시도한 연결을 표시합니다. 첫 화면을 받으면 성공으로 셉니다.": (
        "Device discovery and connections you started since opening the app. "
        "A connection succeeds when the first frame arrives."
    ),
    "요약은 자동으로 보내지 않습니다. 내용을 확인하고 필요한 부분만 제보 양식에 붙여넣으세요. 영상이나 진단 ZIP은 제외하세요.": (
        "This report stays here. Review it and paste only what you want to share. "
        "Leave out videos and diagnostic ZIPs."
    ),
    "같은 iPhone에 자동 재연결": "Auto-reconnect to this iPhone",
    "최근 30초 보관 중": "30s buffer on",
    "먼저 녹화 메뉴에서 최근 30초 보관을 켜세요.": "Turn on the 30-second buffer in Recording and screenshots first.",
    "녹화 중지 및 저장": "Stop and save recording",
    "화면 녹화 시작": "Start screen recording",
    "영상이 멈추면 임시 화면만 표시합니다. 입력과 저장은 중지됩니다.": "If live video stops, only a still preview is shown. Input and saving are paused.",
    "창 크기": "Window size",
    "작게\tF7": "Smaller\tF7",
    "크게\tF8": "Larger\tF8",
    "저장한 파일": "Saved files",
    "마지막 파일 확인": "Review last file",
    "저장 폴더 열기": "Open folder",
    "중단 시 대체 화면 허용": "Allow stills if video stops",
    "오디오 연결 중": "Starting audio",
    "오디오 켜짐": "Audio on",
    "최근 30초 저장\tF9": "Save last 30 seconds\tF9",
    "iPhone 재생 오디오": "Play iPhone audio",
    "메뉴 열기": "Open menu",
    "창 작게 · 크게": "Smaller or larger window",
    "최근 30초 저장": "Save last 30 seconds",
    "첫 연결 준비": "Set up your iPhone",
    "PC와 iPhone을 같은 네트워크에 연결하세요.": "Connect your PC and iPhone to the same network.",
    "USB로 시작할 때는 Apple 기기 설치": "For USB, install Apple Devices",
    "무선 등록을 누르고 iPhone에서 이 PC를 선택하세요.": "Choose Wi-Fi setup, then select this PC on your iPhone.",
    "USB 찾기": "Find USB",
    "찾는 중…": "Searching…",
    "무선 등록": "Wi-Fi setup",
    "케이블 없이 등록…": "Pair without a cable…",
    "등록 시작": "Start pairing",
    "등록 취소": "Cancel setup",
    "이 기기 등록": "Add iPhone",
    "무선 등록을 준비하고 있습니다.": "Preparing wireless pairing.",
    "등록을 취소하고 있습니다.": "Cancelling wireless pairing.",
    "iPhone 확인": "Confirm iPhone",
    "iPhone에 인증번호 입력": "Enter on iPhone",
    "PC의 네트워크 주소": "PC network address",
    "iPhone과 같은 네트워크에 연결된 PC의 주소를 선택하세요.": "Choose the PC address on your iPhone’s network.",
    "iOS 27 이상에서 개발자 모드를 켜고 PC와 같은 네트워크에 연결하세요. 개발자 메뉴가 보이지 않으면 USB로 시작하세요.": (
        "Use iOS 27 or later, enable Developer Mode and join the same network as your PC. "
        "If Developer settings are missing, start with USB."
    ),
    "신뢰하는 네트워크에서만 진행하세요. 이 PC가 최대 2분 동안 주변 기기에 표시되며 iPhone에서는 Mac으로 보일 수 있습니다.": (
        "Use a trusted network. This PC will be discoverable for up to two minutes and may appear as a Mac on your iPhone."
    ),
    "번호를 입력하면 iPhone에 페어링 기록이 남을 수 있습니다. PC에서 승인하면 이 기기의 화면을 보고 조작할 수 있습니다.": (
        "Your iPhone may keep a pairing after you enter the code. Approving on this PC lets you view "
        "and control that iPhone."
    ),
    "처음 연결할 때 Apple 개발자 이미지를 내려받을 수 있습니다.": (
        "The first connection may download an Apple developer image."
    ),
    "2분 안에 iPhone의 설정 → 개발자 → 페어링된 Mac(Paired Macs)에서 위 이름을 선택하고 페어링을 누르세요.": (
        "Within two minutes, open Settings → Developer → Paired Macs on your iPhone. "
        "Select the name above and tap Pair."
    ),
    "방금 선택한 iPhone에만 이 번호를 입력하세요. 직접 시작하지 않았다면 취소하세요.": (
        "Enter this code only on your iPhone. Cancel if you did not start pairing."
    ),
    "번호를 입력한 iPhone이 맞으면 1분 안에 등록하세요. 이 PC에서 연결을 허용합니다. 화면 공유는 따로 시작합니다.": (
        "If you entered the code on this iPhone, add it to this PC within one minute. Screen sharing stays off."
    ),
    "등록했습니다. iPhone을 선택하고 Wi-Fi 연결을 누르세요.": "Paired. Select your iPhone and choose Use Wi-Fi.",
    "무선 등록이 이미 완료되었습니다. Wi-Fi 관리에서 확인하세요.": (
        "Pairing had already finished. Check Manage Wi-Fi."
    ),
    "같은 공유기에 연결된 PC의 사설 IPv4 주소가 필요합니다. USB로도 등록할 수 있습니다.": (
        "Use a private IPv4 network shared by your PC and iPhone. You can also pair by USB."
    ),
    "무선 등록을 시작하지 못했습니다. PC 네트워크와 방화벽 설정을 확인하세요.": (
        "Couldn’t start wireless pairing. Check the network and firewall settings on the PC."
    ),
    "무선 등록 시간이 지났습니다. iPhone의 개발자 설정을 확인한 뒤 다시 시도하세요.": (
        "Pairing timed out. Check Developer settings on your iPhone and try again."
    ),
    "무선 등록을 완료하지 못했습니다. iPhone에서 등록 상태를 확인하고 잠시 후 다시 시도하세요.": (
        "Pairing failed. Check the pairing status on your iPhone and wait a moment before trying again."
    ),
    "iPhone 기기 정보를 확인하지 못해 등록하지 않았습니다.": "Couldn’t verify the iPhone. No registration was saved.",
    "기존 페어링을 유지했습니다. iPhone에서 이번에 추가한 PC를 확인하고 기존 Wi-Fi 연결을 사용하거나 USB로 다시 등록하세요.": (
        "Kept the existing pairing. Review the new entry on your iPhone. Use the existing Wi-Fi connection "
        "or pair again over USB."
    ),
    "이 PC에 등록 정보를 저장하지 못했습니다. iPhone에서 페어링 상태를 확인하세요.": (
        "Couldn’t save the pairing on this PC. Check the pairing status on your iPhone."
    ),
    "Wi-Fi 관리에서 무선 등록을 시작하거나 USB로 등록하세요.": "Start pairing in Manage Wi-Fi or pair by USB.",
    "Wi-Fi로 개발자 이미지를 준비하지 못했습니다. 인터넷 연결을 확인하거나 USB로 한 번 연결하세요.": (
        "Couldn’t prepare the developer image over Wi-Fi. Check your internet connection or connect once over USB."
    ),
    "선택한 iPhone이 바뀌어 연결을 중단했습니다.": "The selected iPhone changed. Connection stopped.",
    "개발자 이미지를 준비했습니다. Wi-Fi로 다시 연결하고 있습니다.": "Developer image ready. Reconnecting over Wi-Fi.",
    "케이블 없이 처음 등록하려면 기기 선택 화면에서 ⋯ → Wi-Fi 관리 → 케이블 없이 등록을 선택하세요.": (
        "To pair wirelessly, choose ⋯ → Manage Wi-Fi → Pair without a cable on the device picker."
    ),
    "iPhone 찾기": "Find iPhone",
    "설정 → 개인정보 보호 및 보안에서 개발자 모드를 켜세요.": "Turn on Developer Mode in Settings → Privacy & Security.",
    "이미지를 읽을 수 없습니다.": "Couldn’t read the image.",
    "이미지가 너무 큽니다. 화면 일부를 복사해 주세요.": "This image is too large. Copy a smaller area.",
    "PNG로 변환할 수 없습니다.": "Couldn’t convert the image to PNG.",
    "PNG 이미지가 8 MB를 넘습니다.": "The PNG exceeds 8 MB.",
    "닫기": "Close",
    "취소": "Cancel",
    "확인": "OK",
    "PC 키보드": "PC keyboard",
    "PC 한/영": "Type on PC",
    "iPhone 입력란을 클릭한 뒤 PC 한/영 키로 입력하세요.\n글자가 완성되면 자동으로 붙여넣습니다. 길게 작성하려면 Ctrl+K를 누르세요.": (
        "Click a text field on the iPhone and type in the language selected on your "
        "PC.\nPause to insert the text. Use Ctrl+K for longer messages."
    ),
    "Windows에서 조합 중입니다. 스페이스로 확정하거나 Esc로 취소하세요.": (
        "Windows is composing text. Press Space to finish or Esc to cancel."
    ),
    "보류한 글이 있습니다. Enter로 입력하거나 Esc로 취소하세요.": "Draft on hold. Press Enter to insert it or Esc to cancel.",
    "Enter로 보류한 글을 입력하거나 Esc로 취소하세요.": "Press Enter to insert the draft or Esc to cancel.",
    "iPhone 화면": "iPhone screen",
    "위로 밀기": "Swipe up",
    "홈": "Home",
    "앱 전환기": "App Switcher",
    "항상 위에 표시": "Always on top",
    "메뉴 및 단축키": "Menu and shortcuts",
    "최소화  ·  연결 유지": "Minimize  ·  Stay connected",
    "최대화": "Maximize",
    "닫기  ·  Alt+F4": "Close  ·  Alt+F4",
    "iPhone 선택": "Choose an iPhone",
    "기기 새로고침  ·  F5": "Refresh devices  ·  F5",
    "연결할 iPhone": "Available iPhones",
    "USB 연결": "Use USB",
    "화면 공유 상태 확인": "Check sharing",
    "화면 전송을 시작하지 않고 선택한 iPhone의 활성 미디어 세션 수를 확인합니다.": (
        "Check the number of active media sessions on this iPhone without starting a stream."
    ),
    "보기 전용": "View only",
    "화면만 봅니다. 터치, 키보드, 클립보드 입력 장치를 연결하지 않습니다.": (
        "View the screen without connecting touch, keyboard or clipboard input."
    ),
    "iPhone에 입력할 텍스트": "Text to enter on iPhone",
    "한글·텍스트 입력 후 Enter": "Type text and press Enter",
    "선택한 iPhone 입력란에 붙여넣기": "Paste into the selected iPhone field",
    "알림 센터  ·  Ctrl+↓": "Notification Center  ·  Ctrl+↓",
    "전체 화면  ·  F11": "Full screen  ·  F11",
    "홈  ·  휠 클릭 / Ctrl+H": "Home  ·  Middle click / Ctrl+H",
    "앱 전환기  ·  Ctrl+↑": "App Switcher  ·  Ctrl+↑",
    "문장 작성  ·  Ctrl+K": "Compose  ·  Ctrl+K",
    "이 PC의 마지막 연결   ": "Last session on this PC   ",
    "이전 공유가 끝났는지 보려면 ‘화면 공유 상태 확인’을 누르세요.": (
        "Select Check sharing to see if the previous session ended."
    ),
    "이전 공유가 끝났는지 iPhone의 기기 허브에서 확인하세요.": (
        "Check Device Hub on your iPhone to see if the previous session ended."
    ),
    "iPhone을 찾고 있습니다…": "Looking for iPhones…",
    "선택했던 iPhone이 없습니다. 연결할 기기를 다시 선택하세요.": (
        "The selected iPhone is no longer available. Select a device again."
    ),
    "iPhone 다시 찾기": "Find iPhone again",
    "Wi-Fi 찾기": "Retry Wi-Fi",
    "Wi-Fi 재등록": "Pair again",
    "Wi-Fi 찾는 중…": "Searching…",
    "이 PC에 iPhone 추가": "Add iPhone to this PC",
    "연결 취소": "Cancel connection",
    "종료 중…": "Stopping…",
    "Wi-Fi 연결": "Use Wi-Fi",
    "Wi-Fi 등록": "Set up Wi-Fi",
    "같은 네트워크에서 선택한 iPhone에 연결": "Connect to the selected iPhone on this network",
    "신뢰한 iPhone을 USB로 등록": "Use USB to pair a trusted iPhone for Wi-Fi",
    "기기 추가": "Add device",
    "목록에서 빼기": "Remove",
    "Wi-Fi 목록에서 뺐습니다. PC의 페어링 권한은 iPhone에 남아 있습니다.": (
        "Removed from the Wi-Fi list. This PC is still paired."
    ),
    "Wi-Fi 목록에서 빼기": "Remove from Wi-Fi list",
    (
        "이 앱에서 선택한 iPhone을 무선으로 찾지 않게 할까요? USB 연결은 계속 사용할 수 있습니다.\n\n이 PC의 페어링 권한은 남습니다. "
        "권한까지 해제하려면 iPhone의 설정 → 개인정보 보호 및 보안 → 안전 점검을 여세요."
    ): (
        "Stop looking for this iPhone over Wi-Fi? You can still connect by USB.\n\nThis PC "
        "will stay paired. To revoke its access, open Settings → Privacy & Security → "
        "Safety Check on your iPhone."
    ),
    "iPhone 추가": "Add iPhone",
    "선택한 iPhone을 이 PC의 허용 목록에 추가할까요?\n\n기존 기기는 그대로 유지됩니다. Wi-Fi는 따로 등록해야 합니다.": (
        "Allow this iPhone on this PC?\n\nYour other iPhones will stay on the list. Set up Wi-Fi separately."
    ),
    (
        "이 iPhone을 Wi-Fi로 연결할 수 있도록 등록할까요?\n\n케이블을 빼도 이 PC에 무선 페어링 권한이 남습니다. 같은 네트워크에서 "
        "Wi-Fi 연결을 누르면 화면을 보고 조작할 수 있습니다. 개발자 모드가 필요합니다.\n\n페어링 해제는 iPhone의 설정 → 개인정보 보호 및 "
        "보안 → 안전 점검에서 할 수 있습니다."
    ): (
        "Set up Wi-Fi for this iPhone?\n\nThis PC will stay paired after you unplug the "
        "cable. Choose Use Wi-Fi on the same network to view and control your iPhone. "
        "Developer Mode is required.\n\nTo revoke pairing, open Settings → Privacy & "
        "Security → Safety Check on your iPhone."
    ),
    "화면 공유를 종료하는 중입니다.": "Stopping screen sharing…",
    "iPhone을 확인하고 있습니다.": "Checking your iPhone…",
    "Windows 한/영 키로 입력합니다.": "Typing with your Windows input language.",
    "iPhone 하드웨어 키보드 배열을 사용합니다.": "Using the iPhone hardware keyboard layout.",
    "터치와 키보드를 다시 연결하고 있습니다.": "Reconnecting touch and keyboard…",
    "이전 크기로": "Restore",
    "전체 화면 종료": "Exit full screen",
    "전체 화면": "Full screen",
    "PC에서 텍스트나 이미지를 복사해 주세요.": "Copy text or an image on your PC first.",
    "iPhone으로 복사하고 있습니다.": "Copying to iPhone…",
    "화면 회전\tCtrl+R": "Rotate screen\tCtrl+R",
    "전체 화면\tF11": "Full screen\tF11",
    "입력 설정": "Input settings",
    "로컬 명령 허용 · MCP": "Allow local commands · MCP",
    "대기": "Wait",
    "조작": "Control",
    "열람": "View",
    "화면": "Screen",
    "탭": "Tap",
    "쓸기": "Swipe",
    "입력": "Type",
    "버튼": "Button",
    "확인 번호": "Pairing code",
    "화면만 허용": "Allow screen only",
    "화면과 조작 허용": "Allow screen and control",
    "요청 받기": "Listen for requests",
    "로컬 명령 요청을 받을까요?": "Listen for local commands?",
    "1분 안에 사용할 도구에서 iphone_status 또는 deskctl status를 실행하세요.": "Run iphone_status or deskctl status in your chosen tool within one minute.",
    "도구와 앱에 표시된 확인 번호가 같을 때만 입력 설정에서 권한을 선택하세요. 승인 전에는 화면과 입력이 차단됩니다.": "Choose access in Input settings only if the codes in the tool and this app match. No screen or input access until you approve.",
    "입력 설정에서 확인 번호를 대조하고 권한을 선택하세요.": "Compare the codes and choose access in Input settings.",
    "Windows 잠금 상태를 확인할 수 없어 로컬 명령을 시작할 수 없습니다.": "Local commands require Windows lock notifications. Reopen iPhone Desk and try again.",
    "확인 번호가 일치하나요?": "Do the codes match?",
    "요청 프로그램": "Requesting program",
    "요청 프로그램의 경로를 확인하고, 직접 실행한 도구와 여섯 자리 번호가 일치할 때만 허용하세요.": "Check the program path. Approve only if the six digits match the tool you started.",
    "AI 도구가 화면을 읽으면 이미지가 해당 대화에 전달됩니다.": "An AI screen request sends the image to that conversation.",
    "이 도구가 화면을 읽고 터치와 글 입력을 보낼 수 있습니다. 최소화 중에도 작동합니다.": "This tool can read your screen, tap and type, even while the app is minimized.",
    "이 도구는 화면만 읽을 수 있습니다. 터치와 글 입력은 차단됩니다.": "This tool can only read your screen. Taps and typing are blocked.",
    "5분 동안 도구에서 입력을 보내지 않거나 Windows를 잠그면 권한이 해제됩니다.": "Access ends when you lock Windows or after five minutes without input from the tool.",
    "Windows 로그인 시 실행": "Start with Windows",
    "자동 실행 설정 불가": "Startup unavailable",
    "자동 실행 설정을 변경할 수 없습니다.": "Couldn’t change the startup setting.",
    "포터블": "Portable",
    "GitHub에서 보기": "View on GitHub",
    "새 버전이 있습니다. 업데이트 메뉴에서 GitHub를 여세요.": "An update is available. Open GitHub from Updates.",
    "배포 페이지를 열 수 없습니다.": "Couldn’t open the release page.",
    "업데이트": "Updates",
    "종료 시 설치 예정": "Installs on exit",
    "자동 업데이트": "Automatic updates",
    "지금 확인": "Check now",
    "확인 중…": "Checking…",
    "앱을 닫으면 업데이트합니다.": "The update will install when you close the app.",
    "업데이트를 확인할 수 없습니다.": "Couldn’t check for updates.",
    "업데이트 서명이 만료됐습니다. 공식 배포 페이지에서 새 버전을 확인하세요.": "The update signature expired. Check the official releases page for a newer version.",
    "업데이트 서명이 아직 유효하지 않습니다. PC의 날짜와 시간을 확인하세요.": "The update signature is not yet valid. Check your PC’s date and time.",
    "확인된 새 버전이 없습니다.": "No newer release was found.",
    "로컬 명령을 시작하지 못했습니다. 다른 iPhone Desk 창이 있는지 확인하세요.": "Could not start local commands. Check for another iPhone Desk window.",
    "로컬 명령을 껐습니다.": "Local commands are off.",
    "입력 설정에서 로컬 명령을 켜고 확인 번호를 대조한 뒤 화면 열람이나 조작을 허용하세요. 5분간 입력이 없으면 꺼집니다.": "Turn on local commands in Input settings, compare the codes and choose screen access or control. Access ends after five minutes without input.",
    "iPhone → PC 자동 복사": "Auto-copy from iPhone",
    "이 iPhone에서 새로 복사한 내용을 최소화 중에도 PC로 가져옵니다.": (
        "New copies from this iPhone will reach the PC even when minimized."
    ),
    "iPhone에서 PC로 자동 복사를 껐습니다.": "Auto-copy from iPhone is off.",
    "iPhone 클립보드에 다시 연결하고 있습니다.": "Reconnecting to the iPhone clipboard.",
    "PC 클립보드가 사용 중입니다. iPhone에서 다시 복사하세요.": (
        "The Windows clipboard is busy. Copy again on your iPhone."
    ),
    "PC 키보드로 입력": "Use PC keyboard",
    "iPhone 화면 키보드 복원": "Restore iPhone keyboard",
    "입력 다시 연결\tF5": "Reconnect input\tF5",
    "PC에서 붙여넣기\tCtrl+V": "Paste from PC\tCtrl+V",
    "iPhone에 복사만 하기\tCtrl+Shift+V": "Copy to iPhone only\tCtrl+Shift+V",
    "Wi-Fi 관리": "Manage Wi-Fi",
    "IP 주소로 찾기…": "Find by IP address…",
    "IP 주소로 찾기": "Find by IP address",
    "iPhone의 IPv4 주소": "iPhone IPv4 address",
    "확인 후 저장": "Verify and save",
    "저장 주소 지우기": "Forget address",
    "iPhone의 설정 → Wi-Fi에서 연결된 네트워크 옆 ⓘ를 누르고 IPv4 주소를 확인하세요.": "On your iPhone, open Settings → Wi-Fi. Tap ⓘ next to the current network to find its IPv4 address.",
    "등록한 iPhone이 응답하면 이 PC에 주소를 저장합니다. 화면 공유는 시작하지 않습니다.": "This PC saves the address only if the paired iPhone responds. Screen sharing stays off.",
    "저장한 주소를 지우려면 입력란을 비우세요.": "Clear the field to forget the saved address.",
    "IP 주소를 확인하고 있습니다.": "Checking the IP address…",
    "이 PC에 주소를 저장했습니다. Wi-Fi 연결을 누르세요.": "Address saved on this PC. Choose Use Wi-Fi to connect.",
    "저장한 주소를 지웠습니다. 자동 검색은 계속됩니다.": "Address forgotten. Automatic discovery is still on.",
    "iPhone의 사설 IPv4 주소를 입력해 주세요.": "Enter your iPhone’s private IPv4 address.",
    "이 PC와 같은 네트워크에 있는 iPhone의 IP 주소를 입력하세요.": "Enter the address of an iPhone on this PC’s local network.",
    "이 주소에서 등록한 iPhone을 확인하지 못했습니다. 주소와 Wi-Fi를 확인하세요.": "The paired iPhone did not respond at this address. Check the IP address and Wi-Fi.",
    "이 PC에 Wi-Fi 주소 설정을 저장하지 못했습니다.": "Couldn't save the Wi-Fi address settings on this PC.",
    "USB로 Wi-Fi 다시 등록": "Pair again over USB",
    "사용법과 단축키\tF1": "Help and shortcuts\tF1",
    "화면 공유 종료": "Stop sharing",
    "사용법과 단축키": "Help and shortcuts",
    "iPhone 입력란을 클릭하고 PC로 입력하면 하단에 글자가 보입니다. 잠시 멈추면 iPhone 클립보드를 통해 글이 들어갑니다.": (
        "Click an iPhone text field and type on your PC. Your text appears above the bottom controls. "
        "Pause to insert it through the iPhone clipboard."
    ),
    "최소화해도 연결은 유지됩니다. 공유를 끝내려면 ⋯ 메뉴에서 화면 공유 종료를 선택하거나 창을 닫으세요.": (
        "Minimizing keeps you connected. Choose ⋯ → Stop sharing or close the window to end sharing."
    ),
    "암호 입력과 결제는 iPhone에서 직접 처리하세요.": "Enter passwords and make payments on your iPhone.",
    "USB와 Wi-Fi 모두 개발자 모드가 필요합니다. 기기 허브에는 이 PC가 Mac으로 표시될 수 있습니다.": (
        "USB and Wi-Fi both require Developer Mode. Device Hub may identify this PC as a Mac."
    ),
    "화면만 보려면 연결 전에 보기 전용을 선택하세요. 조작하려면 공유를 끝내고 선택을 해제한 뒤 다시 연결하세요.": (
        "Select View only before connecting to watch without controls. To restore "
        "controls, stop sharing, clear View only and reconnect."
    ),
    "기기 새로고침 · 입력 다시 연결": "Refresh devices · Reconnect input",
    "홈 · 앱 전환기": "Home · App Switcher",
    "알림 센터": "Notification Center",
    "뒤로 가기": "Back",
    "우클릭  /  Alt + ←": "Right click  /  Alt + ←",
    "확대 · 축소": "Zoom in or out",
    "Ctrl + 휠": "Ctrl + wheel",
    "화면 회전 · 전체 화면": "Rotate · Full screen",
    "문장 작성": "Compose",
    "붙여넣기 · 복사만 하기": "Paste · Copy only",
    "연결 도구가 종료되었습니다. 창을 다시 열어 주세요.": "The connection service stopped. Reopen iPhone Desk.",
    "연결할 iPhone을 선택하세요.": "Select an iPhone to connect.",
    "화면 수신이 늦어 입력을 취소했습니다. 화면이 움직이면 다시 시도하세요.": (
        "Waiting for a fresh picture. Input canceled. Check the screen before trying again."
    ),
    "입력이 지연되어 취소했습니다. 다시 시도해 주세요.": "Input timed out. Try again.",
    "입력 연결이 바뀌어 대기 중인 동작을 취소했습니다.": "Pending input was canceled when the controls changed.",
    "카메라나 마이크를 사용 중입니다. 사용을 마치면 다시 연결해 주세요.": (
        "The camera or microphone is in use. Reconnect when you’re finished."
    ),
    "iPhone 잠금을 풀고 다시 시도하세요.": "Unlock your iPhone and try again.",
    "USB 페어링 정보를 확인하지 못했습니다. Apple 기기 앱에서 연결을 확인하세요.": (
        "Couldn’t verify USB pairing. Check the connection in Apple Devices."
    ),
    "응답이 없습니다. iPhone 잠금과 USB 연결을 확인해 주세요.": "No response. Unlock your iPhone and check the USB cable.",
    "USB 연결을 확인해 주세요. (": "Check the USB connection. (",
    "입력 대기열이 가득 차서 취소했습니다.": "Input canceled because the queue is full.",
    "텍스트 붙여넣기 키를 보냈습니다.": "Sent the paste shortcut.",
    "  ·  붙여넣기 키 전송": "  ·  Paste shortcut sent",
    "가상 키보드를 분리했습니다.": "Virtual keyboard disconnected.",
    "터치와 키보드를 다시 연결했습니다.": "Touch and keyboard reconnected.",
    "전송 결과를 확인하지 못했습니다. (": "Couldn’t confirm the transfer. (",
    "입력 연결이 중단되었습니다. 화면 공유를 다시 시작해 주세요.": "Input disconnected. Restart screen sharing.",
    "입력을 다시 연결했습니다. 방금 한 동작을 다시 시도해 주세요.": "Input reconnected. Try your last action again.",
    "새 화면을 받지 못해 공유를 종료했습니다. 다시 연결해 주세요.": (
        "Sharing ended because the video stopped updating. Please reconnect."
    ),
    "iPhone 연결이 끊겼습니다.": "iPhone disconnected.",
    "영상 스트림이 중단되었습니다.": "The video stream ended.",
    "영상 수신이 중단되었습니다. 다시 연결해 주세요.": "Video interrupted. Please reconnect.",
    "화면을 기다리고 있습니다. iPhone 잠금을 풀어 주세요.": "Waiting for a picture. Unlock your iPhone.",
    "보기 전용으로 연결하는 중입니다.": "Connecting in view-only mode…",
    "화면과 터치 입력을 연결하는 중입니다.": "Connecting the display and touch controls…",
    "연결을 종료하는 중입니다.": "Disconnecting…",
    "iPhone의 공유 종료를 확인하지 못했습니다. 기기 허브에서 확인해 주세요.": (
        "Couldn’t confirm that sharing stopped. Check Device Hub on your iPhone."
    ),
    "기기를 찾지 못했습니다. 새로고침하세요.": "No device found. Refresh and try again.",
    "화면 공유 상태를 확인하고 있습니다.": "Checking screen sharing…",
    "화면 서비스가 실행 중입니다. iPhone에서 연결 기록을 확인하세요.": (
        "The screen service is running. Check the connection history on your iPhone."
    ),
    "현재 기기 허브 화면 공유가 없습니다.": "Device Hub shows no active screen sharing.",
    "USB로 연결한 iPhone을 확인하고 있습니다.": "Checking the iPhone connected over USB…",
    "iPhone을 추가했습니다. 연결 방식을 선택하세요.": "iPhone added. Choose a connection.",
    "USB로 연결한 iPhone을 Wi-Fi에 등록하고 있습니다.": "Pairing the USB-connected iPhone for Wi-Fi…",
    "등록했습니다. 이제 Wi-Fi로 연결할 수 있습니다.": "Wi-Fi is ready. You can connect wirelessly.",
    "선택한 iPhone의 Wi-Fi 연결을 확인하고 있습니다.": "Checking Wi-Fi for the selected iPhone…",
    "iPhone에 연결하는 중입니다.": "Connecting to iPhone…",
    "개발자 이미지 상태를 확인해 주세요. iPhone 재연결이 필요합니다.": "Check the developer image and reconnect the iPhone.",
    "Apple 개발자 이미지를 준비하고 있습니다.": "Preparing the Apple developer image…",
    "같은 네트워크에서 iPhone의 Wi-Fi와 잠금 해제를 확인해 주세요.": (
        "Unlock your iPhone and check that both devices are on the same network."
    ),
    "기기 목록을 새로고침해 주세요.": "Refresh the device list.",
    "USB  ·  이 PC에 추가 필요": "USB  ·  Add to this PC",
    "저장된 기기  ·  Wi-Fi 응답 없음": "Saved  ·  No Wi-Fi reply",
    "Wi-Fi  ·  등록 확인 필요": "Wi-Fi  ·  Check pairing",
    "Wi-Fi  ·  PC 네트워크 확인": "Wi-Fi  ·  Check PC network",
    "USB 기기가 바뀌었습니다. 다시 연결하고 새로고침하세요.": "The USB device changed. Reconnect and refresh.",
    "USB 응답이 늦습니다. iPhone 잠금을 풀고 다시 찾아보세요.": "USB timed out. Unlock your iPhone and try again.",
    "USB 기기 정보를 읽지 못했습니다. Apple 기기 앱에서 연결을 확인하세요.": (
        "Couldn’t read the USB device. Check the connection in Apple Devices."
    ),
    "추가할 iPhone을 USB로 연결해 주세요.": "Connect the iPhone you want to add by USB.",
    "PC를 iPhone과 같은 공유기의 Wi-Fi 또는 유선 LAN에 연결해 주세요.": (
        "Connect the PC to the same router as your iPhone over Wi-Fi or Ethernet."
    ),
    "iPhone에서 이 PC를 신뢰한 뒤 새로고침하세요.": "Trust this PC on your iPhone, then refresh.",
    "USB 기기를 찾을 수 없습니다. Apple 기기 앱을 확인하세요.": "No USB device found. Check the Apple Devices app.",
    "무선 등록을 확인할 수 없습니다. USB로 다시 등록하세요.": "Couldn’t confirm Wi-Fi pairing. Pair again over USB.",
    "iPhone의 잠금을 풀고 USB로 연결해 주세요.": "Unlock your iPhone and connect it by USB.",
    "iPhone 잠금을 풀고 PC와 같은 네트워크에 연결하세요. 위쪽 메뉴의 Wi-Fi 관리에서 IP 주소로도 찾을 수 있습니다.": (
        "Unlock your iPhone on the same network. To search by IP address, choose Manage Wi-Fi from the menu."
    ),
    "등록한 iPhone과 달라서 Wi-Fi 연결을 중단했습니다.": "Wi-Fi stopped because the iPhone didn’t match the paired device.",
    "설정 → 개인정보 보호 및 보안에서 개발자 모드를 켜 주세요.": "Turn on Developer Mode in Settings → Privacy & Security.",
    "등록한 기기 정보를 읽을 수 없습니다.": "Couldn’t read the list of trusted devices.",
    "이 PC에 등록된 iPhone 정보가 없습니다.": "No iPhone is registered on this PC.",
    "기기 허용 목록을 비울 수 없습니다.": "The list of trusted devices cannot be empty.",
    "기기 설정을 저장하지 못했습니다. 폴더의 쓰기 권한을 확인해 주세요.": (
        "Couldn’t save device settings. Check the folder permissions."
    ),
    "iPhone Desk에서 연결할 iPhone을 선택해 주세요.": "Select the iPhone in iPhone Desk.",
    "선택한 iPhone의 잠금을 풀고 USB로 연결해 주세요.": "Unlock the selected iPhone and connect it by USB.",
    "iOS 버전을 확인하지 못했습니다. iPhone을 다시 연결하세요.": "Couldn’t check the iOS version. Reconnect the iPhone.",
    "이 화면 공유 방식은 iOS 27 이상에서 사용할 수 있습니다.": "This screen sharing method requires iOS 27 or later.",
    "iPhone에서 이 컴퓨터를 신뢰해 주세요.": "Trust this computer on your iPhone.",
    "USB에 연결한 기기가 iPhone인지 확인해 주세요.": "Make sure the USB device is an iPhone.",
    "알림 센터를 닫고 잠금이 해제된 앱에서 입력해 주세요.": "Close Notification Center and type in an unlocked app.",
    "iPhone 화면 상태를 확인하지 못했습니다. 다시 연결해 주세요.": "Couldn’t check the iPhone display. Please reconnect.",
    "iPhone 화면을 켜고 잠금을 풀어 주세요.": "Wake and unlock your iPhone.",
    "iPhone에서 잠금을 풀거나 알림 센터를 닫아 주세요.": "Unlock your iPhone or close Notification Center.",
    "화면이 바뀌었습니다. 다시 시도해 주세요.": "The screen changed. Try again.",
    "iPhone에서 잠금을 풀어 주세요.": "Unlock your iPhone.",
    "잠금 상태를 확인하지 못했습니다. iPhone에서 화면을 확인해 주세요.": "Couldn’t check the lock status. Look at your iPhone.",
    "화면 공유 상태가 바뀌어 입력을 취소했습니다.": "Input canceled because screen sharing changed.",
    "화면이 바뀌어 입력을 취소했습니다. 다시 시도하세요.": "Input canceled because the screen changed. Try again.",
    "기존 화면 공유 상태를 확인할 수 없습니다.": "Couldn’t check existing screen sharing sessions.",
    "다른 화면 공유 세션을 종료해 주세요.": "End the other screen sharing session first.",
    "현재 연결은 입력 장치를 사용할 수 없습니다.": "This connection doesn’t support input devices.",
    "클립보드에 텍스트나 이미지가 없습니다.": "The clipboard has no text or image.",
    "PNG 이미지 크기가 8 MB를 넘습니다.": "The PNG exceeds 8 MB.",
    "텍스트는 한 번에 512 KB까지 복사할 수 있습니다.": "Copy up to 512 KB of text at a time.",
    "기존 서식은 복원하기 어렵습니다. PC에서 복사한 뒤 Ctrl+V로 붙여넣으세요.": (
        "Can’t restore the existing formatting. Copy on the PC and press Ctrl+V."
    ),
    "iPhone 클립보드가 바뀌어 입력을 취소했습니다. 다시 시도하세요.": "The iPhone clipboard changed. Input canceled. Try again.",
    "기존 iPhone 클립보드를 보존할 수 없습니다. PC에서 복사한 뒤 Ctrl+V를 쓰세요.": (
        "Can’t preserve the iPhone clipboard. Copy on the PC and press Ctrl+V."
    ),
    "iPhone 클립보드가 바뀌어 붙여넣기를 취소했습니다.": "The iPhone clipboard changed. Paste canceled.",
    "개발자 화면 서비스가 열려 있지 않아 상태를 확인할 수 없습니다.": (
        "The developer display service is unavailable. Can’t check sharing."
    ),
    "iPhone에서 세션 수를 확인하지 못했습니다.": "Couldn’t check the session count on your iPhone.",
    "iPhone 잠금과 USB 연결을 확인해 주세요. (": "Unlock your iPhone and check the USB cable. (",
    "iPhone에 텍스트 복사 완료": "Text copied to iPhone",
    "iPhone에 이미지 복사 완료": "Image copied to iPhone",
    "언어 / Language": "Language / 언어",
    "Windows 기본값": "Windows default",
}
