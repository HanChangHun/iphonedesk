"""Per-conversation choices and the capabilities reported by a local CLI."""

import re
from dataclasses import dataclass

PROVIDERS = {"codex": "Codex", "claude": "Claude Code"}
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+\[\]-]{0,119}")


@dataclass(frozen=True)
class Options:
    provider: str = "codex"
    model: str = ""
    effort: str = ""
    fast: bool = False

    def __post_init__(self):
        # Never turn a saved setting into another command-line flag.
        if self.provider not in PROVIDERS or type(self.fast) is not bool:
            raise ValueError("Invalid chat options")
        for value in (self.model, self.effort):
            if not isinstance(value, str) or (value and not _IDENTIFIER.fullmatch(value)):
                raise ValueError("Invalid chat option")


@dataclass(frozen=True)
class Model:
    name: str
    efforts: tuple[str, ...] = ()
    fast: bool = False
    check_fast: bool = False

    def supports(self, options, *, allow_check=False):
        speed = not options.fast or self.fast or (allow_check and self.check_fast)
        return speed and (not options.effort or options.effort in self.efforts)


def catalog(provider, entries, *, fast_state=None, fast_disabled=None):
    """Index by CLI identifier. The empty key denotes the configured default."""
    result = {}
    entries = [item for item in entries if isinstance(item, dict)]
    # Claude's default entry just says "Default (recommended)". Use the display
    # name of the model it resolves to, keeping the default's own capabilities.
    labels = {
        item["resolvedModel"]: item["displayName"]
        for item in entries
        if item.get("value") != "default"
        and isinstance(item.get("resolvedModel"), str)
        and isinstance(item.get("displayName"), str)
    }
    for entry in entries:
        check_fast = False
        if provider == "claude":
            key = entry.get("value")
            if key == "default":
                key = ""
            resolved = entry.get("resolvedModel")
            if resolved is not None and not isinstance(resolved, str):
                continue
            name = labels.get(resolved) or resolved or entry.get("displayName") or key
            # Model support and permission in this CLI session are independent.
            supported = entry.get("supportsFastMode") is True
            fast = supported and fast_state in ("on", "off") and not fast_disabled
            check_fast = (
                supported
                and fast_state == "off"
                and fast_disabled
                in (
                    "sdk_opt_in_required",
                    "preference",
                    "model_not_allowed",
                )
            )
            efforts = entry.get("supportedEffortLevels") if entry.get("supportsEffort") is not False else []
        else:
            if entry.get("hidden") or "image" not in (entry.get("inputModalities", ["image"]) or []):
                continue
            key = entry.get("model")
            name = entry.get("displayName") or key
            fast = any(
                isinstance(tier, dict) and tier.get("id") == "priority"
                for tier in entry.get("serviceTiers") or []
            )
            speeds = entry.get("additionalSpeedTiers")
            fast = fast or (isinstance(speeds, list) and "fast" in speeds)
            efforts = [
                item.get("reasoningEffort")
                for item in entry.get("supportedReasoningEfforts") or []
                if isinstance(item, dict)
            ]
        if not isinstance(key, str) or (key and not _IDENTIFIER.fullmatch(key)) or not isinstance(name, str):
            continue
        if not isinstance(efforts, list):
            efforts = []
        levels = dict.fromkeys(e for e in efforts if isinstance(e, str) and _IDENTIFIER.fullmatch(e))
        result[key] = Model(name, tuple(levels), fast, check_fast)
    return result
