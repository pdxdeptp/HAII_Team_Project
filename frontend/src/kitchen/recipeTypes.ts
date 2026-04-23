export type RecipeStepDraft = {
  label: string
  duration_min: number | null
  notes: string
}

export type CatalogRecipe = {
  recipe_title: string
  ingredients: string[]
  steps: RecipeStepDraft[]
}

export function emptyRecipe(): CatalogRecipe {
  return {
    recipe_title: '',
    ingredients: [],
    steps: [{ label: '', duration_min: null, notes: '' }],
  }
}

/** API returns snake_case steps with optional null notes */
export function normalizeApiRecipe(raw: Record<string, unknown>): CatalogRecipe {
  const title = String(raw.recipe_title ?? '').trim()
  const ingredients = Array.isArray(raw.ingredients)
    ? (raw.ingredients as unknown[]).map((x) => String(x).trim()).filter(Boolean)
    : []
  let steps: RecipeStepDraft[] = []
  if (Array.isArray(raw.steps)) {
    steps = (raw.steps as Record<string, unknown>[]).map((s) => ({
      label: String(s.label ?? '').trim(),
      duration_min:
        s.duration_min === null || s.duration_min === undefined
          ? null
          : Number(s.duration_min),
      notes: s.notes != null ? String(s.notes) : '',
    }))
  } else if (Array.isArray(raw.step_labels)) {
    steps = (raw.step_labels as unknown[]).map((lab) => ({
      label: String(lab ?? '').trim(),
      duration_min: null,
      notes: '',
    }))
  }
  if (steps.length === 0) {
    steps = [{ label: '', duration_min: null, notes: '' }]
  }
  return { recipe_title: title, ingredients, steps }
}

export function toApiPayload(r: CatalogRecipe): Record<string, unknown> {
  const steps = r.steps
    .filter((s) => s.label.trim())
    .map((s) => ({
      label: s.label.trim(),
      duration_min: s.duration_min,
      notes: s.notes.trim() || null,
    }))
  return {
    recipe_title: r.recipe_title.trim(),
    ingredients: r.ingredients.map((x) => x.trim()).filter(Boolean),
    steps,
  }
}
