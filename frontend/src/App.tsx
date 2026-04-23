import { useEffect, useState } from 'react'
import { useLocale } from './i18n/LocaleContext'
import { RecipeLibraryPanel } from './kitchen/RecipeLibraryPanel'
import { RecipeSetup } from './kitchen/RecipeSetup'
import { VoiceConsole } from './voice/VoiceConsole'
import './App.css'

const defaultApiBase =
  import.meta.env.VITE_API_BASE ?? 'http://127.0.0.1:8000'

function App() {
  const { locale, setLocale, t } = useLocale()
  const [apiBase] = useState(defaultApiBase)
  const [voiceLive, setVoiceLive] = useState(false)
  const [recipeReady, setRecipeReady] = useState(false)
  const [activeRecipe, setActiveRecipe] = useState<string | null>(null)
  const [libraryReloadTok, setLibraryReloadTok] = useState(0)

  useEffect(() => {
    let alive = true
    const b = apiBase.trim().replace(/\/$/, '')
    ;(async () => {
      try {
        const r = await fetch(`${b}/api/cooking/recipe`)
        if (!r.ok || !alive) return
        const j = (await r.json()) as { recipe?: { recipe_title?: string } }
        const title = (j.recipe?.recipe_title || '').trim()
        if (title) {
          setActiveRecipe(title)
          setRecipeReady(true)
        }
      } catch {
        /* offline / CORS */
      }
    })()
    return () => {
      alive = false
    }
  }, [apiBase])

  return (
    <main className="app-kitchen">
      <div className="app-kitchen-topbar">
        <button
          type="button"
          className="app-lang-btn"
          aria-label={t('app.langAria')}
          onClick={() => setLocale(locale === 'zh' ? 'en' : 'zh')}
        >
          {locale === 'zh' ? t('app.langEn') : t('app.langZh')}
        </button>
      </div>

      <header className="app-kitchen-header">
        <p className="app-kitchen-eyebrow">{t('app.eyebrow')}</p>
        <h1 className="app-kitchen-title">{t('app.title')}</h1>
        <p className="app-kitchen-tagline">{t('app.tagline')}</p>
      </header>

      <div className="app-kitchen-main">
        <div className="app-kitchen-columns">
          <div className="app-surface">
            <RecipeLibraryPanel
              apiBase={apiBase}
              locale={locale}
              catalogReloadToken={libraryReloadTok}
              onLibraryChanged={() => setLibraryReloadTok((x) => x + 1)}
              onAppliedToSession={(title) => {
                setActiveRecipe(title)
                setRecipeReady(true)
              }}
            />
          </div>
          <div className="app-surface">
            <RecipeSetup
              apiBase={apiBase}
              locale={locale}
              voiceSessionActive={voiceLive}
              catalogReloadToken={libraryReloadTok}
              onCatalogChanged={() => setLibraryReloadTok((x) => x + 1)}
              onRecipeApplied={(title) => {
                setActiveRecipe(title)
                setRecipeReady(true)
              }}
            />
          </div>
          <div className="app-surface app-surface--voice">
            <VoiceConsole
              apiBase={apiBase}
              locale={locale}
              recipeReady={recipeReady}
              activeRecipeTitle={activeRecipe}
              onUiStatusChange={(s) => setVoiceLive(s === 'live')}
            />
          </div>
        </div>
      </div>
    </main>
  )
}

export default App
