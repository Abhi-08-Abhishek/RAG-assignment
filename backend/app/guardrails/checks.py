import logging
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import yaml
from fastapi import HTTPException

from app.guardrails import detector

os.environ.setdefault("NEMO_GUARDRAILS_NO_USAGE_STATS", "1")
from nemoguardrails import Guardrails, RailsConfig
from nemoguardrails.rails.llm.options import RailStatus, RailType


@lru_cache(maxsize=1)
def policy():
    config = yaml.safe_load(Path(__file__).with_name("config.yml").read_text(encoding="utf-8"))
    return Guardrails(RailsConfig.from_content(config=config), require_iorails=True)


def require_detector():
    try:
        detector.ready()
    except Exception as exc:
        logging.getLogger(__name__).error("Local prompt guard unavailable (%s)", type(exc).__name__)
        raise HTTPException(503, "Safety checks unavailable. Please retry later.") from None


def check(text: str, *, output=False):
    if not text:
        return
    role = "assistant" if output else "user"
    kind = RailType.OUTPUT if output else RailType.INPUT
    normalized = unicodedata.normalize("NFKC", text)
    normalized = re.sub(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", normalized)
    # Overlap covers patterns that straddle a long page's screening boundary.
    for offset in range(0, len(normalized), 1400):
        segment = normalized[offset:offset + 1600]
        try:
            result = policy().check(messages=[{"role": role, "content": segment}], rail_types=[kind])
            blocked = result.status != RailStatus.PASSED or (not output and detector.is_injection(segment))
        except Exception as exc:
            logging.getLogger(__name__).error("Safety check unavailable (%s)", type(exc).__name__)
            raise HTTPException(503, "Safety checks unavailable. Please retry later.") from None
        if blocked:
            if result.rail and result.reason == f"{result.rail} error":
                raise HTTPException(503, "Safety checks unavailable. Please retry later.")
            raise HTTPException(422, "This text was blocked by the safety policy.")
        if offset + 1600 >= len(normalized):
            break
