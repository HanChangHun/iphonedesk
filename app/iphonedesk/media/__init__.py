"""Local media for a single, explicitly selected iPhone session."""

from dataclasses import dataclass

MEDIA_WAIT = "영상 대기 중 · 입력 일시 중지"
STILL_VIEW = "대체 화면 · 입력 일시 중지"


@dataclass(frozen=True, slots=True)
class State:
    recording: bool = False
    buffering: bool = False
    sound: str = "off"
    frozen: bool = False
