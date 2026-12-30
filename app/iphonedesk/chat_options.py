"""Per-conversation choices and the capabilities reported by a local CLI."""

import re
from dataclasses import dataclass

PROVIDERS = {"codex": "Codex", "claude": "Claude Code"}
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+\[\]-]{0,119}")
# Reasons that may no longer apply once a session asks for fast mode.
_FAST_AFTER_OPT_IN = ("sdk_opt_in_required", "preference", "model_not_allowed")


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
class Account:
    """What a signed-in CLI says about itself. Only shown to the user, never saved or sent."""

    email: str = ""
    plan: str = ""
    organization: str = ""
    version: str = ""


def _codex_plan(plan):
    """Turn a wire name such as self_serve_business_prolite into Business (Pro Lite)."""
    names = {"prolite": "Pro Lite", "promax": "Pro Max"}
    family, _, rest = plan.removeprefix("self_serve_").partition("_")
    if family == "unknown":
        return ""
    title = names.get(family, family.capitalize())
    return f"{title} ({names.get(rest, rest.replace('_', ' ').capitalize())})" if rest else title


def codex_account(data, version=""):
    data = data if isinstance(data, dict) else {}
    kinds = {"apiKey": "API key", "amazonBedrock": "Amazon Bedrock", "gcp": "Google Cloud"}
    plan = kinds.get(data.get("type")) or _codex_plan(str(data.get("planType") or ""))
    return Account(str(data.get("email") or ""), plan, str(data.get("workspaceName") or ""), version)


def claude_account(data, version=""):
    data = data if isinstance(data, dict) else {}
    clouds = {"bedrock": "Amazon Bedrock", "vertex": "Google Cloud", "foundry": "Microsoft Foundry"}
    plan = clouds.get(data.get("apiProvider")) or str(data.get("subscriptionType") or "")
    if not plan and data.get("apiKeySource"):
        plan = "API key"
    return Account(str(data.get("email") or ""), plan, str(data.get("organization") or ""), version)


@dataclass(frozen=True)
class Model:
    name: str
    efforts: tuple[str, ...] = ()
    fast: bool = False
    check_fast: bool = False
    id: str = ""  # What a default entry stands for.
    default: str = ""  # The model's own effort.

    def supports(self, options, *, allow_check=False):
        speed = not options.fast or self.fast or (allow_check and self.check_fast)
        return speed and (not options.effort or options.effort in self.efforts)


def _codex_entry(entry):
    if entry.get("hidden") or "image" not in (entry.get("inputModalities", ["image"]) or []):
        return None
    key = entry.get("model")
    speeds = entry.get("additionalSpeedTiers")
    fast = (isinstance(speeds, list) and "fast" in speeds) or any(
        isinstance(tier, dict) and tier.get("id") == "priority" for tier in entry.get("serviceTiers") or []
    )
    efforts = [
        item.get("reasoningEffort")
        for item in entry.get("supportedReasoningEfforts") or []
        if isinstance(item, dict)
    ]
    return key, entry.get("displayName") or key, efforts, fast, False, entry.get("defaultReasoningEffort")


def _claude_entry(entry, labels, state, disabled):
    key = "" if entry.get("value") == "default" else entry.get("value")
    resolved = entry.get("resolvedModel")
    if resolved is not None and not isinstance(resolved, str):
        return None
    name = labels.get(resolved) or resolved or entry.get("displayName") or key
    efforts = entry.get("supportedEffortLevels") if entry.get("supportsEffort") is not False else []
    # Model support and permission in this CLI session are independent.
    supported = entry.get("supportsFastMode") is True
    fast = supported and state in ("on", "off") and not disabled
    check_fast = supported and state == "off" and disabled in _FAST_AFTER_OPT_IN
    return key, name, efforts, fast, check_fast, None


def catalog(provider, entries, *, fast_state=None, fast_disabled=None):
    """Index by CLI identifier. The empty key denotes the configured default."""
    entries = [item for item in entries if isinstance(item, dict)]
    if provider == "claude":
        # Claude's default entry just says "Default (recommended)". Use the display
        # name of the model it resolves to, keeping the default's own capabilities.
        labels = {
            item["resolvedModel"]: item["displayName"]
            for item in entries
            if item.get("value") != "default"
            and isinstance(item.get("resolvedModel"), str)
            and isinstance(item.get("displayName"), str)
        }
        found = [_claude_entry(item, labels, fast_state, fast_disabled) for item in entries]
    else:
        found = [_codex_entry(item) for item in entries]
    result = {}
    for key, name, efforts, fast, check_fast, default in filter(None, found):
        if not isinstance(key, str) or (key and not _IDENTIFIER.fullmatch(key)) or not isinstance(name, str):
            continue
        if not isinstance(efforts, list):
            efforts = []
        levels = dict.fromkeys(e for e in efforts if isinstance(e, str) and _IDENTIFIER.fullmatch(e))
        default = default if default in levels else ""
        result[key] = Model(name, tuple(levels), fast, check_fast, key, default)
    return result
