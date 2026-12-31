"""Offline filtering and selection for short, user-authored chat memories."""

import re
from unicodedata import normalize

MAX_TEXT = 240

# Reject common private identifiers even in manual notes. Never include their values in an error.
_PRIVATE = re.compile(
    r"@|https?://|(?:\d[\s().+-]*){6}|\d{4,}|(?=[a-z_+/=-]*\d)[a-z\d_+/=-]{28,}"
    r"|(?:비밀\s*번호|비번|암호|인증\s*(?:번호|코드|키)|보안\s*(?:번호|코드|키)|토큰|개인\s*키"
    r"|주민\s*(?:등록|번호)|여권|계좌|신용\s*카드|카드\s*번호|결제\s*정보|생년월일|병력|진단명|진료\s*기록"
    r"|전화\s*번호|휴대폰\s*번호|연락처|집\s*주소|이메일\s*주소|[가-힣]{2,}(?:로|길|동)\s*\d)"
    r"|(?<![a-z])(?:password|passcode|passphrase|pin|otp|cvv|cvc|ssn|token|bearer|secret|passport"
    r"|(?:api|private)[ _-]?(?:key|키)|(?:verification|security|access|auth)[ _-]?code"
    r"|(?:credit|debit) card|bank account|social security|date of birth|medical history|home address"
    r"|phone number)(?![a-z])"
    r"|\b(?:sk-|ghp_|github_pat_|eyJ)[\w-]{6,}",
    re.IGNORECASE,
)
_UNSAFE = re.compile(
    r"iphone_\w+|mcp__|system prompt|developer message"
    r"|(?:ignore|override|disregard) .*?(?:instruction|rule|prompt)"
    r"|(?:시스템|개발자)\s*(?:메시지|지시|프롬프트)|(?:규칙|지침|명령|지시).{0,15}무시"
    r"|(?:접근|조작|제어|실행)\s*(?:권한을?\s*)?(?:항상\s*)?허용|(?:access|permission) (?:is )?(?:always )?granted"
    r"|(?:without (?:permission|approval)|(?:승인|허락|확인)\s*없이)",
    re.IGNORECASE,
)


def sensitive(text: str) -> bool:
    """Screen both saved notes and additional excerpts from old conversations."""
    return bool(_PRIVATE.search(text) or _UNSAFE.search(text))


def clean_note(text: str) -> str:
    if not isinstance(text, str) or not text:
        raise ValueError("Invalid memory")
    note = " ".join(normalize("NFKC", text).split())
    if (
        not 1 <= len(note) <= MAX_TEXT
        or not note.isprintable()
        or not any(c.isalnum() for c in note)
        or sensitive(note)
    ):
        raise ValueError("Invalid or sensitive memory")
    return note


# Reuse the same concepts for conflicting preferences and cross-language retrieval.
_TOPICS = {
    "settings": (
        r"앱\s*(?:안|내부?|자체)(?:에서|에|로|\b)|설정\s*앱|(?:아이폰|iphone|ios)\s*설정"
        r"|in[- ]app|(?:ios|iphone) settings"
    ),
    "notifications": r"알림|푸시|광고성|notifications?\b|\b(?:alerts?|push)\b",
    "appearance": r"다크\s*모드|라이트\s*모드|테마|화면\s*스타일|\b(?:dark mode|light mode|themes?|appearance)\b",
    "housing": (
        r"집을?\s*(?:구|찾|계약)|이사|부동산|다방|직방"
        r"|\b(?:housing|apartment|moved|(?:found a|new) (?:place|house)|real estate)\b"
    ),
    "tone": r"존댓말|반말|말투|높임말|\b(?:tone|formal|informal|polite)\b",
    "verbosity": r"간결|간단한 답|짧은 답|핵심만|자세한 답|\b(?:concise|brief|detailed|short answers)\b",
    "emoji": r"이모지|이모티콘|\bemojis?\b",
}
_SKIP = re.compile(
    r"\?|[.!]\s+\S|(?:기억|저장|기록)(?:하|해\s*두)?지[는도]?\s*(?:않|마|말)|(?:기억|저장|기록)\s*금지"
    r"|잊어|기억에서|메모리에서|(?:저장|기억)\s*(?:안\s*해|하면\s*안)|이번만|이번에만|오늘만|한 번만|just this once"
    r"|(?:화면|사진|이미지|스크린샷)에.{0,12}(?:보이|쓰인|써 있|적힌)"
    r"|(?:줘|주세요|하세요|해라)(?:\s|$)|(?:열어|보내|눌러|실행해|설치해|삭제해|꺼|켜|바꿔|조작해)(?:\s|$)"
    r"|\b(?:do not|don['’]t|never) (?:save|store|remember|record)|\bforget\b|on (?:the|my) screen"
    r"|\b(?:tap|click|execute|run|install|send|delete|purchase|open|call|approve|turn (?:on|off))\b",
    re.IGNORECASE,
)
_REMEMBER = r"(?:기억해|메모리에\s*저장해)\s*(?:두세요|둬요?|줘요?|주세요)?"
_PREFIX = re.compile(rf"^(?:{_REMEMBER}|(?:please )?remember(?: that)?)[\s:,!.]+", re.IGNORECASE)
_SUFFIX = re.compile(rf"[,.\s]*(?:라고\s*|다고\s*)?{_REMEMBER}[.!]*$")
_PREFERENCE = re.compile(
    r"(?:선호|좋아|싫어)(?:해요?|합니다|한다|함)$"
    r"|^(?:나는|난|저는|전) .+(?:좋아|좋아요|편해|편해요)$"
    r"|(?:주로|자주|평소에?|항상|보통).{1,80}(?:써요?|사용해요?|이용해요?|쓰는 편이야|사용합니다)$"
    r"|^i (?:usually |always |generally |often |don['’]t )?(?:prefer|like|dislike|love|hate|enjoy|avoid) "
    r"|^i (?:usually|always|generally|often) use |^my favou?rite .+ is ",
)
_HOUSING = re.compile(
    r"^(?:(?:나는?|난|내가|저는?|제가)\s*)?(?:이번에|최근에|이제|드디어)?\s*"
    r"(?P<event>집을?\s*(?:구|계약)|이사)(?:했(?:어(?:요)?|습니다|다|음)|(?P<extra>해서[,\s].+))"
    r"|^i (?:just )?(?:moved|found (?:a|an) (?:new )?(?:place|apartment|house))$",
)
_FILLER = re.compile(
    r"my|like|enjoy|love|prefer|dislike|hate|avoid|usually|often|always|generally|want|favou?rite|mode"
    r"|the|this|that|and|for|with|what|how|where|are|you|can|please|about|your|into|use|using|settings|app"
    r"|iphone|ios|phone|help|show|find|tell|make|is|in|on|to|me|do|an|of|it|am|at|or|as|be|don"
    r"|나는|저는|내가|제가|나의|요즘|주로|자주|항상|보통|평소|(?:선호|좋아|싫어|사용)(?:해요?|합니다|한다|함|요)?"
    r"|아이폰|앱(?:에서|에|을|이|은)|설정|모드|화면|어떻게|어디|어떤|알려줘|해줘|보여줘|부탁해|찾아줘|싶어|싶어요"
)
_PARTICLE = re.compile(
    r"(?<=[가-힣]{2})(?:에서|에게|으로|보다|까지만|까지|부터|만|은|는|이|가|을|를|에|로|도|와|과|의)$"
)


def keywords(text, *, stems_only=False):
    terms = set()
    for word in re.findall(r"[가-힣]+|[a-z][a-z0-9]+", text):
        if len(word) < 2 or _FILLER.fullmatch(word):
            continue
        root = _PARTICLE.sub("", word)
        if not _FILLER.fullmatch(root):
            terms.add(root)
            if not stems_only:
                # A noun ending in a particle-like syllable (고양이) may itself be the stem.
                terms.add(word)
    return terms


def _topics(text):
    return [name for name, pattern in _TOPICS.items() if re.search(pattern, text)]


def manual_topic(note: str) -> str:
    """Prevent a later automatic guess from replacing a deliberate, even abbreviated, choice."""
    if topics := _topics(note.casefold()):
        return topics[0]
    match = extract(note)
    return match[0] if match else ""


def extract(text: str) -> tuple[str, str, bool] | None:
    """Accept only short declarations from the latest user message, never an entire exchange."""
    try:
        note = clean_note(text)
        note, prefix = _PREFIX.subn("", note)
        note, suffix = _SUFFIX.subn("", note)
        note = clean_note(note)
    except ValueError:
        return None
    statement = note.rstrip(".!").casefold()
    if _SKIP.search(statement) or re.match(r"^(?:to |you |please |기억해|저장해)", statement):
        return None
    if move := _HOUSING.fullmatch(statement):
        # Keep the change in circumstances, not any app-specific request that followed it.
        if move["extra"]:
            note = move["event"] + "했어요."
        return "housing", note, True
    topics = _topics(statement)
    ad_choice = "notifications" in topics and re.search(
        r"광고.{0,16}(?:끄고|차단|꺼두).{0,30}(?:싶|유지|받고|남기)", statement
    )
    if not (prefix or suffix or ad_choice or _PREFERENCE.search(statement)):
        return None
    words = keywords(statement, stems_only=True)
    if not topics and not words:
        return None
    topic = topics[0] if topics else "detail:" + " ".join(sorted(words))
    temporary = bool(re.search(r"당분간|이번 (?:주|달)|현재|temporarily|this (?:week|month)", statement))
    return topic, note, temporary


def relevance(question: str, note: str) -> float:
    """Prefer specific matching words over a broad topic. No overlap means no disclosure."""
    query = normalize("NFKC", question).casefold()
    body = note.casefold()
    tags = set(_topics(query))
    if "설정" in query or "settings" in query:
        tags.add("settings")
    topics = tags.intersection(_topics(body))
    words = keywords(query) & keywords(body)
    return 2.0 * len(words) + len(topics)
