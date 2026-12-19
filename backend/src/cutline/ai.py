"""The AI models Cutline can edit with, the choice each person makes, and one way to call any of them.

Every model runs on Amazon Bedrock in the app's own AWS account. Claude models go through the Anthropic
SDK; other makers' models (OpenAI GPT) go through Bedrock's Converse API. If the chosen model cannot be
reached, the call moves on to the fallback model, so a video is still edited.
"""
from __future__ import annotations

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, wait
from functools import lru_cache

import boto3
from botocore.config import Config

from . import common as c

log = logging.getLogger(__name__)

MODELS = [
    {"id": "global.openai.gpt-6.3-astra", "name": "GPT-6.3 Astra", "maker": "OpenAI",
     "note": "OpenAI's newest flagship. Sees your frames and plans the whole edit."},
    {"id": "global.anthropic.claude-fable-5-2", "name": "Claude Fable 5.2", "maker": "Anthropic",
     "note": "Anthropic's most capable model. Careful, detailed edits."},
    {"id": "global.anthropic.claude-opus-5-5", "name": "Claude Opus 5.5", "maker": "Anthropic",
     "note": "Strong all-rounder, a little faster."},
    {"id": "global.anthropic.claude-fable-5-1", "name": "Claude Fable 5.1", "maker": "Anthropic",
     "note": "The model Cutline used first. Also the backup when another model is unavailable."},
]
BY_ID = {m["id"]: m for m in MODELS}
DEFAULT_MODEL = os.environ.get("MODEL_ID") or MODELS[0]["id"]
FALLBACK_MODEL = "global.anthropic.claude-fable-5-1"
if DEFAULT_MODEL not in BY_ID:
    DEFAULT_MODEL = MODELS[0]["id"]

# Converse takes at most 20 images in one request, so frames are thinned out evenly beyond that.
MAX_IMAGES_CONVERSE = 20
STATUS_TTL = 6 * 3600


class Declined(RuntimeError):
    """The model refused the request."""


def name_of(model: str) -> str:
    return BY_ID.get(model, {}).get("name", model)


def is_claude(model: str) -> bool:
    return ".anthropic." in model or model.startswith("anthropic.")


# ---- per-person choice ---------------------------------------------------------------------------

def user_model(uid: str) -> str:
    item = c.table().get_item(Key={"pk": f"USER#{uid}", "sk": "SETTINGS"}).get("Item") or {}
    model = item.get("model")
    return model if model in BY_ID else DEFAULT_MODEL


def set_user_model(uid: str, model: str) -> str:
    if model not in BY_ID:
        raise ValueError("Choose one of the listed models.")
    c.table().update_item(Key={"pk": f"USER#{uid}", "sk": "SETTINGS"},
                          UpdateExpression="SET #m = :m, updatedAt = :t",
                          ExpressionAttributeNames={"#m": "model"},
                          ExpressionAttributeValues={":m": model, ":t": c.now_iso()})
    return model


# ---- calling a model -----------------------------------------------------------------------------
# A part is ("text", str) or ("jpeg", bytes).

@lru_cache(maxsize=None)
def _anthropic():
    from anthropic import AnthropicBedrock
    return AnthropicBedrock(aws_region=c.BEDROCK_REGION)


@lru_cache(maxsize=None)
def _bedrock():
    return boto3.client("bedrock-runtime", region_name=c.BEDROCK_REGION,
                        config=Config(read_timeout=840, connect_timeout=10, retries={"max_attempts": 2}))


def _thin_images(parts: list[tuple], limit: int) -> list[tuple]:
    """Keeps at most `limit` images: timelines first (they cover a whole clip), then frames spread evenly."""
    idx = [i for i, p in enumerate(parts) if p[0] == "jpeg"]
    if len(idx) <= limit:
        return parts
    first = [i for i in idx if i and parts[i - 1][0] == "text" and parts[i - 1][1].startswith("timeline of ")]
    keep = set(first[:limit])
    rest = [i for i in idx if i not in keep]
    room = limit - len(keep)
    if room == 1:
        keep.add(rest[len(rest) // 2])
    elif room > 1:
        keep |= {rest[round(k * (len(rest) - 1) / (room - 1))] for k in range(room)}
    out = []
    for i, p in enumerate(parts):
        if p[0] != "jpeg" or i in keep:
            out.append(p)
        elif out and out[-1][0] == "text" and out[-1][1].startswith(("frame of ", "timeline of ")):
            out.pop()  # drop the label of an image that was left out
    return out


def _call_claude(model: str, system: str, parts: list[tuple], max_tokens: int, effort: str) -> str:
    import base64
    content = [{"type": "text", "text": p[1]} if p[0] == "text" else
               {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.b64encode(p[1]).decode()}} for p in parts]
    with _anthropic().messages.stream(model=model, max_tokens=max_tokens, system=system,
                                      output_config={"effort": effort},
                                      messages=[{"role": "user", "content": content}]) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise Declined("model declined the request")
    return "".join(b.text for b in msg.content if b.type == "text")


def _call_converse(model: str, system: str, parts: list[tuple], max_tokens: int, _effort: str) -> str:
    content = [{"text": p[1]} if p[0] == "text" else {"image": {"format": "jpeg", "source": {"bytes": p[1]}}}
               for p in _thin_images(parts, MAX_IMAGES_CONVERSE)]
    res = _bedrock().converse(modelId=model, system=[{"text": system}],
                              messages=[{"role": "user", "content": content}],
                              inferenceConfig={"maxTokens": max_tokens})
    if res.get("stopReason") in ("content_filtered", "guardrail_intervened"):
        raise Declined("model declined the request")
    blocks = res.get("output", {}).get("message", {}).get("content", [])
    return "".join(b["text"] for b in blocks if "text" in b)


def complete(model: str, system: str, parts: list[tuple], *, max_tokens: int = 32000,
             effort: str = "high") -> tuple[str, str]:
    """Runs the chosen model, then the fallback model. Returns (text, model that answered)."""
    tried, last = [], None
    for m in dict.fromkeys([model, FALLBACK_MODEL]):
        call = _call_claude if is_claude(m) else _call_converse
        try:
            return call(m, system, parts, max_tokens, effort), m
        except Exception as e:  # noqa: BLE001 - any failure moves on to the next model
            log.warning("model %s failed: %s", m, e)
            tried.append(m)
            last = e
    raise RuntimeError(f"no model could answer ({', '.join(tried)})") from last


# ---- which models this AWS account can reach -----------------------------------------------------

MISSING_HINTS = ("model identifier", "invalid model", "model id", "inference profile", "don't have access",
                 "do not have access", "not authorized", "not available", "not supported in", "not found")


def _unreachable(e: Exception) -> bool:
    """True only when the error says the model itself is missing or not allowed for this account."""
    code = (getattr(e, "response", None) or {}).get("Error", {}).get("Code", "")
    status = getattr(e, "status_code", None)
    text = str(e).lower()
    if code in ("AccessDeniedException", "ResourceNotFoundException") or status in (403, 404):
        return True
    if code == "ValidationException" or status == 400:
        return any(h in text for h in MISSING_HINTS)
    return False


@lru_cache(maxsize=None)
def _probe_clients():
    from anthropic import AnthropicBedrock
    return (AnthropicBedrock(aws_region=c.BEDROCK_REGION, timeout=10, max_retries=0),
            boto3.client("bedrock-runtime", region_name=c.BEDROCK_REGION,
                         config=Config(read_timeout=10, connect_timeout=5, retries={"max_attempts": 1})))


def _probe(model: str) -> bool:
    claude, bedrock = _probe_clients()
    try:
        if is_claude(model):
            claude.messages.create(model=model, max_tokens=256, output_config={"effort": "low"},
                                   messages=[{"role": "user", "content": "Reply OK."}])
        else:
            bedrock.converse(modelId=model, messages=[{"role": "user", "content": [{"text": "Reply OK."}]}],
                             inferenceConfig={"maxTokens": 256})
        return True
    except Exception as e:  # noqa: BLE001
        if _unreachable(e):
            log.info("model %s unreachable: %s", model, e)
            return False
        return True  # slow, throttled or cut short: the model is there


# The Settings screen must answer well inside the API's 15 second limit, so checks get this long at most.
PROBE_BUDGET = 6.0


def availability(refresh: bool = False) -> dict[str, bool]:
    """Which models answer, checked at most every 6 hours. Never fails and never waits long: a model
    whose check is still running, or any problem with the check itself, counts as available."""
    key = {"pk": "APP", "sk": "MODEL_STATUS"}
    try:
        item = c.table().get_item(Key=key).get("Item")
        if item and not refresh and time.time() - float(item.get("checkedAt", 0)) < STATUS_TTL:
            return {k: bool(v) for k, v in item.get("models", {}).items()}
        pool = ThreadPoolExecutor(max_workers=len(MODELS))
        futures = {m: pool.submit(_probe, m) for m in BY_ID}
        wait(futures.values(), timeout=PROBE_BUDGET)
        pool.shutdown(wait=False)
        status = {m: (f.result() if f.done() and not f.exception() else True) for m, f in futures.items()}
        if all(f.done() for f in futures.values()):
            c.table().put_item(Item={**key, "models": status, "checkedAt": int(time.time())})
        return status
    except Exception:  # noqa: BLE001
        log.exception("model check failed")
        return {m: True for m in BY_ID}


def models_for(uid: str) -> dict:
    status = availability()
    return {
        "selected": user_model(uid),
        "default": DEFAULT_MODEL,
        "fallback": FALLBACK_MODEL,
        "models": [{**m, "available": status.get(m["id"], True)} for m in MODELS],
    }
