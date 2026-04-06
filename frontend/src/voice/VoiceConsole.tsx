import { useCallback, useEffect, useRef, useState } from 'react'
import type { UiLocale } from '../i18n/types'
import { useLocale } from '../i18n/LocaleContext'
import { connectFastRtcAudioSession } from '../webrtc/fastrtcClient'
import {
  createGatedMicPipeline,
  type GatedMicPipeline,
} from './gatedMic'
import { UplinkStatusBar } from './UplinkStatusBar'
import { WaveformStrip } from './WaveformStrip'
import './VoiceConsole.css'

export type UiStatus = 'idle' | 'connecting' | 'live' | 'error'

export type VoiceConsoleProps = {
  apiBase: string
  locale: UiLocale
  /** Must apply a recipe from Recipe Setup before starting voice (default true for loose usage). */
  recipeReady?: boolean
  activeRecipeTitle?: string | null
  onUiStatusChange?: (status: UiStatus) => void
}

const COOKING_USER_ID_KEY = 'cooking_user_id'

function getOrCreateCookingUserId(): string {
  try {
    let id = localStorage.getItem(COOKING_USER_ID_KEY)
    if (!id) {
      id = crypto.randomUUID()
      localStorage.setItem(COOKING_USER_ID_KEY, id)
    }
    return id
  } catch {
    return crypto.randomUUID()
  }
}

export function VoiceConsole({
  apiBase,
  locale,
  recipeReady = true,
  activeRecipeTitle,
  onUiStatusChange,
}: VoiceConsoleProps) {
  const { t } = useLocale()
  const [uiStatus, setUiStatus] = useState<UiStatus>('idle')
  const [error, setError] = useState<string | null>(null)
  const [vadEnabled, setVadEnabled] = useState(true)
  /** VAD 门是否打开（仅 vadEnabled 为 true 时有意义；为 false 时不代表未上行） */
  const [vadGateOpen, setVadGateOpen] = useState(false)
  const [aiSpeaking, setAiSpeaking] = useState(false)
  const [audioGraph, setAudioGraph] = useState<{
    mic: AnalyserNode
    uplink: AnalyserNode
    remote: AnalyserNode
  } | null>(null)

  const pcRef = useRef<RTCPeerConnection | null>(null)
  const pipelineRef = useRef<GatedMicPipeline | null>(null)
  const remoteAudioRef = useRef<HTMLAudioElement | null>(null)
  const aiSpeakingRef = useRef(false)

  const stopSession = useCallback(() => {
    pcRef.current?.close()
    pcRef.current = null
    pipelineRef.current?.dispose()
    pipelineRef.current = null
    setAudioGraph(null)
    setVadGateOpen(false)
    aiSpeakingRef.current = false
    setAiSpeaking(false)
    if (remoteAudioRef.current) {
      remoteAudioRef.current.srcObject = null
    }
    setUiStatus('idle')
  }, [])

  useEffect(() => () => stopSession(), [stopSession])

  useEffect(() => {
    onUiStatusChange?.(uiStatus)
  }, [uiStatus, onUiStatusChange])

  useEffect(() => {
    if (uiStatus !== 'live' || !audioGraph) return
    const a = audioGraph.remote
    const buf = new Uint8Array(a.fftSize)
    let alive = true
    let raf = 0
    const tick = () => {
      if (!alive) return
      raf = requestAnimationFrame(tick)
      a.getByteTimeDomainData(buf)
      let s = 0
      for (let i = 0; i < buf.length; i++) {
        const v = (buf[i]! - 128) / 128
        s += v * v
      }
      const rms = Math.sqrt(s / buf.length)
      const next = rms > 0.02
      if (next !== aiSpeakingRef.current) {
        aiSpeakingRef.current = next
        setAiSpeaking(next)
      }
    }
    raf = requestAnimationFrame(tick)
    return () => {
      alive = false
      cancelAnimationFrame(raf)
    }
  }, [uiStatus, audioGraph])

  const startSession = async () => {
    if (pcRef.current || !recipeReady) return
    setError(null)
    setUiStatus('connecting')
    setVadGateOpen(false)
    aiSpeakingRef.current = false
    setAiSpeaking(false)

    try {
      const pipeline = await createGatedMicPipeline({
        vadEnabled,
        onGateOpenChange: setVadGateOpen,
      })
      pipelineRef.current = pipeline
      setAudioGraph({
        mic: pipeline.micAnalyser,
        uplink: pipeline.uplinkAnalyser,
        remote: pipeline.remoteAnalyser,
      })

      await pipeline.audioContext.resume()
      pipeline.startVad()

      const base = apiBase.trim().replace(/\/$/, '')
      const webrtcId = crypto.randomUUID()
      const bindRes = await fetch(`${base}/api/cooking/bind`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          webrtc_id: webrtcId,
          user_id: getOrCreateCookingUserId(),
          ui_locale: locale,
        }),
      })
      if (!bindRes.ok) {
        throw new Error(t('voice.bindFail'))
      }

      const pc = await connectFastRtcAudioSession(pipeline.gatedStream, {
        apiBase: base,
        streamPath: '/voice',
        webrtcId,
        onRemoteStream: (remote) => {
          pipeline.attachRemoteStream(remote)
          const el = remoteAudioRef.current
          if (el) {
            el.srcObject = remote
            void el.play().catch(() => {
              /* autoplay policy */
            })
          }
        },
        onConnectionState: (s) => {
          if (s === 'failed' || s === 'disconnected' || s === 'closed') {
            stopSession()
          }
        },
      })
      pcRef.current = pc
      setUiStatus('live')
    } catch (e) {
      stopSession()
      const msg = e instanceof Error ? e.message : String(e)
      setError(msg)
      setUiStatus('error')
    }
  }

  const onVadToggle = (enabled: boolean) => {
    setVadEnabled(enabled)
    pipelineRef.current?.setVadEnabled(enabled)
    if (enabled) {
      void pipelineRef.current?.audioContext.resume()
      pipelineRef.current?.startVad()
    }
  }

  let orbState = 'idle'
  if (uiStatus === 'error') orbState = 'error'
  else if (uiStatus === 'connecting') orbState = 'connecting'
  else if (uiStatus === 'live') {
    if (vadEnabled && vadGateOpen) orbState = 'user-speaking'
    else if (aiSpeaking) orbState = 'ai-speaking'
    else orbState = 'live'
  }

  const statusText =
    uiStatus === 'idle'
      ? t('voice.statusIdle')
      : uiStatus === 'connecting'
        ? t('voice.statusConn')
        : uiStatus === 'live'
          ? vadEnabled
            ? t('voice.statusLiveVad')
            : t('voice.statusLiveFull')
          : t('voice.statusErr')

  const statusClass =
    uiStatus === 'live'
      ? 'status live'
      : uiStatus === 'error'
        ? 'status err'
        : 'status'

  return (
    <div className="voice-console">
      <h1>{t('voice.heading')}</h1>
      <p className="sub">{t('voice.sub')}</p>
      {activeRecipeTitle ? (
        <p className="voice-recipe-chip" role="status">
          {t('voice.chip')}
          <strong>{activeRecipeTitle}</strong>
        </p>
      ) : null}
      {!recipeReady ? (
        <p className="voice-gate-hint">{t('voice.gate')}</p>
      ) : null}

      <div
        className={`orb orb--${orbState}`}
        aria-hidden={
          orbState !== 'user-speaking' && orbState !== 'ai-speaking'
        }
        {...(orbState === 'user-speaking' || orbState === 'ai-speaking'
          ? {
              role: 'status' as const,
              'aria-live': 'polite' as const,
              'aria-label':
                orbState === 'user-speaking'
                  ? t('voice.ariaUser')
                  : t('voice.ariaAi'),
            }
          : {})}
      />

      <div className={statusClass}>
        {statusText}
        {error ? ` — ${error}` : ''}
      </div>

      {(uiStatus === 'live' || uiStatus === 'connecting') && audioGraph && (
        <>
          <UplinkStatusBar
            vadEnabled={vadEnabled}
            gateOpen={vadGateOpen}
            uplinkAnalyser={audioGraph.uplink}
            live={uiStatus === 'live'}
          />
          <div className="waveforms">
            <span className="wave-label">{t('voice.wfMic')}</span>
            <WaveformStrip
              analyser={audioGraph.mic}
              lineColor="#0369a1"
              fillColor="#e0f2fe"
            />
            <span className="wave-label">{t('voice.wfUplink')}</span>
            <WaveformStrip
              analyser={audioGraph.uplink}
              lineColor="#b45309"
              fillColor="#fff7ed"
            />
            <span className="wave-label">{t('voice.wfRemote')}</span>
            <WaveformStrip
              analyser={audioGraph.remote}
              lineColor="#047857"
              fillColor="#ecfdf5"
            />
          </div>
        </>
      )}

      <div className="row row-inline">
        <label className="checkbox-label">
          <input
            type="checkbox"
            checked={vadEnabled}
            onChange={(e) => onVadToggle(e.target.checked)}
            disabled={uiStatus === 'connecting'}
          />
          {t('voice.vadLabel')}
        </label>
      </div>

      <div className="row">
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => void startSession()}
          disabled={
            uiStatus === 'connecting' || uiStatus === 'live' || !recipeReady
          }
        >
          {t('voice.start')}
        </button>
        <button
          type="button"
          className="btn btn-danger"
          onClick={stopSession}
          disabled={uiStatus === 'idle' || uiStatus === 'connecting'}
        >
          {t('voice.stop')}
        </button>
      </div>

      <audio ref={remoteAudioRef} controls playsInline />

      <p className="hint">{t('voice.hint')}</p>
      <details className="vad-test-hint">
        <summary>{t('voice.vadSummary')}</summary>
        <ol>
          <li>{t('voice.vadLi1')}</li>
          <li>{t('voice.vadLi2')}</li>
          <li>{t('voice.vadLi3')}</li>
        </ol>
      </details>
    </div>
  )
}
