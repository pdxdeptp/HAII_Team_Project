import { useCallback, useEffect, useState } from 'react'
import type { UiLocale } from '../i18n/types'
import { useLocale } from '../i18n/LocaleContext'
import { RecipeEditor } from './RecipeEditor'
import {
  emptyRecipe,
  normalizeApiRecipe,
  toApiPayload,
  type CatalogRecipe,
} from './recipeTypes'
import './RecipeLibraryPanel.css'

type LibItem = {
  filename: string
  recipe_title: string
  step_count: number
  ingredient_count: number
}

function normBase(b: string) {
  return b.trim().replace(/\/$/, '')
}

type Props = {
  apiBase: string
  locale: UiLocale
  catalogReloadToken?: number
  onLibraryChanged?: () => void
  onAppliedToSession?: (recipeTitle: string) => void
}

export function RecipeLibraryPanel({
  apiBase,
  locale,
  catalogReloadToken = 0,
  onLibraryChanged,
  onAppliedToSession,
}: Props) {
  const { t } = useLocale()
  const base = normBase(apiBase)
  const [tab, setTab] = useState<'ai' | 'library'>('ai')
  const [items, setItems] = useState<LibItem[]>([])
  const [draft, setDraft] = useState<CatalogRecipe>(() => emptyRecipe())
  const [editingFile, setEditingFile] = useState<string | null>(null)
  const [aiPrompt, setAiPrompt] = useState('')
  const [refineText, setRefineText] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(
    null,
  )
  const [applyTemplate, setApplyTemplate] = useState(true)
  const [newFilename, setNewFilename] = useState('')

  const loadList = useCallback(async () => {
    try {
      const r = await fetch(
        `${base}/api/cooking/library?locale=${encodeURIComponent(locale)}`,
      )
      if (!r.ok) return
      const j = (await r.json()) as { items?: LibItem[] }
      setItems(Array.isArray(j.items) ? j.items : [])
    } catch {
      /* ignore */
    }
  }, [base, locale])

  useEffect(() => {
    void loadList()
  }, [loadList, catalogReloadToken])

  const openFile = useCallback(
    async (filename: string) => {
      setBusy(true)
      setMsg(null)
      try {
        const r = await fetch(
          `${base}/api/cooking/library/item?filename=${encodeURIComponent(filename)}&locale=${encodeURIComponent(locale)}`,
        )
        if (!r.ok) {
          setMsg({
            type: 'err',
            text: t('recipeLib.readFail'),
          })
          return
        }
        const j = (await r.json()) as { recipe?: Record<string, unknown> }
        if (j.recipe) {
          setDraft(normalizeApiRecipe(j.recipe))
          setEditingFile(filename)
          setTab('ai')
          setMsg({
            type: 'ok',
            text: t('recipeLib.loaded', { fn: filename }),
          })
        }
      } catch (e) {
        setMsg({
          type: 'err',
          text: e instanceof Error ? e.message : String(e),
        })
      } finally {
        setBusy(false)
      }
    },
    [base, locale, t],
  )

  useEffect(() => {
    if (editingFile) void openFile(editingFile)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reload localized text when UI language toggles
  }, [locale])

  const bump = () => {
    void loadList()
    onLibraryChanged?.()
  }

  const validateDraft = (): string | null => {
    if (!draft.recipe_title.trim()) return t('recipeLib.valTitle')
    const steps = draft.steps.filter((s) => s.label.trim())
    if (steps.length === 0) return t('recipeLib.valSteps')
    return null
  }

  const generateAi = async () => {
    const p = aiPrompt.trim()
    if (!p) {
      setMsg({ type: 'err', text: t('recipeLib.needPrompt') })
      return
    }
    setBusy(true)
    setMsg(null)
    try {
      const r = await fetch(`${base}/api/cooking/library/ai/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: p, locale }),
      })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) {
        setMsg({
          type: 'err',
          text:
            (j as { detail?: string }).detail ||
            t('recipeLib.genFail'),
        })
        return
      }
      const raw = (j as { recipe?: Record<string, unknown> }).recipe
      if (!raw) {
        setMsg({ type: 'err', text: t('recipeLib.noRecipe') })
        return
      }
      setDraft(normalizeApiRecipe(raw))
      setEditingFile(null)
      setMsg({ type: 'ok', text: t('recipeLib.genOk') })
    } catch (e) {
      setMsg({
        type: 'err',
        text: e instanceof Error ? e.message : String(e),
      })
    } finally {
      setBusy(false)
    }
  }

  const refineAi = async () => {
    const ins = refineText.trim()
    if (!ins) {
      setMsg({ type: 'err', text: t('recipeLib.needRefine') })
      return
    }
    const err = validateDraft()
    if (err) {
      setMsg({ type: 'err', text: err })
      return
    }
    setBusy(true)
    setMsg(null)
    try {
      const payload = toApiPayload(draft)
      const r = await fetch(`${base}/api/cooking/library/ai/refine`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ recipe: payload, instruction: ins, locale }),
      })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) {
        setMsg({
          type: 'err',
          text:
            (j as { detail?: string }).detail ||
            t('recipeLib.refineFail'),
        })
        return
      }
      const raw = (j as { recipe?: Record<string, unknown> }).recipe
      if (!raw) {
        setMsg({ type: 'err', text: t('recipeLib.noRecipe') })
        return
      }
      setDraft(normalizeApiRecipe(raw))
      setRefineText('')
      setMsg({ type: 'ok', text: t('recipeLib.refineOk') })
    } catch (e) {
      setMsg({
        type: 'err',
        text: e instanceof Error ? e.message : String(e),
      })
    } finally {
      setBusy(false)
    }
  }

  const saveToLibrary = async (overwrite: boolean) => {
    const err = validateDraft()
    if (err) {
      setMsg({ type: 'err', text: err })
      return
    }
    const payload = toApiPayload(draft)
    setBusy(true)
    setMsg(null)
    try {
      if (overwrite && editingFile) {
        const r = await fetch(
          `${base}/api/cooking/library/item?filename=${encodeURIComponent(editingFile)}&locale=${encodeURIComponent(locale)}`,
          {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          },
        )
        const j = await r.json().catch(() => ({}))
        if (!r.ok) {
          setMsg({
            type: 'err',
            text:
              (j as { detail?: string }).detail ||
              t('recipeLib.saveFail'),
          })
          return
        }
        setMsg({
          type: 'ok',
          text: t('recipeLib.updated', { fn: editingFile }),
        })
        if (applyTemplate) {
          await fetch(`${base}/api/cooking/recipe`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          })
          onAppliedToSession?.(String(payload.recipe_title))
        }
      } else {
        const body: Record<string, unknown> = {
          recipe: payload,
          apply_session_template: applyTemplate,
          locale,
        }
        const fn = newFilename.trim()
        if (fn) body.filename = fn.endsWith('.json') ? fn : `${fn}.json`
        const r = await fetch(`${base}/api/cooking/library`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        })
        const j = await r.json().catch(() => ({}))
        if (!r.ok) {
          setMsg({
            type: 'err',
            text:
              (j as { detail?: string }).detail ||
              t('recipeLib.saveFail'),
          })
          return
        }
        const saved = (j as { filename?: string }).filename
        if (saved) setEditingFile(saved)
        const suffix = saved ? ` (${saved})` : ''
        setMsg({
          type: 'ok',
          text: t('recipeLib.saved', { suffix }),
        })
        if (applyTemplate) {
          onAppliedToSession?.(String(payload.recipe_title))
        }
      }
      bump()
    } catch (e) {
      setMsg({
        type: 'err',
        text: e instanceof Error ? e.message : String(e),
      })
    } finally {
      setBusy(false)
    }
  }

  const removeFile = async (filename: string) => {
    if (!confirm(t('recipeLib.delConfirm', { fn: filename }))) return
    setBusy(true)
    try {
      const r = await fetch(
        `${base}/api/cooking/library/item?filename=${encodeURIComponent(filename)}`,
        { method: 'DELETE' },
      )
      if (!r.ok) {
        setMsg({
          type: 'err',
          text: t('recipeLib.delFail'),
        })
        return
      }
      if (editingFile === filename) {
        setDraft(emptyRecipe())
        setEditingFile(null)
      }
      bump()
      setMsg({ type: 'ok', text: t('recipeLib.delOk') })
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="recipe-lib" aria-labelledby="recipe-lib-h">
      <h2 id="recipe-lib-h">{t('recipeLib.heading')}</h2>
      <p className="recipe-lib-lead">{t('recipeLib.lead')}</p>

      <div className="recipe-lib-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'ai'}
          className={tab === 'ai' ? 'active' : ''}
          onClick={() => setTab('ai')}
        >
          {t('recipeLib.tabEdit')}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'library'}
          className={tab === 'library' ? 'active' : ''}
          onClick={() => setTab('library')}
        >
          {t('recipeLib.tabList')}
        </button>
      </div>

      {msg ? (
        <p className={`recipe-lib-msg recipe-lib-msg--${msg.type}`}>
          {msg.text}
        </p>
      ) : null}

      {tab === 'ai' ? (
        <div className="recipe-lib-panel">
          <div className="recipe-lib-ai-block">
            <label htmlFor="ai-prompt">{t('recipeLib.aiLabel')}</label>
            <textarea
              id="ai-prompt"
              rows={3}
              value={aiPrompt}
              onChange={(e) => setAiPrompt(e.target.value)}
              disabled={busy}
              placeholder={t('recipeLib.aiPh')}
            />
            <button
              type="button"
              className="rl-btn rl-btn-primary"
              onClick={() => void generateAi()}
              disabled={busy}
            >
              {busy ? t('recipeLib.genBusy') : t('recipeLib.gen')}
            </button>
          </div>

          <div className="recipe-lib-ai-block">
            <label htmlFor="refine-prompt">{t('recipeLib.refineLabel')}</label>
            <textarea
              id="refine-prompt"
              rows={2}
              value={refineText}
              onChange={(e) => setRefineText(e.target.value)}
              disabled={busy}
              placeholder={t('recipeLib.refinePh')}
            />
            <button
              type="button"
              className="rl-btn rl-btn-secondary"
              onClick={() => void refineAi()}
              disabled={busy}
            >
              {t('recipeLib.refineBtn')}
            </button>
          </div>

          <div className="recipe-lib-toolbar">
            <label className="rl-check">
              <input
                type="checkbox"
                checked={applyTemplate}
                onChange={(e) => setApplyTemplate(e.target.checked)}
                disabled={busy}
              />
              {t('recipeLib.applyTpl')}
            </label>
            {editingFile ? (
              <span className="rl-editing">
                {t('recipeLib.editing')}
                <code>{editingFile}</code>
              </span>
            ) : (
              <div className="rl-filename-row">
                <label htmlFor="new-fn">{t('recipeLib.fnLabel')}</label>
                <input
                  id="new-fn"
                  type="text"
                  value={newFilename}
                  onChange={(e) => setNewFilename(e.target.value)}
                  disabled={busy}
                  placeholder={t('recipeLib.fnPh')}
                />
              </div>
            )}
          </div>

          <div className="recipe-lib-actions">
            <button
              type="button"
              className="rl-btn rl-btn-ghost"
              onClick={() => {
                setDraft(emptyRecipe())
                setEditingFile(null)
                setMsg(null)
              }}
              disabled={busy}
            >
              {t('recipeLib.clear')}
            </button>
            {editingFile ? (
              <button
                type="button"
                className="rl-btn rl-btn-danger"
                onClick={() => void removeFile(editingFile)}
                disabled={busy}
              >
                {t('recipeLib.deleteSaved')}
              </button>
            ) : null}
            {editingFile ? (
              <button
                type="button"
                className="rl-btn rl-btn-primary"
                onClick={() => void saveToLibrary(true)}
                disabled={busy}
              >
                {t('recipeLib.saveOverwrite')}
              </button>
            ) : (
              <button
                type="button"
                className="rl-btn rl-btn-primary"
                onClick={() => void saveToLibrary(false)}
                disabled={busy}
              >
                {t('recipeLib.saveNew')}
              </button>
            )}
          </div>

          <h3 className="recipe-lib-subh">{t('recipeLib.draft')}</h3>
          <RecipeEditor value={draft} onChange={setDraft} disabled={busy} />
        </div>
      ) : (
        <div className="recipe-lib-panel">
          <p className="recipe-lib-muted">{t('recipeLib.listHint')}</p>
          <ul className="recipe-lib-list">
            {items.length === 0 ? (
              <li className="recipe-lib-empty">{t('recipeLib.listEmpty')}</li>
            ) : null}
            {items.map((it) => (
              <li key={it.filename} className="recipe-lib-row">
                <button
                  type="button"
                  className="recipe-lib-open"
                  onClick={() => void openFile(it.filename)}
                  disabled={busy}
                >
                  <strong>{it.recipe_title}</strong>
                  <span className="recipe-lib-meta">
                    {t('recipeLib.meta', {
                      fn: it.filename,
                      steps: it.step_count,
                      ings: it.ingredient_count,
                    })}
                  </span>
                </button>
                <button
                  type="button"
                  className="rl-btn rl-btn-danger rl-btn-small"
                  onClick={() => void removeFile(it.filename)}
                  disabled={busy}
                >
                  {t('recipeLib.delete')}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
