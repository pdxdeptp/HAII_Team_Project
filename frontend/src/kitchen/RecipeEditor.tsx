import { useLocale } from '../i18n/LocaleContext'
import type { CatalogRecipe, RecipeStepDraft } from './recipeTypes'
import './RecipeEditor.css'

type Props = {
  value: CatalogRecipe
  onChange: (next: CatalogRecipe) => void
  disabled?: boolean
}

export function RecipeEditor({ value, onChange, disabled }: Props) {
  const { t } = useLocale()
  const setTitle = (recipe_title: string) =>
    onChange({ ...value, recipe_title })

  const setIng = (i: number, text: string) => {
    const ingredients = [...value.ingredients]
    ingredients[i] = text
    onChange({ ...value, ingredients })
  }

  const addIng = () =>
    onChange({ ...value, ingredients: [...value.ingredients, ''] })

  const removeIng = (i: number) => {
    const ingredients = value.ingredients.filter((_, j) => j !== i)
    onChange({ ...value, ingredients })
  }

  const setStep = (i: number, patch: Partial<RecipeStepDraft>) => {
    const steps = value.steps.map((s, j) =>
      j === i ? { ...s, ...patch } : s,
    )
    onChange({ ...value, steps })
  }

  const addStep = () =>
    onChange({
      ...value,
      steps: [...value.steps, { label: '', duration_min: null, notes: '' }],
    })

  const removeStep = (i: number) => {
    if (value.steps.length <= 1) return
    const steps = value.steps.filter((_, j) => j !== i)
    onChange({ ...value, steps })
  }

  return (
    <div className={`recipe-editor${disabled ? ' recipe-editor--disabled' : ''}`}>
      <div className="re-field">
        <label htmlFor="re-title">{t('recipeEditor.title')}</label>
        <input
          id="re-title"
          type="text"
          value={value.recipe_title}
          onChange={(e) => setTitle(e.target.value)}
          disabled={disabled}
          placeholder={t('recipeEditor.titlePh')}
        />
      </div>

      <div className="re-field">
        <div className="re-field-head">
          <label>{t('recipeEditor.ingredients')}</label>
          <button
            type="button"
            className="re-mini"
            onClick={addIng}
            disabled={disabled}
          >
            {t('recipeEditor.addIng')}
          </button>
        </div>
        <ul className="re-ing-list">
          {(value.ingredients.length ? value.ingredients : ['']).map((ing, i) => (
            <li key={`ing-${i}`}>
              <input
                type="text"
                value={ing}
                onChange={(e) => setIng(i, e.target.value)}
                disabled={disabled}
                placeholder={t('recipeEditor.ingPh')}
              />
              <button
                type="button"
                className="re-mini re-mini-danger"
                onClick={() => removeIng(i)}
                disabled={disabled || value.ingredients.length <= 1}
                aria-label={t('recipeEditor.delIng')}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      </div>

      <div className="re-field">
        <div className="re-field-head">
          <label>{t('recipeEditor.steps')}</label>
          <button
            type="button"
            className="re-mini"
            onClick={addStep}
            disabled={disabled}
          >
            {t('recipeEditor.addStep')}
          </button>
        </div>
        <ol className="re-steps">
          {value.steps.map((step, i) => (
            <li key={`step-${i}`}>
              <div className="re-step-row">
                <span className="re-step-idx">{i + 1}.</span>
                <input
                  type="text"
                  className="re-step-label"
                  value={step.label}
                  onChange={(e) => setStep(i, { label: e.target.value })}
                  disabled={disabled}
                  placeholder={t('recipeEditor.stepPh')}
                />
                <input
                  type="number"
                  className="re-step-min"
                  min={0}
                  max={600}
                  placeholder={t('recipeEditor.minPh')}
                  value={step.duration_min ?? ''}
                  onChange={(e) =>
                    setStep(i, {
                      duration_min:
                        e.target.value === ''
                          ? null
                          : Math.min(600, Math.max(0, Number(e.target.value))),
                    })
                  }
                  disabled={disabled}
                />
                <button
                  type="button"
                  className="re-mini re-mini-danger"
                  onClick={() => removeStep(i)}
                  disabled={disabled || value.steps.length <= 1}
                  aria-label={t('recipeEditor.delStep')}
                >
                  ×
                </button>
              </div>
              <textarea
                className="re-step-notes"
                value={step.notes}
                onChange={(e) => setStep(i, { notes: e.target.value })}
                disabled={disabled}
                placeholder={t('recipeEditor.notesPh')}
                rows={2}
              />
            </li>
          ))}
        </ol>
      </div>
    </div>
  )
}
