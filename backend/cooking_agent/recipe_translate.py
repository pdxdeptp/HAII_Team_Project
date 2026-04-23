"""Translate a recipe payload between zh and en via Gemini (same JSON shape)."""

from __future__ import annotations

import json
import logging

from google import genai

from cooking_agent.recipe_ai import (
    _api_key,
    _generate_recipe_json_text,
    _model_id,
    _parse_ai_response_text,
)
from cooking_agent.recipe_schema import RecipePayload

logger = logging.getLogger(__name__)

_LANG = {
    "zh": "Simplified Chinese",
    "en": "English",
}


async def translate_recipe_payload(
    payload: RecipePayload,
    *,
    source_locale: str,
    target_locale: str,
) -> RecipePayload:
    if source_locale == target_locale:
        return payload
    key = _api_key()
    if not key:
        raise RuntimeError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY)")
    src = _LANG.get(source_locale, source_locale)
    tgt = _LANG.get(target_locale, target_locale)
    cur = {
        "recipe_title": payload.recipe_title,
        "ingredients": payload.normalized_ingredients(),
        "steps": payload.steps_detail(),
    }
    sys = (
        f"You translate cooking recipes from {src} to {tgt}. "
        "Keep the same number of steps and the same meaning; preserve duration_min values. "
        "Translate recipe_title, every ingredient line, step labels, and notes. "
        "Return JSON only: recipe_title, ingredients (string array), steps with label, optional duration_min, optional notes."
    )
    user = f"Translate this recipe JSON:\n{json.dumps(cur, ensure_ascii=False)}"
    client = genai.Client(api_key=key)
    model = _model_id()
    text = await _generate_recipe_json_text(client, model, sys, user)
    return _parse_ai_response_text(text)
