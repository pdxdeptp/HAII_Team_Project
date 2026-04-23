import { useEffect, useRef } from 'react'

interface WaveformStripProps {
  analyser: AnalyserNode | null
  lineColor?: string
  fillColor?: string
  height?: number
  className?: string
}

export function WaveformStrip({
  analyser,
  lineColor = '#0f172a',
  fillColor = '#f1f5f9',
  height = 44,
  className,
}: WaveformStripProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const bufRef = useRef<Float32Array | null>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || !analyser) return

    const dpr = Math.min(2, window.devicePixelRatio || 1)
    let alive = true

    const resize = () => {
      const w = canvas.offsetWidth
      if (w < 1) return
      canvas.width = Math.floor(w * dpr)
      canvas.height = Math.floor(height * dpr)
    }
    resize()
    const ro = new ResizeObserver(resize)
    ro.observe(canvas)

    if (!bufRef.current || bufRef.current.length !== analyser.fftSize) {
      const bytes = new ArrayBuffer(analyser.fftSize * Float32Array.BYTES_PER_ELEMENT)
      bufRef.current = new Float32Array(bytes)
    }

    const ctx = canvas.getContext('2d')
    if (!ctx) return () => ro.disconnect()

    const tick = () => {
      if (!alive) return
      requestAnimationFrame(tick)
      const buf = bufRef.current!
      analyser.getFloatTimeDomainData(
        buf as Float32Array<ArrayBuffer>,
      )
      const w = canvas.width
      const h = canvas.height
      ctx.fillStyle = fillColor
      ctx.fillRect(0, 0, w, h)
      ctx.lineWidth = Math.max(1, dpr)
      ctx.strokeStyle = lineColor
      ctx.beginPath()
      const step = w / (buf.length - 1)
      const mid = h / 2
      for (let i = 0; i < buf.length; i++) {
        const v = buf[i]!
        const y = mid + v * mid * 0.9
        if (i === 0) ctx.moveTo(0, y)
        else ctx.lineTo(i * step, y)
      }
      ctx.stroke()
    }
    requestAnimationFrame(tick)

    return () => {
      alive = false
      ro.disconnect()
    }
  }, [analyser, height, lineColor, fillColor])

  return (
    <canvas
      ref={canvasRef}
      className={className}
      style={{ display: 'block', width: '100%', height }}
      aria-hidden
    />
  )
}
