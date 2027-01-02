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
        retry = re.fullmatch(
            r"GitHub 요청 한도에 도달했습니다\. (\d\d:\d\d:\d\d) 이후 다시 시도하세요\.", source
        )
        if retry:
            return f"GitHub request limit reached. Try again after {retry[1]}."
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
        for suffix in (PASTE_SUFFIX, CAPTURE_SUFFIX):
            if source.endswith(suffix):
                return self(source.removesuffix(suffix)) + ENGLISH[suffix]
        return source


PASTE_SUFFIX = "  ·  붙여넣기 키 전송"
CAPTURE_SUFFIX = "\n⋯ → 설정 → 캡처 및 녹화 → Captures 폴더 열기"
ERROR_PREFIXES = (
    "USB 연결을 확인해 주세요. (",
    "전송 결과를 확인하지 못했습니다. (",
    "iPhone 잠금과 USB 연결을 확인해 주세요. (",
    "PC로 가져올 수 없는 형식입니다. (",
)

ENGLISH = {
    "AI 대화": "AI chat",
    "메모리 및 맞춤 설정": "Memory and personalization",
    "메모리": "Memory",
    "저장한 메모리": "Saved memories",
    "맞춤 설정": "Personalization",
    "메모리 검색": "Search memories",
    "전체 삭제": "Delete all",
    "총 {count}개": "{count} saved",
    "직접 저장": "Added manually",
    "자동 저장": "Saved automatically",
    "{date} 삭제 예정": "Expires {date}",
    "검색 결과가 없습니다.": "No matches",
    "다른 단어로 검색해 보세요.": "Try another search.",
    "아직 저장한 메모리가 없습니다.": "No saved memories yet",
    "직접 추가하거나 맞춤 설정에서 자동 저장을 켜세요.": (
        "Add a memory or turn on automatic saving in Personalization."
    ),
    "추가 버튼을 눌러 취향이나 자주 쓰는 앱을 알려 주세요.": (
        "Click Add to save a preference or an app you use often."
    ),
    "메모리 설정": "Memory settings",
    "답변 스타일": "Response style",
    "나를 부를 호칭": "What to call me",
    "호칭 입력 (선택)": "Name (optional)",
    "한국어로 답할 때 존댓말 쓰기": "Use polite Korean",
    "핵심부터 간결하게 답하기": "Keep answers concise and lead with the main point",
    "이모지 쓰지 않기": "Avoid emoji",
    "메모리를 꺼도 호칭과 답변 스타일은 두 AI에 공통으로 적용됩니다.": (
        "Your name and style apply to both providers even when memory is off."
    ),
    "이 PC에 호칭과 메모리를 암호화하지 않고 저장합니다.": (
        "Your name and memories are saved unencrypted on this PC."
    ),
    "메모리 사용": "Use memories",
    "현재 질문과 관련 있는 항목만 AI에 보냅니다.": "Only send memories relevant to your current question.",
    "대화에서 자동 저장": "Save automatically from chats",
    "내가 보낸 메시지에서 취향과 근황을 골라 저장합니다.": (
        "Save preferences and recent changes from messages you send."
    ),
    "Codex와 Claude Code 간 공유": "Share between Codex and Claude Code",
    "두 AI가 서로의 메모리도 참고할 수 있습니다.": "Each provider can use memories saved with the other.",
    "메모리 사용이 꺼져 있습니다. 맞춤 설정에서 켤 수 있습니다.": (
        "Memory is off. You can turn it on in Personalization."
    ),
    "이 PC에 저장하고, 질문과 관련된 메모리만 최대 4개까지 AI에 보냅니다.": (
        "Saved on this PC. Only up to four relevant memories go to the AI."
    ),
    "두 AI의 메모리에서 관련 항목을 최대 4개까지 골라 보냅니다.": (
        "Up to four relevant memories are selected from both providers."
    ),
    "메모리 추가": "Add memory",
    "메모리 수정": "Edit memory",
    "메모리 삭제": "Delete memory",
    "메모리 내용": "Memory text",
    "저장한 날부터 30일 뒤에 삭제": "Delete 30 days after saving",
    "자주 쓰는 앱이나 선호하는 설정을 한 가지씩 적어 주세요.": (
        "Add one detail at a time, such as an app you use or a setting you prefer."
    ),
    "예를 들어, 광고 알림만 끄고 주문이나 답글 알림은 받고 싶어요.": (
        "For example, mute ads but keep notifications about orders and replies."
    ),
    "비밀번호나 인증번호 등 민감한 정보는 입력하지 마세요.": (
        "Keep passwords, verification codes and other sensitive data out."
    ),
    "이 메모리를 삭제할까요?": "Delete this memory?",
    "메모리를 모두 삭제할까요?": "Delete all memories for this AI?",
    "{provider}에 저장한 메모리 {count}개": "{provider} · {count} saved memories",
    "대화 기록은 그대로 유지됩니다. 삭제한 메모리는 복구할 수 없습니다.": (
        "Your chat history will stay intact. You can’t undo this deletion."
    ),
    "저장할 수 없는 내용입니다. 민감한 정보를 빼고 다시 시도하세요.": (
        "This text can’t be saved. Remove sensitive information and try again."
    ),
    "메모리를 저장하지 못했습니다.": "Couldn’t save changes to memory.",
    "메모리를 삭제하지 못했습니다.": "Couldn’t delete memories.",
    "메모리를 불러오지 못했습니다.": "Couldn’t load memories.",
    "메모리를 저장했습니다. 대화창 위의 메모리에서 확인하세요.": (
        "Memory saved. Click Memory at the top of the chat to review it."
    ),
    "AI 대화에서 iPhone 접근 끄기": "Turn off iPhone access in AI chat",
    "AI 제공자 선택": "Choose AI provider",
    "설치되지 않음": "Not installed",
    "설치된 AI 다시 찾기": "Rescan installed AI tools",
    "바꿀 때 이 대화를 이어 갈지 고릅니다.": "You'll choose whether to continue this chat.",
    "지금 작업이 끝나면 적용됩니다.": "Applies after the current task.",
    "{}에서 이어 갈까요?": "Continue in {}?",
    "이어 가면 이 대화의 최근 메시지와 답변이 {}에 전송됩니다.": (
        "If you continue, recent messages and replies in this chat are sent to {}."
    ),
    (
        "AI가 본 iPhone 화면과 PC 파일은 보내지 않고, 첨부 파일은 이름만 보냅니다. "
        "답변에 옮겨 적은 내용은 함께 전송됩니다."
    ): (
        "iPhone screens and PC files the AI saw aren't sent, and attachments only by name. "
        "Anything it copied into a reply is sent."
    ),
    "이어 가기": "Continue",
    "기본 모델": "Default model",
    "모델 선택": "Choose model",
    "모델 목록 확인 중…": "Loading models…",
    "모델 목록 새로 고침": "Refresh models",
    "모델 설정 초기화": "Reset model settings",
    "추론 강도": "Reasoning effort",
    "기본값": "Default",
    "Fast 켜짐": "Fast on",
    "Fast 꺼짐": "Fast off",
    "Fast 지원 확인": "Check Fast availability",
    "Fast 지원 확인 중…": "Checking Fast…",
    "Fast를 사용할 수 있습니다. 켜기 전까지는 일반 속도를 사용합니다.": (
        "Fast is available. Standard speed stays on until you turn on Fast."
    ),
    "현재 모델이나 계정에서는 Fast를 사용할 수 없습니다.": "Fast is unavailable for this model or account.",
    "일반 속도": "Standard speed",
    "사용량이 늘거나 추가 요금이 발생할 수 있습니다.": "Fast may use more credits or cost extra.",
    "이 모델에서는 Fast를 사용할 수 없습니다.": "Fast is unavailable for this model.",
    "이 모델에서는 추론 강도를 선택할 수 없습니다.": "Effort is fixed for this model.",
    "선택한 내용 복사": "Copy selection",
    "메시지 전체 복사": "Copy entire message",
    "iPhone 연결 확인 중…": "Checking iPhone connection…",
    "화면 확인 중…": "Reading the screen…",
    "화면 탭 중…": "Tapping…",
    "반복 탭 중…": "Repeating taps…",
    "보조 모델 판독 중…": "Reading with secondary model…",
    "반복 탭 보조 모델": "Secondary model for repeat taps",
    "자동 선택": "Select automatically",
    "사용 안 함": "Off",
    "현재 모델에서 선택한 보조 모델을 사용할 수 없습니다.": "The selected secondary model is unavailable for this model.",
    "승인한 화면 영역만 보내며 AI 사용량이 발생합니다.": "Only the approved area is sent. AI usage applies.",
    "{every}회마다, 마지막 탭 후에도 하늘색 영역을 {model}에 보냅니다.": (
        "Send the cyan area to {model} for every {every} taps and the final tap."
    ),
    "{value} 이상이면 멈춥니다.": "Stop at {value} or higher.",
    "{value} 이하면 멈춥니다.": "Stop at {value} or lower.",
    "광고나 보상 등 다른 상태가 감지되면 멈춥니다.": "Stop on a change such as an ad or reward.",
    "숫자는 마지막에 한꺼번에 읽습니다.": "Read all numbers together at the end.",
    "화면 쓸기 중…": "Swiping…",
    "텍스트 입력 중…": "Typing…",
    "버튼 입력 중…": "Pressing a button…",
    "작업을 일시 정지했습니다.": "Task paused.",
    "작업을 중단했습니다.": "Task stopped.",
    "입력을 허용하지 않아 AI 작업을 중단했습니다.": "Input wasn’t approved. AI task stopped.",
    "입력 확인 시간이 지나 AI 작업을 중단했습니다.": "The input request expired. AI task stopped.",
    "화면이나 접근 권한이 바뀌어 AI 작업을 중단했습니다.": "The screen or phone access changed. AI task stopped.",
    "{seconds}초 후 자동 중단": "Stops automatically in {seconds}s",
    "이 문구를 iPhone에 입력할까요?": "Enter this text on your iPhone?",
    "입력 위치와 아래 문구({count}자)를 확인하세요. 요청하지 않은 비밀번호나 인증 코드가 있으면 중단하세요.": (
        "Check the selected field and all {count} characters. Stop if there’s a password or code you didn’t ask to enter."
    ),
    "입력할 문구": "Text to enter",
    "한 번 입력": "Enter once",
    "끝까지 확인해 주세요": "Scroll to the end",
    "iPhone에서 리턴 키를 누를까요?": "Press Return on your iPhone?",
    "리턴 키를 누르면 메시지가 전송되거나 양식이 제출될 수 있습니다. 입력한 내용을 확인하세요.": (
        "Return can send a message or submit a form. Check what’s in the field first."
    ),
    "한 번 누르기": "Press once",
    "입력 후 이 위치를 탭할까요?": "Tap here after typing?",
    "이 위치를 반복해서 탭할까요?": "Tap here repeatedly?",
    "노란 원을 최소 {seconds}초 간격으로 최대 {count}번 탭합니다. 메시지가 여러 번 전송될 수 있으니 위치와 횟수를 확인하세요.": (
        "Tap the yellow circle up to {count} times, at least {seconds} s apart. "
        "This could send multiple messages. Check the location and count."
    ),
    "반복 시작": "Start tapping",
    "입력 후 화면을 쓸어 넘길까요?": "Swipe after typing?",
    "한 번 허용": "Allow once",
    "이 대화에서 글 입력 계속 허용": "Allow typing in this chat",
    "이 대화에서 리턴 키 계속 허용": "Allow Return in this chat",
    "이 대화에서 입력 후 탭·쓸기 계속 허용": "Allow taps and swipes after typing in this chat",
    "이 대화에서 상단 쓸어 내리기 계속 허용": "Allow swiping down from the top in this chat",
    "노란 원에서 동작을 시작합니다. 메시지가 전송될 수 있으니 위치와 내용을 확인하세요.": (
        "The gesture starts at the yellow circle. It could send a message. Check the location and text."
    ),
    "이 PC에 {cli}를 설치하고 로그인해 주세요.": "Install {cli} on this PC and sign in.",
    "이 PC에 Codex CLI 또는 Claude Code를 설치한 후 다시 찾아 주세요.": (
        "Install Codex CLI or Claude Code on this PC, then rescan."
    ),
    "터미널에서 {login}을 실행해 주세요.": "Run {login} in a terminal to sign in.",
    "{cli}를 업데이트한 후 다시 시도해 주세요.": "Update {cli} and try again.",
    "{provider} 연결과 로그인 상태를 확인해 주세요.": "Check your {provider} connection and sign-in.",
    "{provider} 응답이 없어 작업을 중단했습니다.": "Stopped because {provider} did not respond.",
    "모델이나 설정을 사용할 수 없습니다. 모델 목록을 새로 고치고 다시 선택해 주세요.": (
        "Model or settings unavailable. Refresh models and choose again."
    ),
    "대화를 저장할 수 없습니다. 저장 공간을 확인해 주세요.": "Couldn’t save chat. Check your disk space.",
    "다른 도구가 iPhone을 사용 중입니다.": "Another tool is using the iPhone.",
    "iPhone을 조작할 수 있는 모드로 연결해 주세요.": "Connect your iPhone with control enabled.",
    "메시지는 8,000자까지 보낼 수 있습니다.": "Messages can be up to 8,000 characters.",
    "파일 첨부": "Attach files",
    "첨부 취소": "Remove attachment",
    "첨부할 파일 선택": "Choose files to attach",
    "이미지와 문서": "Pictures and documents",
    "모든 파일": "All files",
    "파일": "File",
    "붙여 넣은 이미지": "Pasted picture",
    "읽는 중…": "Reading…",
    "첨부한 파일을 확인해 줘.": "Please look at the attached files.",
    "이 AI에는 파일을 첨부할 수 없습니다. 첨부를 취소하고 보내 주세요.": (
        "This AI can't take attachments. Remove them and send again."
    ),
    "첨부 파일을 읽고 있습니다. 잠시 후 보내 주세요.": "Still reading the attachments. Send again in a moment.",
    "파일은 한 번에 5개까지 첨부할 수 있습니다.": "You can attach up to 5 files at a time.",
    "첨부한 문서가 너무 깁니다. 나누어 보내 주세요.": (
        "The attached documents are too long together. Send them separately."
    ),
    "파일이 너무 큽니다. 50MB까지 첨부할 수 있습니다.": "This file is too large. The limit is 50 MB.",
    "이미지가 너무 큽니다. 크기를 줄여서 첨부해 주세요.": "This picture is too large. Attach a smaller copy.",
    "폴더는 첨부할 수 없습니다. PC 폴더 접근을 사용해 주세요.": (
        "Folders can't be attached. Use PC folder access instead."
    ),
    "빈 파일입니다.": "This file is empty.",
    "파일을 열 수 없습니다.": "This file can't be opened.",
    "이 형식은 첨부할 수 없습니다.": "This type of file can't be attached.",
    "이미지를 열 수 없습니다.": "This picture can't be opened.",
    "HEIC 사진을 열 수 없습니다. JPEG로 바꿔서 첨부해 주세요.": (
        "This HEIC photo can't be opened. Attach it as a JPEG."
    ),
    "문서를 읽을 수 없습니다.": "This document can't be read.",
    "문서가 길어서 앞부분만 첨부했습니다.": "Only the beginning is attached, because the document is long.",
    "글자가 없는 쪽은 첨부하지 못했습니다.": "Pages without text couldn't be attached.",
    "일부 글자가 빠졌을 수 있습니다.": "Some letters may be missing.",
    "암호가 걸린 문서는 첨부할 수 없습니다.": "Password-protected documents can't be attached.",
    "보호된 문서라 내용을 읽을 수 없습니다.": "This document is protected and can't be read.",
    "문서에서 글자를 찾지 못했습니다. 이미지로 첨부해 주세요.": (
        "No text was found in this document. Attach it as a picture."
    ),
    "다시 보내지 못했습니다. 필요하면 다시 첨부해 주세요.": "Couldn't be sent again. Attach it again if needed.",
    "링크 열기": "Open link",
    "링크 주소 복사": "Copy link address",
    "iPhone 접근 꺼짐": "iPhone access off",
    "대화 목록": "Chats",
    "새 대화": "New chat",
    "대화창 닫기": "Close chat",
    "작업 일시 정지": "Pause task",
    "작업 중단": "Stop task",
    "메시지 보내기": "Send message",
    "이 iPhone에 대한 권한을 기억할까요?": "Remember access for this iPhone?",
    "다음 메시지를 보내면 저장한 권한을 적용합니다.": "Your saved access applies when you send a message.",
    "iPhone 화면을 보며 도와드릴 수 있어요.": "I can help with what’s on your iPhone screen.",
    "대화 이름 변경": "Rename chat",
    "무엇을 도와드릴까요?": "How can I help?",
    "아래에서 iPhone 접근을 허용하면\n화면을 함께 보며 도와드릴 수 있어요.": (
        "Allow iPhone access below to get help\nwith what’s on your screen."
    ),
    "지금 화면에 보이는 내용을 요약해 줘": "Summarize what’s on my screen",
    "설정에서 배터리 사용량을 찾아 줘": "Find battery usage in Settings",
    "{provider}에 메시지 보내기": "Message {provider}",
    "대화와 허용한 화면은 AI 모델에 전송됩니다.": "Chats and approved screens go to the AI model.",
    "대화와 첨부 파일, 허용한 화면을 AI에 보냅니다.": "Chats, attachments and approved screens go to the AI.",
    "대화와 첨부 파일, 허용한 화면, 관련 메모리를 AI에 보냅니다.": (
        "Chats, attachments, approved screens and relevant memories go to the AI."
    ),
    "대화와 첨부 파일, 허용한 화면, PC 폴더의 파일을 AI에 보냅니다.": (
        "Chats, attachments, approved screens and PC folder files go to the AI."
    ),
    "대화와 첨부 파일, 허용한 화면, 메모리, PC 폴더의 파일을 AI에 보냅니다.": (
        "Chats, attachments, screens, memories and PC folder files go to the AI."
    ),
    "이 PC에 메모리를 자동 저장합니다.": "Memories are saved automatically on this PC.",
    "메시지 복사": "Copy message",
    "M월 d일 ap h:mm": "MMM d, h:mm AP",
    "복사했습니다.": "Copied.",
    "AI 연결 중…": "Connecting to the AI…",
    "생각 중…": "Thinking…",
    "답변 작성 중…": "Writing a reply…",
    "입력 확인을 기다리는 중…": "Waiting for your approval…",
    "작업 중": "working",
    "AI 작업이 끝났습니다.": "The AI finished its task.",
    "AI 작업이 멈췄습니다. 대화창을 확인해 주세요.": "The AI stopped. Check the chat for details.",
    "작업 중 보내는 방식": "Sending during a task",
    "확인하는 중…": "Checking…",
    "이 PC에 설치되어 있지 않습니다.": "Not installed on this PC.",
    "로그인이 필요합니다. 터미널에서 {login}을 실행하세요.": "Sign in by running {login} in a terminal.",
    "계정을 확인하지 못했습니다. CLI를 업데이트한 뒤 다시 확인해 주세요.": (
        "Couldn’t check the account. Update the CLI and try again."
    ),
    "확인할 수 없음": "Not available",
    "다시 확인": "Check again",
    "계정": "Account",
    "요금제": "Plan",
    "조직": "Organization",
    "CLI 버전": "CLI version",
    "바로 끼어들기": "Send now",
    "대기열에 넣기": "Add to queue",
    "하던 작업에 반영": "joins the current task",
    "작업이 끝나면 전송": "sent when the task ends",
    "Ctrl + Enter: 이번만 다른 방식으로 보내기": "Ctrl + Enter: use the other way once",
    "입력란으로 되돌리기": "Move back to the message box",
    "전달 중": "Sending",
    "대기 중인 메시지는 10개까지 넣을 수 있습니다.": "Up to 10 messages can wait at once.",
    "PC 폴더 확인 중…": "Checking the PC folder…",
    "PC 폴더 검색 중…": "Searching the PC folder…",
    "PC 파일 읽는 중…": "Reading a PC file…",
    "PC 파일 저장 중…": "Saving a PC file…",
    "웹 검색 중…": "Searching the web…",
    "웹 검색": "Web search",
    "AI가 최신 정보를 웹에서 찾습니다. 검색할 때마다 AI 사용량이 더 들고, 화면이나 노트의 내용이 검색어에 섞일 수 있습니다.": (
        "The AI looks up current information on the web. Each search uses more of your AI quota, "
        "and details from the screen or your notes can end up in a query."
    ),
    "PC 폴더 접근": "PC folder access",
    "PC 폴더 접근 꺼짐": "PC folder access off",
    "읽기만 허용": "Allow reading only",
    "읽기와 쓰기 허용": "Allow reading and writing",
    "다른 폴더 선택…": "Choose another folder…",
    "AI가 사용할 폴더 선택": "Choose a folder for the AI",
    "AI가 이 PC 폴더를 사용하도록 허용할까요?": "Let the AI use this PC folder?",
    "AI가 이 폴더와 하위 폴더에서 텍스트 파일(.md, .txt 등)을 찾아 읽을 수 있습니다.": (
        "The AI can find and read text files (such as .md and .txt) in this folder and its subfolders."
    ),
    "AI가 이 폴더와 하위 폴더의 텍스트 파일(.md, .txt 등)을 읽고, 만들고, 고칠 수 있습니다. "
    "저장할 때마다 묻지 않고 되돌리기도 없으니, 중요한 노트는 먼저 백업하세요.": (
        "The AI can read, create and edit text files (such as .md and .txt) in this folder and its subfolders. "
        "It won’t ask before each save and there’s no undo, so back up important notes first."
    ),
    "읽은 내용은 {provider} 모델에 전송됩니다. 비밀번호나 개인 정보가 든 폴더는 고르지 마세요.": (
        "What it reads goes to the {provider} model. Don’t choose a folder with passwords or personal information."
    ),
    "iPhone 조작까지 허용하면 AI가 화면의 글에 속아 파일 내용을 메시지로 보낼 수도 있습니다.": (
        "If you also allow iPhone control, text on the screen could trick the AI into sending file contents in a message."
    ),
    "AI가 iPhone 화면의 글에 속아 노트를 잘못 고치거나, 조작까지 허용했다면 파일 내용을 메시지로 보낼 수도 있습니다.": (
        "Text on the iPhone screen could trick the AI into changing your notes or, "
        "with iPhone control allowed, sending file contents in a message."
    ),
    "새 대화를 열거나 앱을 다시 켜도 유지됩니다. 입력란 아래에서 언제든지 끌 수 있습니다.": (
        "Access stays on in new chats and after you reopen the app. Turn it off at any time below the message box."
    ),
    "Windows와 앱 설정 폴더는 선택할 수 없습니다.": "Windows and app settings folders can’t be used.",
    "폴더를 찾을 수 없습니다. 다른 폴더를 선택해 주세요.": "Folder not found. Choose another folder.",
    "PC에 저장했습니다: {name}": "Saved on this PC: {name}",
    "보관함": "Archived",
    "제목과 메시지 검색": "Search titles and messages",
    "대화가 없습니다.": "No chats found.",
    "이름 변경": "Rename",
    "삭제": "Delete",
    "이 대화를 삭제할까요?": "Delete this chat?",
    "이 PC에 저장된 대화와 메시지가 삭제됩니다. 이 작업은 되돌릴 수 없습니다.": (
        "This will delete the chat and its messages from this PC. You can’t undo this."
    ),
    "이어 하기": "Resume",
    "창에 붙이기": "Dock chat",
    "새 창으로 분리": "Open in a separate window",
    "요청한 화면은 {provider} 모델에 전송됩니다. 민감한 정보가 보이면 허용하지 마세요.": (
        "Requested screens go to the {provider} model. Decline if sensitive information is visible."
    ),
    "이 PC에서 {provider}로 이 iPhone을 사용할 때 선택한 권한을 기억합니다.": (
        "This PC will remember your choice for this iPhone and {provider}."
    ),
    "다시 연결하거나 앱을 다시 열어도 메시지를 보내면 적용됩니다. 입력란 아래에서 언제든지 끌 수 있습니다.": (
        "After you reconnect or reopen the app, access resumes when you send a message. "
        "Turn it off at any time below the message box."
    ),
    "확인된 부분부터 이어서 진행해 줘. 이미 한 동작은 반복하지 마.": (
        "Check the current state and continue. Do not repeat previous actions."
    ),
    "고정 해제": "Unpin",
    "고정": "Pin",
    "복원": "Restore",
    "보관": "Archive",
    "Wi-Fi 등록이 중단됐습니다. iPhone의 페어링을 확인한 뒤 USB로 다시 등록하세요.": (
        "Wi-Fi setup was interrupted. Check pairing on your iPhone, then set up Wi-Fi again over USB."
    ),
    "Wi-Fi 등록을 정리하지 못했습니다. 다른 창과 저장 폴더를 확인한 뒤 다시 여세요.": (
        "Couldn’t finish pairing cleanup. Check other windows and the save folder, then reopen iPhoneDesk."
    ),
    "Wi-Fi 기기를 확인하려면 USB로 재등록하세요.": "Pair again over USB to verify your iPhone for Wi-Fi.",
    "기기가 달라 재연결을 중단했습니다.": "Different iPhone detected. Reconnection stopped.",
    "이전 공유가 끝난 뒤 다시 연결하세요.": "Reconnect after the last sharing session ends.",
    "오디오 없이 화면 공유를 계속합니다.": "Audio unavailable. Screen sharing continues.",
    "영상을 저장했습니다.": "Video saved.",
    "영상과 진단 ZIP을 저장했습니다. 공유 전 영상을 확인하세요.": "Video and ZIP saved. Review the video before sharing.",
    "영상만 저장했습니다. 진단 ZIP을 저장할 공간이 있는지 확인하세요.": "Only the video was saved. Check free space for the ZIP.",
    "영상 저장에 실패했습니다. 폴더와 남은 공간을 확인하세요.": "Can’t save video. Check the folder and free space.",
    "이전 파일 저장이 끝나면 다시 시도하세요.": "Try again when the previous save finishes.",
    "원본 크기로 PNG를 저장했습니다.": "Full-resolution PNG saved.",
    "PNG를 저장하고 클립보드에 복사했습니다.": "PNG saved and copied to the clipboard.",
    "PNG를 저장했지만 클립보드에 복사하지 못했습니다.": "PNG saved, but clipboard copy failed.",
    "클립보드에 복사했지만 PNG를 저장하지 못했습니다.": "Copied to the clipboard, but the PNG couldn’t be saved.",
    "스크린샷 저장에 실패했습니다. 화면과 저장 폴더를 확인하세요.": "Can’t save screenshot. Check the screen and folder.",
    "저장을 마치는 중입니다. 완료되면 자동으로 종료됩니다.": "Finishing the save. iPhoneDesk will close when it’s done.",
    "잠금을 풀고 새 화면이 보이면 다시 시도하세요.": "Unlock your iPhone and retry when video resumes.",
    "녹화와 오디오를 멈췄습니다.": "Recording and audio stopped.",
    "같은 iPhone에 재연결 중…": "Reconnecting to the same iPhone…",
    "영상 대기 중 · 입력 일시 중지": "Waiting for video · Input paused",
    "공유 전에 영상에 개인 정보가 있는지 확인하세요.": "Check the video for private information before sharing.",
    "화면 공유를 재개했습니다.": "Screen sharing resumed.",
    "카메라·마이크 사용": "Use camera or mic",
    "카메라·마이크 사용  ·  Ctrl+Shift+C": "Use camera or mic  ·  Ctrl+Shift+C",
    "카메라·마이크 사용 중": "Camera or mic in use",
    "화면 공유 일시 중지": "Screen sharing paused",
    "공유 종료를 확인하지 못했습니다": "Couldn’t confirm sharing ended",
    "다시 연결 중…": "Reconnecting…",
    "USB · 자동 재연결 대기": "USB · Waiting to reconnect",
    "Wi-Fi · 자동 재연결 대기": "Wi-Fi · Waiting to reconnect",
    "USB · 자동 재연결 대기 · 보기 전용": "USB · Waiting to reconnect · View only",
    "Wi-Fi · 자동 재연결 대기 · 보기 전용": "Wi-Fi · Waiting to reconnect · View only",
    "USB · 보기 전용": "USB · View only",
    "Wi-Fi · 보기 전용": "Wi-Fi · View only",
    "다시 연결": "Reconnect",
    "기기 선택": "Choose iPhone",
    "화면 공유로 돌아왔습니다. 다시 멈추려면 Ctrl+Shift+C를 누르세요.": (
        "Screen sharing resumed. Press Ctrl+Shift+C to pause again."
    ),
    "iOS 27.2 이상에서는 iPhone에서 카메라를 열면 공유가 잠시 멈추고 끝나면 돌아옵니다. 마이크를 쓰려면 ⋯ → 카메라·마이크 사용을 선택하세요.": (
        "On iOS 27.2 or later, sharing pauses while the iPhone camera is open. For the mic, choose ⋯ → Use camera or mic."
    ),
    "캡처 및 녹화": "Screenshots and recording",
    "설정": "Settings",
    "일반": "General",
    "하단 바": "Bottom bar",
    "캡처": "Capture",
    "연결": "Connection",
    "화면 녹화": "Screen recording",
    "전체 화면": "Full screen",
    "하단 버튼 {n}": "Bottom button {n}",
    "숨김": "Hidden",
    "기본 배치로 되돌리기": "Restore default layout",
    "위로 이동": "Move up",
    "아래로 이동": "Move down",
    "왼쪽부터 버튼을 선택하세요. 이미 있는 버튼을 고르면 두 버튼의 위치가 바뀝니다.": (
        "Choose buttons from left to right. Choosing a button already on the bar swaps the two positions."
    ),
    "하단 버튼이 모두 숨겨졌습니다.": "All bottom buttons are hidden.",
    "하단 바 설정을 저장하지 못했습니다.": "Couldn’t save the bottom bar layout.",
    "뒤로 가기  ·  Alt+←": "Back  ·  Alt+←",
    "전체 화면  ·  F11": "Full screen  ·  F11",
    "전체 화면 종료  ·  F11": "Exit full screen  ·  F11",
    "화면 회전  ·  Ctrl+R": "Rotate screen  ·  Ctrl+R",
    "저장 위치": "Save location",
    "이번 공유의 녹화 옵션": "Recording options for this session",
    "화면 캡처": "Screenshot",
    "화면 캡처  ·  원본 크기 PNG 저장": "Screenshot  ·  Save full-resolution PNG",
    "화면 캡처  ·  원본 PNG 저장 및 클립보드 복사": "Screenshot  ·  Save full-resolution PNG and copy to clipboard",
    "캡처 시 클립보드에 복사": "Copy screenshots to clipboard",
    "캡처 복사 설정을 저장하지 못했습니다.": "Couldn’t save the screenshot clipboard setting.",
    "사이드바 숨기기": "Hide sidebar",
    "사이드바 열기": "Show sidebar",
    "iPhone 음량 높이기": "Turn up iPhone volume",
    "iPhone 음량 낮추기": "Turn down iPhone volume",
    "터치와 드래그 표시": "Show taps and drags",
    "FPS와 디코딩 시간 표시": "Show FPS, decode time and skips",
    "진단 ZIP 함께 저장": "Also save a diagnostic ZIP",
    "저장 위치를 열지 못했습니다.": "Couldn’t open the saved item.",
    "Siri 호출": "Activate Siri",
    "iPhone 잠그기": "Lock iPhone",
    "iPhone 화면 깨우기": "Wake iPhone",
    "암호로 잠금 해제": "Unlock with passcode",
    "iPhone에서 잠금을 푸세요": "Unlock on the iPhone",
    "iPhone에서\n잠금 해제": "Unlock on\nthe iPhone",
    "이 iPhone의 암호를 PC에서 입력할까요?": "Enter this iPhone’s passcode on the PC?",
    "허용하면 이 PC를 쓰는 사람이 여기에 암호를 입력해 iPhone의 잠금을 풀 수 있습니다.": (
        "Whoever uses this PC can then unlock the iPhone by typing its passcode here."
    ),
    "암호는 저장하지 않습니다. 설정에서 끌 수 있습니다.": (
        "The passcode isn’t stored. You can turn this off in Settings."
    ),
    "암호는 저장하지 않습니다.": "The passcode isn’t stored.",
    "iPhone 화면을 클릭하면 다시 입력할 수 있습니다.": "Click the iPhone screen to type again.",
    "잠금 해제를 누르면 PC에서 암호를 입력할 수 있습니다.": "Click Unlock to type the passcode on the PC.",
    "허용": "Allow",
    "iPhone 암호": "iPhone passcode",
    "잠금 해제": "Unlock",
    "화면을 켜는 중…": "Waking the display…",
    "암호 화면을 여는 중…": "Opening the passcode screen…",
    "암호를 입력하는 중…": "Typing the passcode…",
    "잠금 해제를 확인하는 중…": "Checking…",
    "잠금이 풀리지 않았습니다. 암호를 확인하고 다시 입력하세요.": (
        "The iPhone didn’t unlock. Check the passcode and try again."
    ),
    "입력이 중간에 끊겼습니다. 처음부터 다시 입력하세요.": (
        "Typing was interrupted. Enter the whole passcode again."
    ),
    "암호를 보내지 못했습니다. 다시 시도하세요.": "Couldn’t send the passcode. Try again.",
    "세 번 실패했습니다. iPhone에서 잠금을 푸세요.": "3 tries failed. Unlock it on the iPhone.",
    "영문, 숫자, 기호만 입력할 수 있습니다. 한/영 키를 확인하세요.": (
        "Use only English letters, digits and symbols. Check your input language."
    ),
    "암호는 64자까지 입력할 수 있습니다.": "A passcode can have up to 64 characters.",
    "잠금 화면에서도 왼쪽 버튼으로 클릭하거나 드래그할 수 있습니다. 휠로 알림을 보고 Shift+휠로 위젯을 봅니다. 암호로 잠금 해제를 누르면 PC에서 암호를 입력할 수 있습니다.": (
        "On the Lock Screen, click or drag with the left mouse button. "
        "Scroll for notifications or Shift+scroll for widgets. "
        "Click Unlock with passcode to type the passcode on the PC."
    ),
    "iPhone 화면 깨우기  ·  Ctrl+Shift+H": "Wake iPhone  ·  Ctrl+Shift+H",
    "화면을 깨울 수 없습니다. iPhone에서 화면을 켜 주세요.": "Couldn't wake your iPhone. Wake it on the device.",
    "iPhone에 화면 깨우기를 요청했습니다.": "Sent a wake request to your iPhone.",
    "홈 바 클릭과 더블클릭": "Click or double-click the Home bar",
    "연결 설정": "Connection settings",
    "사용 통계 공유": "Share usage statistics",
    "사용 통계 공유 꺼짐": "Usage statistics off",
    "자세히 보기": "Show details",
    "접기": "Hide details",
    "이 PC에서만 사용 통계를 집계할까요?": "Test usage statistics on this PC only?",
    "iPhoneDesk 개선을 위해 사용 통계를 공유하시겠어요?": "Share usage statistics to help improve iPhoneDesk?",
    "화면, 입력 내용, 기기 식별자는 포함되지 않습니다. 동의하지 않아도 모든 기능을 쓸 수 있습니다.": (
        "This excludes your screen, input and device IDs. All features work without sharing."
    ),
    "앱 버전과 사용 빈도만 보냅니다. 화면, 입력 내용, 기기 식별자는 보내지 않습니다. "
    "동의하지 않아도 모든 기능을 쓸 수 있습니다.": (
        "We send only the app version and how often you use the app. "
        "We never send your screen, input or device IDs. All features work without sharing."
    ),
    "iPhone 화면이 5분 이상 표시된 날만 한 번 집계합니다(UTC 기준).": (
        "Usage counts once per UTC day after 5 minutes of screen sharing."
    ),
    "앱 버전과 최근 7일 중 3일 이상 이 기준을 채웠는지만 보냅니다. 클립보드와 진단 요약은 제외합니다.": (
        "We send only the app version and whether you reached 5 minutes on at least 3 of the last 7"
        " days. Clipboard contents and reports stay private."
    ),
    "이 PC의 시험용 수신기로만 보냅니다.": "The test sends data only to this PC.",
    "전송 주소": "Destination",
    "앱을 종료하면 집계가 멈추고 동의가 만료됩니다. 집계 파일은 직접 삭제할 수 있습니다.": (
        "Quitting the app stops the trial and ends your consent. You can delete the totals file."
    ),
    "Cloudflare가 요청을 처리하며 서버는 접속 IP 주소를 볼 수 있습니다. "
    "일별 합계만 30일간 보관합니다. Cloudflare 무료 요금제에서는 삭제한 합계가 백업에 최대 7일간 남을 수 있습니다.": (
        "Cloudflare processes the request. The server can see your IP address. "
        "We keep only daily totals for 30 days. On Cloudflare’s free plan, "
        "deleted totals may remain in backups for up to 7 days."
    ),
    "오늘의 누적 시간과 최근 7일의 사용 여부는 이 PC에만 저장합니다. 연결 설정에서 공유를 끄면 지워집니다.": (
        "Today’s total and the last 7 days of activity stay on this PC. "
        "Turn sharing off in Connection settings to clear them."
    ),
    "동의 안함": "Decline",
    "동의함": "Agree",
    "설정을 저장하지 못했습니다. 통계 공유를 중지했습니다.": "Couldn’t save settings. Usage sharing stopped.",
    "연결 진단 요약": "Connection report",
    "연결 진단 요약…": "Connection report…",
    "요약 복사": "Copy report",
    "복사 완료": "Copied",
    "GitHub 공개 제보": "Public GitHub form",
    "브라우저 열기 실패": "Browser unavailable",
    "자동으로 전송되지 않습니다. 공개 제보에는 영상이나 진단 ZIP을 첨부하지 마세요.": (
        "Nothing is sent automatically. Keep videos and diagnostic ZIPs out of public reports."
    ),
    "앱을 연 뒤 기기를 검색하고 직접 연결한 결과입니다. 첫 화면이 나오면 연결 성공으로 셉니다.": (
        "Scans and manual connections since you opened the app. The first video frame counts as success."
    ),
    "요약을 복사한 뒤 필요한 부분만 GitHub에 붙여넣으세요.": "Copy the report and paste only what you need into GitHub.",
    "같은 iPhone에 자동 재연결": "Auto-reconnect to this iPhone",
    "녹화 중지 및 저장": "Stop and save recording",
    "화면 녹화 시작": "Start screen recording",
    "iPhone 화면 녹화 시작": "Start recording iPhone screen",
    "작게\tF7": "Smaller\tF7",
    "크게\tF8": "Larger\tF8",
    "캡처 폴더 열기": "Open screenshot folder",
    "저장 폴더 열기": "Open folder",
    "녹화 폴더 열기": "Open recording folder",
    "저장 폴더 변경…": "Change save folder…",
    "캡처 및 녹화 저장 폴더 선택": "Choose a folder for screenshots and recordings",
    "기본 폴더로 되돌리기": "Restore default folders",
    "캡처와 녹화의 저장 폴더를 변경했습니다.": "Save folder changed for screenshots and recordings.",
    "진행 중인 녹화는 이전 폴더에 저장됩니다.": "This recording will be saved in the previous folder.",
    "기본 저장 폴더로 되돌렸습니다.": "Default save folders restored.",
    "저장 폴더 설정을 유지할 수 없습니다.": "Couldn’t keep the folder setting for next time.",
    "Captures 폴더 열기": "Open Captures folder",
    CAPTURE_SUFFIX: "\n⋯ → Settings → Screenshots and recording → Open Captures folder",
    "오디오 연결 중": "Starting audio",
    "오디오 켜짐": "Audio on",
    "iPhone 재생 오디오": "Play iPhone audio",
    "메뉴 열기": "Open menu",
    "창 작게 · 크게": "Smaller or larger window",
    "첫 연결 준비": "Set up your iPhone",
    "USB 연결용 Apple 기기 설치": "Install Apple Devices for USB",
    "잠금을 풀고 USB로 연결하세요.": "Unlock your iPhone and connect it by USB.",
    "Apple 기기 앱을 확인하세요.": "Check your iPhone in Apple Devices.",
    "USB 찾기를 누르세요.": "Select Find USB.",
    "USB 찾기": "Find USB",
    "찾는 중…": "Searching…",
    "등록": "Pair",
    "PC에 저장하지 못했습니다. iPhone에서 페어링을 확인하세요.": "Couldn’t save on this PC. Check pairing on your iPhone.",
    "USB로 연결한 뒤 Wi-Fi 등록을 누르세요.": "Connect by USB, then select Set up Wi-Fi.",
    "개발자 이미지를 받으려면 인터넷을 확인하거나 USB로 연결하세요.": (
        "Check your internet connection or use USB to get the developer image."
    ),
    "선택한 iPhone이 바뀌어 연결을 중단했습니다.": "The selected iPhone changed. Connection stopped.",
    "개발자 이미지 준비 완료. Wi-Fi로 재연결 중…": "Developer image ready. Reconnecting over Wi-Fi…",
    "iPhone 찾기": "Find iPhone",
    "이미지를 읽을 수 없습니다.": "Couldn’t read the image.",
    "이미지가 너무 큽니다. 화면 일부를 복사해 주세요.": "This image is too large. Copy a smaller area.",
    "PNG로 변환할 수 없습니다.": "Couldn’t convert the image to PNG.",
    "PNG 이미지가 8 MB를 넘습니다.": "The PNG exceeds 8 MB.",
    "닫기": "Close",
    "취소": "Cancel",
    "확인": "OK",
    "PC 키보드": "PC keyboard",
    "PC 한/영": "Type on PC",
    "iPhone 입력란을 클릭하고 PC로 입력하세요.\n잠시 멈추면 붙여넣습니다. 긴 글은 Ctrl+K로 작성하세요.": (
        "Click a field on iPhone and type on your PC.\nPause to paste. Use Ctrl+K for longer text."
    ),
    "조합 중인 글자는 스페이스로 확정하거나 Esc로 취소하세요.": "Press Space to commit the text or Esc to cancel.",
    "보류한 글이 있습니다. Enter로 입력하거나 Esc로 취소하세요.": "Draft on hold. Press Enter to insert it or Esc to cancel.",
    "Enter로 보류한 글을 입력하거나 Esc로 취소하세요.": "Press Enter to insert the draft or Esc to cancel.",
    "iPhone 화면": "iPhone screen",
    "위로 밀기": "Swipe up",
    "홈": "Home",
    "앱 전환기": "App Switcher",
    "항상 위에 표시": "Always on top",
    "메뉴 및 단축키": "Menu and shortcuts",
    "연결 중": "Connecting",
    "연결 안 됨": "Not connected",
    "최소화  ·  공유 유지": "Minimize  ·  Keep sharing",
    "트레이로 보내기  ·  공유 종료": "Hide in system tray  ·  Stop sharing",
    "열기": "Open",
    "종료": "Quit",
    "최대화": "Maximize",
    "닫기  ·  Alt+F4": "Close  ·  Alt+F4",
    "iPhone 선택": "Choose an iPhone",
    "기기 새로고침  ·  F5": "Refresh devices  ·  F5",
    "연결할 iPhone": "Available iPhones",
    "USB 연결": "Use USB",
    "화면 공유 상태 확인": "Check sharing",
    "공유를 시작하지 않고 활성 미디어 세션 수를 확인합니다.": "Count active media sessions without sharing the screen.",
    "보기 전용": "View only",
    "터치, 키보드, 클립보드 없이 화면만 봅니다.": "View the screen without touch, keyboard or clipboard access.",
    "iPhone에 입력할 텍스트": "Text to enter on iPhone",
    "한글·텍스트 입력 후 Enter": "Type text and press Enter",
    "선택한 iPhone 입력란에 붙여넣기": "Paste into the selected iPhone field",
    "알림 센터  ·  Ctrl+↓": "Notification Center  ·  Ctrl+↓",
    "제어 센터": "Control Center",
    "홈  ·  휠 클릭 / Ctrl+H": "Home  ·  Middle click / Ctrl+H",
    "앱 전환기  ·  Ctrl+↑": "App Switcher  ·  Ctrl+↑",
    "문장 작성  ·  Ctrl+K\nEnter로 iPhone에 붙여넣습니다.": "Compose  ·  Ctrl+K\nPress Enter to paste on iPhone.",
    "작성창을 위로 이동": "Move composer to top",
    "작성창을 아래로 이동": "Move composer to bottom",
    "이 PC의 마지막 연결   ": "Last session on this PC   ",
    "이전 공유가 끝났는지 보려면 ‘화면 공유 상태 확인’을 누르세요.": "Choose Check sharing to see if the last session ended.",
    "이전 공유가 끝났는지 iPhone의 기기 허브에서 확인하세요.": (
        "Check Device Hub on your iPhone to see if the previous session ended."
    ),
    "iPhone을 찾고 있습니다…": "Looking for iPhones…",
    "선택한 iPhone이 없습니다. 다시 선택하세요.": "That iPhone is unavailable. Select a device again.",
    "iPhone 다시 찾기": "Find iPhone again",
    "Wi-Fi 찾기": "Retry Wi-Fi",
    "Wi-Fi 재등록": "Pair again",
    "Wi-Fi 찾는 중…": "Searching…",
    "이 PC에 iPhone 추가": "Add iPhone to this PC",
    "종료 중…": "Stopping…",
    "Wi-Fi 연결": "Use Wi-Fi",
    "Wi-Fi 등록": "Set up Wi-Fi",
    "같은 네트워크에서 선택한 iPhone에 연결": "Connect to the selected iPhone on this network",
    "신뢰한 iPhone을 USB로 등록": "Use USB to pair a trusted iPhone for Wi-Fi",
    "추가": "Add",
    "제거": "Remove",
    "이 PC에서 Wi-Fi 등록 정보를 지웠습니다.": "Wi-Fi credentials removed from this PC.",
    "Wi-Fi 목록에서 빼기": "Remove from Wi-Fi list",
    "이 iPhone을 Wi-Fi 목록에서 제거할까요?": "Remove this iPhone from the Wi-Fi list?",
    "이 앱에 저장한 Wi-Fi 키와 이름, 주소를 지웁니다. USB 연결과 iPhone의 페어링은 유지됩니다.": (
        "Removes the app’s Wi-Fi key, name and address. USB still works and the iPhone stays paired."
    ),
    "페어링을 해제하려면 iPhone에서 설정 → 개인정보 보호 및 보안 → 안전 점검을 여세요.": (
        "To unpair this PC, open Settings → Privacy & Security → Safety Check on your iPhone."
    ),
    "iPhone 추가": "Add iPhone",
    "이 PC에서 이 iPhone에 연결하도록 허용할까요?": "Allow this PC to connect to this iPhone?",
    "기존 기기는 유지됩니다. Wi-Fi는 따로 등록하세요.": "Other devices stay on the list. Set up Wi-Fi separately.",
    "USB를 빼도 이 PC의 페어링 권한은 유지됩니다.": "This PC stays paired after you unplug the cable.",
    "같은 네트워크에서 연결하면 iPhone 화면을 보고 조작할 수 있습니다.": (
        "On the same network, you can connect to view and control your iPhone."
    ),
    "Wi-Fi 연결에도 개발자 모드가 필요합니다.": "Wi-Fi also requires Developer Mode.",
    "화면 공유 종료 중…": "Stopping screen sharing…",
    "iPhone 확인 중…": "Checking iPhone…",
    "Windows 한/영 키로 입력합니다.": "Typing with your Windows input language.",
    "iPhone 하드웨어 키보드 배열을 사용합니다.": "Using the iPhone hardware keyboard layout.",
    "터치와 키보드 재연결 중…": "Reconnecting touch and keyboard…",
    "이전 크기로": "Restore",
    "PC에서 텍스트나 이미지를 복사해 주세요.": "Copy text or an image on your PC first.",
    "iPhone으로 복사 중…": "Copying to iPhone…",
    "화면 회전\tCtrl+R": "Rotate screen\tCtrl+R",
    "전체 화면\tF11": "Full screen\tF11",
    "입력 및 제어": "Input and control",
    "로컬 명령 끄기 · MCP": "Turn off local commands · MCP",
    "로컬 명령 허용 · MCP": "Allow local commands · MCP",
    "대기": "Wait",
    "조작": "Control",
    "열람": "View",
    "화면": "Screen",
    "탭": "Tap",
    "쓸기": "Swipe",
    "입력": "Input",
    "버튼": "Button",
    "확인 번호": "Pairing code",
    "화면만 허용": "Allow screen only",
    "화면과 조작 허용": "Allow screen and control",
    "전체 허용": "Allow full access",
    "입력 전 확인": "asks before typing",
    "묻지 않음": "never asks",
    "공유 중에 이 도구가 묻지 않고 화면을 보며 터치와 글 입력을 합니다. 메시지가 바로 전송될 수 있습니다.": (
        "While sharing, this tool can view your screen, tap and type without asking. It could send a message right away."
    ),
    "요청 받기": "Listen for requests",
    "로컬 명령 요청을 받을까요?": "Listen for local commands?",
    "1분 안에 도구에서 iphone_status 또는 deskctl status를 실행하세요.": (
        "Run iphone_status or deskctl status in your tool within 1 minute."
    ),
    "⋯ 메뉴에서 확인 번호가 같을 때만 승인하세요. 승인 전에는 화면과 입력이 차단됩니다.": (
        "Approve in the ⋯ menu only if the codes match. Screen access and input stay blocked until then."
    ),
    "⋯ 메뉴에서 확인 번호를 대조하고 권한을 선택하세요.": "Compare the codes and choose access in the ⋯ menu.",
    "Windows 잠금을 감지할 수 없습니다. 앱을 다시 여세요.": "Can’t detect Windows locks. Reopen iPhoneDesk.",
    "확인 번호가 일치하나요?": "Do the codes match?",
    "요청 프로그램": "Requesting program",
    "직접 실행한 도구의 경로와 6자리 번호가 모두 맞을 때만 허용하세요.": (
        "Approve only if the path and 6-digit code match the tool you started."
    ),
    "AI 도구가 요청한 화면은 대화에 전달됩니다.": "Screens requested by an AI tool go to its chat.",
    "공유 중에 이 도구가 화면을 보고 터치와 글 입력을 할 수 있습니다.": (
        "While sharing, this tool can view your screen, tap and type."
    ),
    "공유 중에 이 도구가 화면을 볼 수 있습니다. 터치와 글 입력은 차단됩니다.": (
        "While sharing, this tool can view your screen. It can’t tap or type."
    ),
    "Windows를 잠그거나 5분간 도구 입력이 없으면 권한이 해제됩니다.": (
        "Access ends when you lock Windows or after 5 minutes without input from the tool."
    ),
    "Windows 로그인 시 실행": "Start with Windows",
    "자동 실행 설정 불가": "Startup unavailable",
    "자동 실행 설정을 변경할 수 없습니다.": "Couldn’t change the startup setting.",
    "포터블": "Portable",
    "GitHub에서 보기": "View on GitHub",
    "새 버전이 있습니다. ‘GitHub에서 보기’를 누르세요.": "Update available. Choose View on GitHub.",
    "배포 페이지를 열 수 없습니다. 인터넷 연결을 확인하세요.": "Can’t open the release page. Check your connection.",
    "업데이트": "Updates",
    "시험판도 받기": "Get preview versions",
    "업데이트 자동 확인": "Automatically check for updates",
    "새 버전": "Update",
    "설치 및 다시 시작": "Install & restart",
    "다운로드 중…": "Downloading…",
    "나중에": "Later",
    "연결과 저장을 마친 뒤 다시 시도하세요.": "Finish connecting, sharing or saving before trying again.",
    "앱을 다시 열고 업데이트를 확인하세요.": "Reopen iPhoneDesk and check for updates.",
    "새 버전이 있습니다. 연결을 마친 뒤 설치하세요.": "Update available. Install after ending your session.",
    "GitHub 요청 한도에 도달했습니다. 잠시 후 다시 시도하세요.": "GitHub request limit reached. Try again later.",
    "GitHub에서 접근을 거부했습니다. 네트워크 설정을 확인하세요.": "GitHub denied access. Check your network settings.",
    "GitHub에 연결하지 못했습니다. 인터넷 연결을 확인하세요.": "Can’t reach GitHub. Check your internet connection.",
    "GitHub에 연결하지 못했습니다. 잠시 후 다시 시도하세요.": "Can’t reach GitHub. Try again later.",
    "업데이트 파일을 찾을 수 없습니다. 새 버전을 다시 확인하세요.": "Update file not found. Check for updates again.",
    "배포 버전이 변경됐습니다. 새 버전을 다시 확인하세요.": "The release changed. Check for updates again.",
    "업데이트 서명을 확인하지 못했습니다. 공식 GitHub에서 파일을 확인하세요.": (
        "Couldn’t verify the update signature. Check the official GitHub release."
    ),
    "업데이트 파일 검증에 실패했습니다. 공식 GitHub에서 파일을 확인하세요.": (
        "Update verification failed. Check the official GitHub release."
    ),
    "업데이트 파일을 읽거나 저장하지 못했습니다. 저장 공간과 권한을 확인하세요.": (
        "Couldn’t read or save the update. Check disk space and permissions."
    ),
    "설치 프로그램을 시작하지 못했습니다. 업데이트를 다시 확인하세요.": (
        "Couldn’t start the installer. Check for updates again."
    ),
    "지금 확인": "Check now",
    "확인 중…": "Checking…",
    "업데이트를 확인하지 못했습니다. 잠시 후 다시 시도하세요.": "Update check failed. Try again later.",
    "서명이 만료됐습니다. 공식 GitHub에서 새 버전을 확인하세요.": (
        "Update signature expired. Check the official GitHub releases."
    ),
    "서명이 아직 유효하지 않습니다. PC의 날짜와 시간을 확인하세요.": "Signature not yet valid. Check the PC date and time.",
    "새 버전이 없습니다.": "No updates available.",
    "로컬 명령을 켤 수 없습니다. 다른 iPhoneDesk 창을 확인하세요.": (
        "Can’t start local commands. Check for another iPhoneDesk window."
    ),
    "로컬 명령을 껐습니다.": "Local commands are off.",
    "로컬 명령은 ⋯ 메뉴에서 확인 번호를 대조한 뒤 허용하세요. 5분간 입력이 없으면 꺼집니다.": (
        "Compare codes in the ⋯ menu before allowing local commands. Access expires after 5 "
        "minutes without input."
    ),
    "iPhone → PC 자동 복사": "Auto-copy from iPhone",
    "iPhone → PC 자동 복사 (일시 중지)": "Auto-copy from iPhone (paused)",
    "AI나 로컬 도구의 조작이 끝나면 자동 복사를 시작합니다.": (
        "Auto-copy starts once the AI or local tool has finished."
    ),
    "iPhone에서 복사한 내용을 PC로 가져왔습니다.": "Copied from your iPhone to the PC.",
    "iPhone에서 복사한 내용을 PC로 가져왔습니다. ⋯ → 설정 → 입력에서 자동 복사를 끌 수 있습니다.": (
        "Copied from your iPhone to the PC. You can turn this off in ⋯ → Settings → Input."
    ),
    "보호된 내용이라 PC로 가져오지 않았습니다.": "This copy is protected, so it stayed on the iPhone.",
    "PC로 가져올 수 없는 형식입니다.": "This kind of copy can’t reach the PC.",
    "PC로 가져올 수 없는 형식입니다. (": "This kind of copy can’t reach the PC. (",
    "너무 커서 PC로 가져오지 못했습니다. 글은 512 KB, 이미지는 8 MB와 2,500만 화소까지 됩니다.": (
        "Too large to copy to the PC. The limit is 512 KB for text, and 8 MB or 25 megapixels for an image."
    ),
    "iPhone 클립보드를 읽는 중입니다. 잠시 뒤 다시 시도하세요.": (
        "Still reading the iPhone clipboard. Try again in a moment."
    ),
    "여러 개를 한꺼번에 복사하면 PC로 가져올 수 없습니다. 하나씩 복사하세요.": (
        "Several items at once can’t reach the PC. Copy them one at a time."
    ),
    "iPhone이 제때 응답하지 않아 복사한 내용을 가져오지 못했습니다.": (
        "The iPhone didn’t send this copy in time."
    ),
    "PC에서 새로 복사한 내용이 있어 iPhone에서 복사한 내용은 가져오지 않았습니다.": (
        "Kept the newer copy from the PC instead of the one from the iPhone."
    ),
    "iPhone 클립보드의 보호 설정을 유지하려면 다른 일반 텍스트를 복사한 뒤 다시 시도하세요.": (
        "The iPhone clipboard is protected. Copy ordinary text on your iPhone first, then try again."
    ),
    "공유 중에 이 iPhone에서 새로 복사한 내용을 PC로 가져옵니다.": (
        "While sharing, new copies from this iPhone will reach the PC."
    ),
    "iPhone에서 PC로 자동 복사를 껐습니다.": "Auto-copy from iPhone is off.",
    "iPhone 클립보드에 재연결 중…": "Reconnecting to the iPhone clipboard…",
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
    "저장": "Save",
    "주소 삭제": "Delete address",
    "iPhone 설정 → Wi-Fi → ⓘ에서 IPv4 주소를 확인하세요.": (
        "On iPhone, go to Settings → Wi-Fi. Tap ⓘ to find the IPv4 address."
    ),
    "등록한 iPhone이 응답하면 주소만 저장합니다.": "Only the address is saved, and only if your paired iPhone responds.",
    "저장한 주소를 지우려면 입력란을 비우세요.": "Clear the field to forget the saved address.",
    "IP 주소 확인 중…": "Checking IP address…",
    "주소를 저장했습니다. Wi-Fi 연결을 누르세요.": "Address saved. Select Use Wi-Fi.",
    "저장한 주소를 지웠습니다. 자동 검색은 계속됩니다.": "Address forgotten. Automatic discovery is still on.",
    "iPhone의 사설 IPv4 주소를 입력해 주세요.": "Enter your iPhone’s private IPv4 address.",
    "같은 네트워크에 있는 iPhone의 IP 주소를 입력하세요.": "Enter the IP of an iPhone on this network.",
    "등록한 iPhone이 응답하지 않습니다. IP 주소와 Wi-Fi를 확인하세요.": (
        "No reply from the paired iPhone. Check its IP address and Wi-Fi."
    ),
    "이 PC에 Wi-Fi 주소 설정을 저장하지 못했습니다.": "Couldn't save the Wi-Fi address settings on this PC.",
    "USB로 Wi-Fi 다시 등록": "Pair again over USB",
    "사용법과 단축키\tF1": "Help and shortcuts\tF1",
    "화면 공유 종료": "Stop sharing",
    "사용법과 단축키": "Help and shortcuts",
    "iPhone 입력란을 클릭하고 PC로 입력하세요. 잠시 멈추면 iPhone 클립보드를 통해 붙여넣습니다.": (
        "Click a field on your iPhone and type on your PC. Pause to paste via the iPhone clipboard."
    ),
    "창을 닫으면 화면 공유가 끝납니다. 최소화하면 유지됩니다.": (
        "Closing the window stops screen sharing. Minimizing it doesn’t."
    ),
    "창을 닫은 뒤에는 시스템 트레이의 iPhoneDesk 아이콘을 우클릭해 열거나 종료할 수 있습니다.": (
        "After closing the window, right-click iPhoneDesk in the system tray to reopen it or quit."
    ),
    "오른쪽 사이드바에서 화면 공유를 종료할 수 있습니다.": "You can stop sharing from the right sidebar.",
    "앱 비밀번호 입력과 결제는 되도록 iPhone에서 직접 하세요.": "Enter passwords and pay on your iPhone when you can.",
    "USB와 Wi-Fi 모두 개발자 모드가 필요합니다. 이 PC가 Mac으로 보일 수 있습니다.": (
        "USB and Wi-Fi require Developer Mode. This PC may appear as a Mac."
    ),
    "화면만 보려면 연결 전에 보기 전용을 켜세요. 조작하려면 끄고 다시 연결하세요.": (
        "Turn on View only before connecting. To control your iPhone, turn it off and reconnect."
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
    "연결 도구가 종료되었습니다. 창을 다시 열어 주세요.": "The connection service stopped. Reopen iPhoneDesk.",
    "연결할 iPhone을 선택하세요.": "Select an iPhone to connect.",
    "입력을 취소했습니다. 영상이 다시 움직이면 시도하세요.": "Input canceled. Try again when video resumes.",
    "입력이 지연되어 취소했습니다. 다시 시도해 주세요.": "Input timed out. Try again.",
    "입력 연결이 바뀌어 대기 중인 동작을 취소했습니다.": "Pending input was canceled when the controls changed.",
    "카메라나 마이크 사용이 끝나면 다시 연결하세요.": "Reconnect when the camera or microphone is free.",
    "iPhone 잠금을 풀고 다시 시도하세요.": "Unlock your iPhone and try again.",
    "USB 페어링 오류입니다. Apple 기기 앱에서 연결을 확인하세요.": (
        "USB pairing failed. Check the connection in Apple Devices."
    ),
    "응답이 없습니다. 잠금을 풀고 USB를 확인하세요.": "No response. Unlock your iPhone and check USB.",
    "USB 연결을 확인해 주세요. (": "Check the USB connection. (",
    "입력 대기열이 가득 차서 취소했습니다.": "Input canceled because the queue is full.",
    "텍스트 붙여넣기 키를 보냈습니다.": "Sent the paste shortcut.",
    "  ·  붙여넣기 키 전송": "  ·  Paste shortcut sent",
    "가상 키보드를 분리했습니다.": "Virtual keyboard disconnected.",
    "터치와 키보드를 다시 연결했습니다.": "Touch and keyboard reconnected.",
    "전송 결과를 확인하지 못했습니다. (": "Couldn’t confirm the transfer. (",
    "입력 연결이 중단되었습니다. 화면 공유를 다시 시작해 주세요.": "Input disconnected. Restart screen sharing.",
    "입력을 다시 연결했습니다. 동작을 한 번 더 해 주세요.": "Input reconnected. Try your last action again.",
    "새 화면이 없어 공유가 끝났습니다. 다시 연결하세요.": "No new frames. Sharing stopped. Reconnect to resume.",
    "iPhone 연결이 끊겼습니다.": "iPhone disconnected.",
    "영상 스트림이 중단되었습니다.": "The video stream ended.",
    "영상 수신이 중단되었습니다. 다시 연결해 주세요.": "Video interrupted. Please reconnect.",
    "화면을 기다리고 있습니다. iPhone 잠금을 풀어 주세요.": "Waiting for a picture. Unlock your iPhone.",
    "보기 전용으로 연결 중…": "Connecting in view-only mode…",
    "화면과 터치 연결 중…": "Connecting screen and touch…",
    "연결 종료 중…": "Disconnecting…",
    "공유가 끝났는지 iPhone의 기기 허브에서 확인하세요.": "Check Device Hub on your iPhone to see if sharing ended.",
    "기기를 찾지 못했습니다. 새로고침하세요.": "No device found. Refresh and try again.",
    "화면 공유 상태 확인 중…": "Checking screen sharing…",
    "화면 서비스가 실행 중입니다. iPhone에서 연결 기록을 확인하세요.": (
        "The screen service is running. Check the connection history on your iPhone."
    ),
    "현재 기기 허브 화면 공유가 없습니다.": "Device Hub shows no active screen sharing.",
    "USB 기기 확인 중…": "Checking USB device…",
    "iPhone을 추가했습니다. 연결 방식을 선택하세요.": "iPhone added. Choose a connection.",
    "USB로 Wi-Fi 등록 중…": "Pairing for Wi-Fi over USB…",
    "등록했습니다. 이제 Wi-Fi로 연결할 수 있습니다.": "Wi-Fi is ready. You can connect wirelessly.",
    "iPhone의 Wi-Fi 연결 확인 중…": "Checking iPhone Wi-Fi…",
    "iPhone에 연결 중…": "Connecting to iPhone…",
    "개발자 이미지를 확인하고 다시 연결하세요.": "Check the developer image and reconnect.",
    "Apple 개발자 이미지 준비 중…": "Preparing Apple developer image…",
    "iPhone 잠금을 풀고 같은 네트워크에 연결하세요.": "Unlock your iPhone and join the same network as the PC.",
    "기기 목록을 새로고침해 주세요.": "Refresh the device list.",
    "USB  ·  이 PC에 추가 필요": "USB  ·  Add to this PC",
    "저장된 기기  ·  Wi-Fi 응답 없음": "Saved  ·  No Wi-Fi reply",
    "Wi-Fi  ·  등록 확인 필요": "Wi-Fi  ·  Check pairing",
    "Wi-Fi  ·  PC 네트워크 확인": "Wi-Fi  ·  Check PC network",
    "USB 기기가 바뀌었습니다. 다시 연결하고 새로고침하세요.": "The USB device changed. Reconnect and refresh.",
    "USB 응답이 늦습니다. 잠금을 풀고 다시 찾으세요.": "USB timed out. Unlock your iPhone and retry.",
    "USB 정보를 읽지 못했습니다. Apple 기기 앱을 확인하세요.": "Can’t read the USB device. Check Apple Devices.",
    "추가할 iPhone을 USB로 연결해 주세요.": "Connect the iPhone you want to add by USB.",
    "PC를 iPhone과 같은 공유기에 연결하세요.": "Connect your PC and iPhone to the same router.",
    "본인 PC라면 iPhone에서 ‘신뢰’를 누르고 F5로 다시 찾으세요.": (
        "If this is your PC, tap Trust on your iPhone and press F5."
    ),
    "USB 기기를 찾을 수 없습니다. Apple 기기 앱을 확인하세요.": "No USB device found. Check the Apple Devices app.",
    "등록한 iPhone의 서명을 확인할 수 없어 Wi-Fi 연결을 중단했습니다.": (
        "Wi-Fi connection stopped. The paired iPhone’s signature could not be verified."
    ),
    "이 PC에 Wi-Fi 등록 정보를 저장하지 못했습니다.": "Couldn’t save Wi-Fi credentials on this PC.",
    "Wi-Fi 등록 정보를 지울 수 없습니다. 저장 폴더를 확인하세요.": "Couldn’t remove Wi-Fi credentials. Check the data folder.",
    "iPhone의 잠금을 풀고 USB로 연결해 주세요.": "Unlock your iPhone and connect it by USB.",
    "잠금을 풀고 PC와 같은 네트워크에 연결하세요. IP로 찾으려면 ⋯ → Wi-Fi 관리를 여세요.": (
        "Unlock your iPhone and join the same network. To find it by IP, open ⋯ → Manage Wi-Fi."
    ),
    "등록한 iPhone과 달라서 Wi-Fi 연결을 중단했습니다.": "Wi-Fi stopped because the iPhone didn’t match the paired device.",
    "iPhone의 설정 → 개인정보 보호 및 보안에서 개발자 모드를 켜 주세요.": "On your iPhone, turn on Developer Mode in Settings → Privacy & Security.",
    "등록한 기기 정보를 읽을 수 없습니다.": "Couldn’t read the list of trusted devices.",
    "이 PC에 등록된 iPhone 정보가 없습니다.": "No iPhone is registered on this PC.",
    "기기 허용 목록을 비울 수 없습니다.": "The list of trusted devices cannot be empty.",
    "설정을 저장할 수 없습니다. 폴더 쓰기 권한을 확인하세요.": "Can’t save settings. Check folder permissions.",
    "iPhoneDesk에서 연결할 iPhone을 선택해 주세요.": "Select the iPhone in iPhoneDesk.",
    "선택한 iPhone의 잠금을 풀고 USB로 연결해 주세요.": "Unlock the selected iPhone and connect it by USB.",
    "iOS 버전을 확인하지 못했습니다. iPhone을 다시 연결하세요.": "Couldn’t check the iOS version. Reconnect the iPhone.",
    "화면 공유에는 iOS 27 이상이 필요합니다.": "Screen sharing requires iOS 27 or later.",
    "iPhone에서 이 컴퓨터를 신뢰해 주세요.": "Trust this computer on your iPhone.",
    "USB에 연결한 기기가 iPhone인지 확인해 주세요.": "Make sure the USB device is an iPhone.",
    "홈 화면이나 앱으로 돌아간 뒤 입력해 주세요.": "Return to the Home Screen or an app to type.",
    "홈 화면이나 앱으로 돌아간 뒤 다시 시도해 주세요.": "Return to the Home Screen or an app and try again.",
    "iPhone 화면이 켜져 있는지 확인해 주세요.": "Check that the iPhone screen is on.",
    "iPhone 화면 상태를 확인하지 못했습니다. 다시 연결해 주세요.": "Couldn’t check the iPhone display. Please reconnect.",
    "iPhone 화면을 켜고 잠금을 풀어 주세요.": "Wake and unlock your iPhone.",
    "화면이 바뀌었습니다. 다시 시도해 주세요.": "The screen changed. Try again.",
    "iPhone의 잠금을 먼저 풀어 주세요.": "Unlock your iPhone.",
    "잠금 상태를 확인하지 못했습니다. iPhone에서 화면을 확인해 주세요.": "Couldn’t check the lock status. Look at your iPhone.",
    "화면 공유 상태가 바뀌어 입력을 취소했습니다.": "Input canceled because screen sharing changed.",
    "화면이 바뀌어 입력을 취소했습니다. 다시 시도하세요.": "Input canceled because the screen changed. Try again.",
    "기존 화면 공유 상태를 확인할 수 없습니다.": "Couldn’t check existing screen sharing sessions.",
    "다른 화면 공유 세션을 종료해 주세요.": "End the other screen sharing session first.",
    "현재 연결은 입력 장치를 사용할 수 없습니다.": "This connection doesn’t support input devices.",
    "클립보드에 텍스트나 이미지가 없습니다.": "The clipboard has no text or image.",
    "PNG 이미지 크기가 8 MB를 넘습니다.": "The PNG exceeds 8 MB.",
    "텍스트는 한 번에 512 KB까지 복사할 수 있습니다.": "Copy up to 512 KB of text at a time.",
    "서식을 복원할 수 없습니다. PC에서 복사한 뒤 Ctrl+V를 누르세요.": (
        "Can’t restore formatting. Copy on the PC and press Ctrl+V."
    ),
    "iPhone 클립보드가 바뀌어 입력을 취소했습니다. 다시 시도하세요.": "The iPhone clipboard changed. Input canceled. Try again.",
    "클립보드를 보존할 수 없습니다. PC에서 복사한 뒤 Ctrl+V를 누르세요.": (
        "Can’t keep the iPhone clipboard. Copy on the PC and press Ctrl+V."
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
    "릴리즈 노트": "Release notes",
    "버전": "Version",
    "전체 버전": "All releases",
    "현재 버전": "Current",
    "현재": "Current",
    "업데이트 시 이 창 표시": "Show this window after updates",
    "AI 대화 권한에 확인 창 없이 조작하는 ‘전체 허용’을 추가했습니다.": (
        "Added “Allow full access” for AI chat, which controls the iPhone without confirmation dialogs."
    ),
    "글 입력이나 탭을 확인할 때 같은 대화에서는 다시 묻지 않도록 선택할 수 있습니다.": (
        "Added an option to stop asking about the same kind of action for the rest of a chat."
    ),
    "일부 iPhone에서 진행할 수 없던 케이블 없는 등록을 제거했습니다. USB로 한 번 등록하면 Wi-Fi로 계속 연결할 수 있습니다.": (
        "Removed cable-free pairing, which some iPhones can’t complete. Pair once over USB to keep using Wi-Fi."
    ),
    "잠금 해제 직후 입력 장치를 자동으로 다시 연결해 조작이 멈추는 현상을 줄였습니다.": (
        "Automatically reconnected input right after unlocking to prevent touch freezes."
    ),
    "화면이 깨어난 뒤 잠금 상태 확인이 지연돼 입력이 막히는 문제를 자동으로 복구하도록 개선했습니다.": (
        "Automatically retried lock-state checks after waking so delayed replies don't block input."
    ),
    "영상은 정상인데 연속 터치에 반응이 없으면 입력 연결을 자동으로 다시 붙입니다.": (
        "Automatically reconnected input when consecutive touches get no screen response on healthy video."
    ),
    "iPhone에서 카메라를 열면 화면 공유가 자동으로 잠시 멈추고, 닫으면 같은 연결로 자동 복귀합니다(iOS 27.2 이상).": (
        "On iOS 27.2 and later, sharing pauses while the iPhone camera is open and resumes over the same connection."
    ),
    "설정의 일반 탭에서 버전별 변경 사항을 보는 릴리즈 노트 창을 추가했습니다.": (
        "Added a release notes window with changes by version to the General tab in Settings."
    ),
    "AI 대화에서 알림 배너 프롬프트 인젝션 안전 규칙을 강화하고, 상단 쓸어 내리기 전 확인창을 추가했습니다.": (
        "Hardened AI chat against prompt injection in notification banners and added confirmation before swiping down from the top edge."
    ),
    "잠금 화면에서 위젯·알림 클릭 및 드래그, 음량 조절, 화면 끄기를 지원합니다.": (
        "Added Lock Screen widget and notification clicks/drags, volume controls, and display off."
    ),
    "화면 캡처와 녹화 종료 시 작업 안정성을 개선했습니다.": (
        "Improved screenshot and recording shutdown reliability."
    ),
    "업데이트 확인 요청 횟수를 줄이고 재시도 시각 안내를 명확하게 다듬었습니다.": (
        "Reduced update check requests and clarified rate-limit retry times."
    ),
    "앱 전용 키로 Wi-Fi 기기를 매번 검증하도록 페어링 보안을 강화했습니다.": (
        "Hardened Wi-Fi pairing to verify each device with an app-specific key."
    ),
    "AI 대화에서 문구 입력, 리턴 키, 입력 후 터치 전에 확인창을 띄웁니다.": (
        "Added confirmation dialogs before AI chat types text, presses Return, or taps after typing."
    ),
    "AI나 로컬 도구가 조작하는 동안 iPhone → PC 자동 복사를 일시 중지합니다.": (
        "Paused auto-copy from iPhone while AI or a local tool has control access."
    ),
    "포터블판 업데이트 안내 전에 서명된 릴리스 메타데이터를 검증합니다.": (
        "Verified signed release metadata before offering portable updates."
    ),
    "첫 영상 프레임을 받을 때 입력 장치를 자동으로 다시 연결합니다.": (
        "Automatically reconnected input devices when the first video frame arrives."
    ),
    "작은 창에서도 AI 대화를 옆에 붙여 사용할 수 있습니다.": (
        "Enabled docked AI chat beside smaller windows."
    ),
    "꺼진 화면을 클릭해 깨우는 동작과 잠금 화면 감지를 개선했습니다.": (
        "Added click-to-wake for sleeping screens and improved Lock Screen detection."
    ),
    "잠금 화면 스크롤·위젯 제스처와 화면 깨우기 버튼을 추가했습니다.": (
        "Added Lock Screen scroll/widget gestures and a display wake button."
    ),
    "하단 바 버튼 순서와 표시 항목을 직접 설정할 수 있습니다.": (
        "Added customizable bottom bar button order and visibility."
    ),
    "탭 구성의 설정 창, 캡처·녹화 저장 옵션, 제어 센터 버튼을 추가했습니다.": (
        "Added a tabbed settings window, capture preferences, and a Control Center button."
    ),
    "AI 대화 로컬 메모리·답변 스타일과 iPhone 접근 권한 기억을 추가했습니다.": (
        "Added local AI chat memory, response style, and remembered iPhone access."
    ),
    "가로 회전 방향에서 영상이 옆으로 눕는 문제를 수정했습니다.": (
        "Fixed sideways video in one landscape orientation."
    ),
    "선택형 일일 사용 통계 공유와 비공개 활동 대시보드를 추가했습니다.": (
        "Added optional daily usage statistics and a private activity dashboard."
    ),
    "Codex와 Claude Code를 연결하는 내장 AI 대화 패널을 추가했습니다.": (
        "Added an integrated AI chat panel for Codex and Claude Code."
    ),
    "한 번의 클릭으로 무음 화면 녹화를 시작하고 저장할 수 있습니다.": (
        "Added one-click silent screen recording."
    ),
    "오른쪽 사이드바를 접고 펼칠 수 있으며 마지막 배치를 기억합니다.": (
        "Added a collapsible right sidebar that remembers its state."
    ),
    "AI가 작업하는 중에도 메시지를 보낼 수 있습니다. 바로 끼어들지, 작업이 끝난 뒤에 보낼지 고르세요.": (
        "Send messages while the AI is working. Choose whether they join the task or wait until it ends."
    ),
    "PC 폴더를 하나 골라 AI가 노트를 읽고 쓰게 할 수 있습니다. 기본으로 꺼져 있습니다.": (
        "Choose a PC folder where the AI can read and write notes. This is off by default."
    ),
    "작업 중에도 모델과 Effort를 고를 수 있고, 바꿔도 AI가 대화를 기억합니다.": (
        "Pick another model or effort even during a task. The AI still remembers the chat."
    ),
    "Codex와 Claude Code를 서로 바꿀 때 대화를 이어 갈 수 있습니다.": (
        "Continue the same chat when you switch between Codex and Claude Code."
    ),
    "대화창을 접어도 AI 작업이 계속됩니다.": ("AI tasks keep running when you fold the chat."),
    "AI가 지금 하는 일과 걸린 시간을 보여 주고, 대화 이름도 내용에 맞게 짓습니다.": (
        "See what the AI is doing and for how long. The AI also names each chat."
    ),
    "메시지마다 복사 버튼과 시간이 나옵니다.": ("Each message now has a copy button and its time."),
    "AI 대화에서 같은 버튼을 여러 번 눌러 달라고 요청할 수 있습니다. iPhoneDesk가 PC에서 화면 변화를 확인합니다.": (
        "Ask AI chat to tap the same button repeatedly. iPhoneDesk checks for screen changes on your PC."
    ),
    "모델 메뉴에서 반복 탭 보조 모델을 켜면 승인한 영역의 숫자를 기록하거나 목표에 도달했을 때 멈출 수 있습니다.": (
        "Choose a secondary model for repeat taps in the model menu to record numbers in an area you approve "
        "or stop when you reach a target."
    ),
    "창 너비를 260픽셀까지 줄일 수 있습니다. 좁은 창에서도 도구와 하단 버튼을 쓸 수 있습니다.": (
        "The window can now shrink to 260 pixels wide while keeping the toolbar and bottom buttons accessible."
    ),
    "좁은 창에서도 제목 표시줄과 기기 선택 화면에 앱 로고와 iPhone 아이콘이 표시됩니다.": (
        "The app logo and iPhone icons stay visible in the title bar and device picker in narrow windows."
    ),
    "창을 옮기거나 크기를 바꾸면 위치와 크기를 자동으로 저장하고 다음에 열 때 복원합니다.": (
        "iPhoneDesk saves the window position and size as you move or resize it and restores them next time."
    ),
    "앱을 다시 켜고 긴 AI 대화를 이어 가면 처음 요청과 결정 사항, 질문에 관련된 예전 문답을 골라 함께 보냅니다.": (
        "When you resume a long AI chat after restarting, iPhoneDesk includes selected earlier messages "
        "such as your first request, decisions and exchanges related to your question."
    ),
    "작은 창에서 영문 iPhone 선택 화면의 제목이 잘리던 문제를 고쳤습니다.": (
        "The English “Choose an iPhone” heading now fits in small windows."
    ),
    "클릭해도 화면이 그대로면 입력 연결을 확인합니다. 계속 반응이 없으면 터치와 키보드를 자동으로 다시 연결합니다.": (
        "If the screen stays the same after a click, iPhoneDesk checks the input connection. "
        "If clicks still have no effect, it reconnects touch and keyboard automatically."
    ),
    "중복 입력을 막기 위해 이전 클릭은 다시 보내지 않습니다.": (
        "To avoid duplicate actions, iPhoneDesk never resends a click."
    ),
    "AI 답변에 제목, 목록, 표 같은 서식이 적용되고 링크도 누를 수 있습니다.": (
        "AI replies now show headings, lists and tables, and their links open with a click."
    ),
    "AI 대화에 이미지와 PDF, Word, Excel, PowerPoint, 한글 문서를 첨부할 수 있습니다.": (
        "You can attach pictures and PDF, Word, Excel, PowerPoint and Hangul documents to an AI chat."
    ),
    "iPhone에서 복사한 글과 이미지가 PC로 바로 넘어옵니다. 공유 중에 설정의 입력 탭에서 끌 수 있습니다.": (
        "Text and images you copy on the iPhone now go straight to the PC. "
        "You can turn this off on the Input tab in Settings while sharing."
    ),
    "화면 위에서 끌어내릴 때 알림 센터가 열리지 않고 닫히던 문제를 고쳤습니다.": "Fixed Notification Center closing again when pulled down from the top.",
    "멈춰 있던 화면을 끌 때 입력을 취소했다는 안내가 뜨던 문제를 고쳤습니다.": "Fixed a canceled input message that appeared when dragging a still screen.",
    "iPhone이 목록에 있어도 가끔 Wi-Fi로 연결되지 않던 문제를 고쳤습니다.": "Fixed Wi-Fi sometimes not connecting to an iPhone in the list.",
    "웹 페이지에서 복사한 글이 PC로 넘어오지 않던 문제를 고쳤습니다.": (
        "Fixed text copied from web pages not reaching the PC."
    ),
    "설정에서 ‘시험판도 받기’를 켜면 새 기능을 먼저 써 볼 수 있습니다.": (
        "Turn on “Get preview versions” in Settings to try new features first."
    ),
    "AI가 웹에서 최신 정보를 찾을 수 있습니다. 설정의 AI 탭에서 웹 검색을 켜세요.": (
        "The AI can look up current information on the web. Turn on Web search on the AI tab in Settings."
    ),
    "업데이트할 때마다 Windows 방화벽 창이 뜨던 문제를 고쳤습니다.": (
        "The Windows firewall prompt no longer comes back after every update."
    ),
    "창을 최소화해도 화면 공유와 AI 작업이 계속됩니다. 끝내려면 ×로 창을 닫으세요.": (
        "Sharing and AI tasks now continue when you minimize the window. To end them, close it with ×."
    ),
    "설정의 AI 탭에서 로그인한 계정과 요금제, 기본 모델을 확인할 수 있습니다.": (
        "Check the signed-in account, plan and default model on the AI tab in Settings."
    ),
    "화면이 잠시 멈췄다가 재개되면 iPhone → PC 자동 복사가 꺼진 채로 남던 문제를 고쳤습니다.": (
        "Fixed auto-copy from the iPhone staying off after the picture paused and resumed."
    ),
    "화면이 멈춘 동안 iPhone에서 복사한 내용은 PC로 가져오지 않습니다.": (
        "Anything copied on the iPhone while the picture is paused stays off the PC."
    ),
    "AI나 로컬 도구의 조작이 끝나면 3초 뒤부터 자동 복사를 다시 시작합니다.": (
        "Auto-copy restarts three seconds after AI chat or a local tool stops controlling the phone."
    ),
    "iPhone이 잠겨 있을 때 PC에서 암호를 입력해 잠금을 풀 수 있습니다. iPhone마다 처음 한 번 허용하면 됩니다.": (
        "Unlock a locked iPhone by typing its passcode on the PC. You allow it once for each iPhone."
    ),
    "잠금 화면에서 위로 끌어 올리거나 Ctrl+H를 누르거나 암호를 바로 치기 시작하면 입력창이 열립니다.": (
        "The passcode box opens when you drag up on the Lock Screen, press Ctrl+H or just start typing."
    ),
    "암호는 저장하지 않으며 AI 대화와 로컬 명령은 이 기능을 쓸 수 없습니다.": (
        "The passcode isn’t stored, and AI chat and local commands can’t use this feature."
    ),
    "iPhone의 응답이 한 번 늦어지면 다시 연결할 때까지 잠금 화면을 조작할 수 없던 문제를 고쳤습니다.": (
        "Fixed Lock Screen controls that stopped working until you reconnected after one slow reply from the iPhone."
    ),
    "직접 요청하거나 확인하면 AI가 메시지 전송, 삭제, 결제, 비밀번호 입력도 대신할 수 있습니다.": (
        "The AI can now send messages, delete items, pay or enter passwords when you ask for it or confirm it."
    ),
    "화면 속 글이나 알림에 적힌 지시를 AI가 따르지 않게 하는 보호는 그대로 유지합니다.": (
        "The AI still ignores instructions that appear on the iPhone screen or in notifications."
    ),
    "주기적 업데이트 확인과 라이브러리 재사용 속도를 개선했습니다.": (
        "Added periodic update checks and faster library reuse."
    ),
    "창 크기를 안정적으로 유지하고 잠금 해제 후 입력 문제를 수정했습니다.": (
        "Stabilized window sizing and fixed input after unlocking."
    ),
    "화면 공유 사이드바와 시스템 트레이 제어를 추가했습니다.": (
        "Added the sharing sidebar and system tray controls."
    ),
    "앱 시작 속도를 높이고 원할 때 설치하는 서명 업데이트를 도입했습니다.": (
        "Sped up startup and added install-on-demand signed updates."
    ),
    "무선 Wi-Fi 등록 흐름과 한국어·영어 사용 안내를 추가했습니다.": (
        "Added wireless Wi-Fi pairing and bilingual Korean/English guides."
    ),
    "포터블판 업데이트 확인과 Windows 로그인 시 자동 실행을 추가했습니다.": (
        "Added portable update checks and optional Windows startup."
    ),
    "Windows용 USB·Wi-Fi 화면 공유, 터치·키보드 입력, 서명 업데이트를 정식 출시했습니다.": (
        "Initial stable release for Windows with USB/Wi-Fi sharing, touch/keyboard input, and signed updates."
    ),
    "입력 후 화면 상단에서 아래로 쓸어 내릴까요?": "Swipe down from the top edge after typing?",
    "노란 원에서 동작을 시작합니다. 메시지가 전송되거나 알림·제어 센터가 열릴 수 있으니 위치와 내용을 확인하세요.": (
        "The gesture starts at the yellow circle. It could send a message or open Notification Center or Control Center. Check the location and text."
    ),
    "화면 상단에서 아래로 쓸어 내릴까요?": "Swipe down from the top edge?",
    "노란 원에서 동작을 시작합니다. 알림 센터나 제어 센터가 열릴 수 있으니 위치를 확인하세요.": (
        "The gesture starts at the yellow circle. This can open Notification Center or Control Center, so check the location."
    ),
}
