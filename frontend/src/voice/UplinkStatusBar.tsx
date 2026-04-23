import { useEffect, useRef, useState } from 'react'
import { useLocale } from '../i18n/LocaleContext'

interface UplinkStatusBarProps {
  vadEnabled: boolean
  /** VAD 门控是否打开（仅 vadEnabled 时有意义） */
  gateOpen: boolean
  uplinkAnalyser: AnalyserNode | null
  live: boolean
}

function measureRms(analyser: AnalyserNode): number {
  const bytes = new ArrayBuffer(
    analyser.fftSize * Float32Array.BYTES_PER_ELEMENT,
  )
  const buf = new Float32Array(bytes)
  analyser.getFloatTimeDomainData(buf as Float32Array<ArrayBuffer>)
  let s = 0
  for (let i = 0; i < buf.length; i++) {
    const v = buf[i]!
    s += v * v
  }
  return Math.sqrt(s / buf.length)
}

export function UplinkStatusBar({
  vadEnabled,
  gateOpen,
  uplinkAnalyser,
  live,
}: UplinkStatusBarProps) {
  const { t } = useLocale()
  const [rms, setRms] = useState(0)
  const lastSentRef = useRef(-1)

  const uplinkPassing = !vadEnabled || gateOpen
  const shownRms = live && uplinkAnalyser ? rms : 0

  useEffect(() => {
    if (!live || !uplinkAnalyser) return

    lastSentRef.current = -1

    let alive = true
    let raf = 0
    let lastSampleAt = 0

    const tick = (t: number) => {
      if (!alive) return
      raf = requestAnimationFrame(tick)
      if (t - lastSampleAt < 80) return
      lastSampleAt = t
      const v = measureRms(uplinkAnalyser)
      const rounded = Math.round(v * 10000) / 10000
      if (rounded !== lastSentRef.current) {
        lastSentRef.current = rounded
        setRms(rounded)
      }
    }
    raf = requestAnimationFrame(tick)
    return () => {
      alive = false
      cancelAnimationFrame(raf)
    }
  }, [live, uplinkAnalyser])

  const caption = vadEnabled
    ? gateOpen
      ? t('uplink.open')
      : t('uplink.closed')
    : t('uplink.vadOff')

  return (
    <div className="uplink-status" role="status" aria-live="polite">
      <div className="uplink-status__row">
        <span
          className={`uplink-dot ${uplinkPassing ? 'uplink-dot--on' : 'uplink-dot--off'}`}
          aria-hidden
        />
        <div className="uplink-status__text">
          <strong>
            {uplinkPassing ? t('uplink.up') : t('uplink.hold')}
          </strong>
          <span className="uplink-status__caption">{caption}</span>
        </div>
      </div>
      {live && uplinkAnalyser && (
        <div className="uplink-status__rms">
          {t('uplink.rms')}
          <code>{shownRms.toFixed(4)}</code>
          {vadEnabled && (
            <span className="uplink-status__rms-hint">{t('uplink.rmsHint')}</span>
          )}
        </div>
      )}
    </div>
  )
}
