"""Gemini structured JSON: generate or refine recipes for the user library."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from google import genai
from google.genai import types
from google.genai.errors import ClientError
from pydantic import BaseModel, Field

from cooking_agent.recipe_schema import RecipePayload, RecipeStep

logger = logging.getLogger(__name__)

DEFAULT_RECIPE_AI_MODEL = "gemini-2.5-flash"


class RecipeAiStep(BaseModel):
    label: str = Field(min_length=1, max_length=500)
    duration_min: int | None = Field(default=None, ge=0, le=600)
    notes: str | None = Field(default=None, max_length=2000)


class RecipeAiOutput(BaseModel):
    recipe_title: str = Field(min_length=1, max_length=200)
    ingredients: list[str] = Field(default_factory=list)
    steps: list[RecipeAiStep] = Field(min_length=1, max_length=96)


def _model_id() -> str:
    return (
        os.environ.get("COOKING_RECIPE_AI_MODEL", "").strip()
        or os.environ.get("COOKING_INTENT_MODEL", "").strip()
        or DEFAULT_RECIPE_AI_MODEL
    )


def _api_key() -> str | None:
    v = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    return (v or "").strip() or None


def ai_output_to_payload(out: RecipeAiOutput) -> RecipePayload:
    steps: list[RecipeStep] = []
    for s in out.steps:
        lab = s.label.strip()
        if not lab:
            continue
        note = (s.notes or "").strip() or None
        steps.append(
            RecipeStep(label=lab, duration_min=s.duration_min, notes=note),
        )
    if not steps:
        raise ValueError("model returned no valid steps")
    return RecipePayload(
        recipe_title=out.recipe_title.strip(),
        ingredients=[x.strip() for x in out.ingredients if str(x).strip()],
        steps=steps,
    )


def _strip_json_fences(raw: str) -> str:
    t = (raw or "").strip()
    if not t.startswith("```"):
        return t
    lines = t.split("\n")
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _parse_ai_response_text(raw: str) -> RecipePayload:
    data = json.loads(_strip_json_fences(raw))
    out = RecipeAiOutput.model_validate(data)
    return ai_output_to_payload(out)


async def _generate_recipe_json_text(
    client: genai.Client,
    model: str,
    sys: str,
    user: str,
) -> str:
    """
    Some models (e.g. gemini-3-flash-preview) reject ``response_json_schema`` with 400;
    fall back to JSON mime only, then plain text + parse.
    """
    schema_cfg = types.GenerateContentConfig(
        system_instruction=sys,
        response_mime_type="application/json",
        response_json_schema=RecipeAiOutput.model_json_schema(),
    )
    json_only_cfg = types.GenerateContentConfig(
        system_instruction=sys,
        response_mime_type="application/json",
    )
    plain_sys = (
        sys
        + " Output one JSON object only: recipe_title, ingredients (string array), "
        "steps (array of {label, optional duration_min, optional notes}). "
        "No markdown code fences."
    )
    plain_cfg = types.GenerateContentConfig(system_instruction=plain_sys)
    configs = (schema_cfg, json_only_cfg, plain_cfg)
    last_err: BaseException | None = None
    for i, cfg in enumerate(configs):
        try:
            resp = await client.aio.models.generate_content(
                model=model,
                contents=user,
                config=cfg,
            )
            text = (resp.text or "").strip()
            if text:
                return text
            last_err = RuntimeError("Empty model response")
        except ClientError as e:
            last_err = e
            if e.code == 400 and i < len(configs) - 1:
                logger.warning(
                    "recipe_ai: generate_content 400 on mode %s; retrying without stricter JSON config: %s",
                    i,
                    e.message or e,
                )
                continue
            raise
        except Exception as e:
            last_err = e
            if i < len(configs) - 1:
                logger.warning("recipe_ai: attempt %s failed: %s", i, e)
                continue
            raise
    if last_err is not None:
        raise last_err
    raise RuntimeError("Empty model response")


def _output_language_clause(output_locale: str) -> str:
    loc = (output_locale or "zh").strip().lower()
    if loc == "en":
        return (
            "Write the entire recipe in **English** (title, ingredients, step labels, notes). "
            "The user may still describe the dish in another language in their prompt."
        )
    return (
        "Write the entire recipe in **Simplified Chinese** (title, ingredients, step labels, notes). "
        "The user may still describe the dish in another language in their prompt."
    )


async def generate_recipe_from_prompt(
    user_prompt: str,
    *,
    output_locale: str = "zh",
) -> RecipePayload:
    key = _api_key()
    if not key:
        raise RuntimeError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY)")
    client = genai.Client(api_key=key)
    model = _model_id()
    sys = (
        "You are an expert home-cooking recipe author. "
        "Produce clear, ordered steps suitable for voice guidance. "
        "Ingredients: simple pantry lines. "
        f"{_output_language_clause(output_locale)} "
        "Respond with JSON only matching the schema—no markdown fences."
    )
    user = (
        f"User request (any language):\n{user_prompt.strip()}\n\n"
        "Return recipe_title, ingredients (array of strings), and steps. "
        "Each step needs label; duration_min (minutes) and notes are optional."
    )
    text = await _generate_recipe_json_text(client, model, sys, user)
    return _parse_ai_response_text(text)


async def refine_recipe_payload(
    current: dict[str, Any],
    instruction: str,
    *,
    output_locale: str = "zh",
) -> RecipePayload:
    key = _api_key()
    if not key:
        raise RuntimeError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY)")
    client = genai.Client(api_key=key)
    model = _model_id()
    sys = (
        "You edit cooking recipes. Apply the user's request to the JSON recipe. "
        "Return the complete updated recipe in JSON (same schema)—never omit steps. "
        f"{_output_language_clause(output_locale)}"
    )
    user = (
        "Current recipe:\n"
        f"{json.dumps(current, ensure_ascii=False)}\n\n"
        f"Change request:\n{instruction.strip()}\n\n"
        "Return full recipe_title, ingredients, steps."
    )
    text = await _generate_recipe_json_text(client, model, sys, user)
    return _parse_ai_response_text(text)
