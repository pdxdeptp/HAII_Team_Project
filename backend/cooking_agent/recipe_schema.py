"""Validated recipe payload for API / JSON files."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator


class RecipeStep(BaseModel):
    label: str = Field(..., min_length=1, max_length=500)
    duration_min: int | None = Field(
        default=None,
        ge=0,
        le=600,
        description="Optional minutes for this step (hints / tool answers only)",
    )
    notes: str | None = Field(default=None, max_length=2000)


class RecipePayload(BaseModel):
    recipe_title: str = Field(..., min_length=1, max_length=200)
    step_labels: list[str] | None = None
    steps: list[RecipeStep] | None = None
    ingredients: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _exclusive_step_source(self) -> RecipePayload:
        has_labels = bool(
            self.step_labels and any(str(x).strip() for x in self.step_labels)
        )
        has_steps = bool(self.steps)
        if not has_labels and not has_steps:
            raise ValueError("Provide non-empty step_labels or steps")
        if has_labels and has_steps:
            raise ValueError("Use either step_labels or steps, not both")
        return self

    def steps_detail(self) -> list[dict[str, Any]]:
        if self.steps:
            out: list[dict[str, Any]] = []
            for s in self.steps:
                lab = s.label.strip()
                if not lab:
                    continue
                note = (s.notes or "").strip() or None
                out.append(
                    {
                        "label": lab,
                        "duration_min": s.duration_min,
                        "notes": note,
                    }
                )
            if not out:
                raise ValueError("steps must contain at least one non-empty label")
            return out
        labels = [str(x).strip() for x in (self.step_labels or []) if str(x).strip()]
        if not labels:
            raise ValueError("step_labels must contain at least one non-empty step")
        return [
            {"label": L, "duration_min": None, "notes": None} for L in labels
        ]

    def normalized_ingredients(self) -> list[str]:
        return [str(x).strip() for x in self.ingredients if str(x).strip()]
