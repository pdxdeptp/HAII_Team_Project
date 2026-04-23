import { useCallback, useEffect, useMemo, useState } from 'react'
import type { UiLocale } from '../i18n/types'
import { useLocale } from '../i18n/LocaleContext'
import './RecipeSetup.css'

export type CatalogRecipe = {
  recipe_title: string
  ingredients: string[]
  steps: {
    label: string
    duration_min?: number | null
    notes?: string | null
  }[]
}

type CatalogRow = { filename: string; recipe_title: string }

type RecipeSetupProps = {
  apiBase: string
  locale: UiLocale
  voiceSessionActive: boolean
  onRecipeApplied: (title: string) => void
  catalogReloadToken?: number
  /** Call after catalog-changing actions (e.g. delete) so other panels refresh. */
  onCatalogChanged?: () => void
}

function normBase(b: string) {
  return b.trim().replace(/\/$/, '')
}

export function RecipeSetup({
  apiBase,
  locale,
  voiceSessionActive,
  onRecipeApplied,
  catalogReloadToken = 0,
  onCatalogChanged,
}: RecipeSetupProps) {
  const { t } = useLocale()
  const [rows, setRows] = useState<CatalogRow[]>([])
  const [listErr, setListErr] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<CatalogRow | null>(null)
  const [preview, setPreview] = useState<CatalogRecipe | null>(null)
  const [previewErr, setPreviewErr] = useState<string | null>(null)
  const [loadingPreview, setLoadingPreview] = useState(false)
  const [applyBusy, setApplyBusy] = useState(false)
  const [applyMsg, setApplyMsg] = useState<string | null>(null)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const [serverTemplateTitle, setServerTemplateTitle] = useState<string | null>(
    null,
  )

  const base = useMemo(() => normBase(apiBase), [apiBase])

  const refreshTemplate = useCallback(async () => {
    try {
      const r = await fetch(`${base}/api/cooking/recipe`)
      if (!r.ok) return
      const j = (await r.json()) as { recipe?: { recipe_title?: string } }
      const title = (j.recipe?.recipe_title || '').trim()
      setServerTemplateTitle(title || null)
    } catch {
      /* ignore */
    }
  }, [base])

  const loadCatalog = useCallback(async () => {
    setListErr(null)
    try {
      const r = await fetch(
        `${base}/api/cooking/recipe-catalog?locale=${encodeURIComponent(locale)}`,
      )
      if (!r.ok) {
        setListErr(t('recipeSetup.listErr'))
        return
      }
      const j = (await r.json()) as { items?: CatalogRow[] }
      setRows(Array.isArray(j.items) ? j.items : [])
    } catch (e) {
      setListErr(e instanceof Error ? e.message : String(e))
    }
  }, [base, locale, t])

  useEffect(() => {
    void loadCatalog()
  }, [loadCatalog, catalogReloadToken])

  useEffect(() => {
    void refreshTemplate()
  }, [refreshTemplate])

  const filteredRows = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return rows
    return rows.filter((r) => r.recipe_title.toLowerCase().includes(q))
  }, [rows, query])

  const openPreview = async (row: CatalogRow) => {
    setSelected(row)
    setPreview(null)
    setPreviewErr(null)
    setLoadingPreview(true)
    try {
      const r = await fetch(
        `${base}/api/cooking/catalog-recipe?filename=${encodeURIComponent(row.filename)}&locale=${encodeURIComponent(locale)}`,
      )
      if (!r.ok) {
        setPreviewErr(t('recipeSetup.previewErr', { title: row.recipe_title }))
        return
      }
      const j = (await r.json()) as { recipe: CatalogRecipe }
      setPreview(j.recipe)
    } catch (e) {
      setPreviewErr(e instanceof Error ? e.message : String(e))
    } finally {
      setLoadingPreview(false)
    }
  }

  const deleteSelectedRecipe = async () => {
    if (!selected || voiceSessionActive) return
    if (
      !confirm(
        t('recipeSetup.delConfirm', {
          title: selected.recipe_title,
          fn: selected.filename,
        }),
      )
    )
      return
    setDeleteBusy(true)
    setApplyMsg(null)
    try {
      const r = await fetch(
        `${base}/api/cooking/library/item?filename=${encodeURIComponent(selected.filename)}`,
        { method: 'DELETE' },
      )
      if (!r.ok) {
        setApplyMsg(t('recipeSetup.delFail'))
        return
      }
      setSelected(null)
      setPreview(null)
      setPreviewErr(null)
      void loadCatalog()
      onCatalogChanged?.()
      setApplyMsg(t('recipeSetup.delOk'))
    } catch (e) {
      setApplyMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setDeleteBusy(false)
    }
  }

  const applyRecipe = async () => {
    if (!preview || voiceSessionActive) return
    setApplyBusy(true)
    setApplyMsg(null)
    try {
      const r = await fetch(`${base}/api/cooking/recipe`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(preview),
      })
      if (!r.ok) {
        setApplyMsg(t('recipeSetup.applyFail'))
        return
      }
      setApplyMsg(
        t('recipeSetup.applyOk', { title: preview.recipe_title }),
      )
      onRecipeApplied(preview.recipe_title)
      void refreshTemplate()
    } catch (e) {
      setApplyMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setApplyBusy(false)
    }
  }

  return (
    <section className="recipe-setup" aria-labelledby="recipe-setup-heading">
      <h2 id="recipe-setup-heading">{t('recipeSetup.heading')}</h2>
      <p className="recipe-setup-lead">{t('recipeSetup.lead')}</p>

      <div className="recipe-setup-toolbar">
        <button
          type="button"
          className="rs-btn rs-btn-ghost"
          onClick={() => void loadCatalog()}
          disabled={voiceSessionActive}
        >
          {t('recipeSetup.refresh')}
        </button>
      </div>

      {serverTemplateTitle ? (
        <p className="recipe-setup-template">
          {t('recipeSetup.currentRecipe')}
          <strong>{serverTemplateTitle}</strong>
        </p>
      ) : null}

      {listErr ? <p className="recipe-setup-err">{listErr}</p> : null}

      <div className="recipe-setup-search">
        <label htmlFor="recipe-search">{t('recipeSetup.searchLabel')}</label>
        <input
          id="recipe-search"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t('recipeSetup.searchPh')}
          autoComplete="off"
        />
      </div>

      <div className="recipe-setup-grid">
        {filteredRows.length === 0 && !listErr ? (
          <p className="recipe-setup-empty">{t('recipeSetup.emptyDir')}</p>
        ) : null}
        {filteredRows.map((row) => (
          <button
            key={row.filename}
            type="button"
            className={`recipe-card${selected?.filename === row.filename ? ' recipe-card--active' : ''}`}
            onClick={() => void openPreview(row)}
            disabled={voiceSessionActive}
          >
            <span className="recipe-card-title">{row.recipe_title}</span>
            <span className="recipe-card-hint">{t('recipeSetup.cardHint')}</span>
          </button>
        ))}
      </div>

      <div className="recipe-setup-detail">
        {loadingPreview ? (
          <p className="recipe-setup-muted">{t('recipeSetup.loadingDetail')}</p>
        ) : null}
        {previewErr ? <p className="recipe-setup-err">{previewErr}</p> : null}
        {preview ? (
          <>
            <h3>{preview.recipe_title}</h3>
            {preview.ingredients?.length ? (
              <div className="recipe-detail-block">
                <h4>{t('recipeSetup.ingredients')}</h4>
                <ul>
                  {preview.ingredients.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            <div className="recipe-detail-block">
              <h4>{t('recipeSetup.steps')}</h4>
              <ol className="recipe-steps">
                {preview.steps.map((s, i) => (
                  <li key={`${s.label}-${i}`}>
                    <span className="recipe-step-label">{s.label}</span>
                    {s.duration_min != null ? (
                      <span className="recipe-step-meta">
                        {t('recipeSetup.minApprox', { n: s.duration_min })}
                      </span>
                    ) : null}
                    {s.notes ? (
                      <span className="recipe-step-notes">{s.notes}</span>
                    ) : null}
                  </li>
                ))}
              </ol>
            </div>
            <div className="recipe-setup-actions">
              <button
                type="button"
                className="rs-btn rs-btn-primary"
                onClick={() => void applyRecipe()}
                disabled={voiceSessionActive || applyBusy || deleteBusy}
              >
                {applyBusy ? t('recipeSetup.applying') : t('recipeSetup.apply')}
              </button>
              <button
                type="button"
                className="rs-btn rs-btn-danger"
                onClick={() => void deleteSelectedRecipe()}
                disabled={voiceSessionActive || deleteBusy || applyBusy}
              >
                {deleteBusy ? t('recipeSetup.deleting') : t('recipeSetup.delete')}
              </button>
              {voiceSessionActive ? (
                <span className="recipe-setup-muted">
                  {t('recipeSetup.voiceBlock')}
                </span>
              ) : null}
            </div>
            {applyMsg ? <p className="recipe-setup-ok">{applyMsg}</p> : null}
          </>
        ) : null}
      </div>
    </section>
  )
}
