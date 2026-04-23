/**
 * Mic → Silero VAD (@ricky0123/vad-web) → gain gate → MediaStream for WebRTC uplink.
 * Raw mic also taps an AnalyserNode for waveform UI.
 */

import { AudioNodeVAD, getDefaultRealTimeVADOptions } from '@ricky0123/vad-web'

export interface GatedMicPipeline {
  audioContext: AudioContext
  gatedStream: MediaStream
  rawStream: MediaStream
  /** 麦克风源（门控前） */
  micAnalyser: AnalyserNode
  /** 门控后、进入 WebRTC 前的信号（VAD 关时与 mic 一致；开时仅在开门时有波形） */
  uplinkAnalyser: AnalyserNode
  remoteAnalyser: AnalyserNode
  startVad: () => void
  attachRemoteStream: (stream: MediaStream) => void
  setVadEnabled: (enabled: boolean) => void
  dispose: () => void
}

export interface CreateGatedMicOptions {
  /** When false, gate stays open and VAD is not loaded/started. */
  vadEnabled?: boolean
  onGateOpenChange?: (open: boolean) => void
}

/**
 * Silero segment tuning: longer pauses inside one utterance before `onSpeechEnd`.
 * - redemptionFrames: consecutive “non-speech” frames before end-of-segment (legacy default 8).
 * - negativeSpeechThreshold: lower ⇒ brief dips in prob don’t count toward ending.
 */
const VAD_SEGMENT_REDEMPTION_FRAMES = 26
const VAD_NEGATIVE_SPEECH_THRESHOLD = 0.28

export async function createGatedMicPipeline(
  options: CreateGatedMicOptions = {},
): Promise<GatedMicPipeline> {
  const { vadEnabled = true, onGateOpenChange } = options

  const rawStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  })

  const ctx = new AudioContext()
  const src = ctx.createMediaStreamSource(rawStream)

  const gate = ctx.createGain()
  gate.gain.value = vadEnabled ? 0 : 1

  const dest = ctx.createMediaStreamDestination()
  src.connect(gate)
  const uplinkAnalyser = ctx.createAnalyser()
  uplinkAnalyser.fftSize = 1024
  uplinkAnalyser.smoothingTimeConstant = 0.35
  gate.connect(uplinkAnalyser)
  uplinkAnalyser.connect(dest)

  const micAnalyser = ctx.createAnalyser()
  micAnalyser.fftSize = 1024
  micAnalyser.smoothingTimeConstant = 0.65
  src.connect(micAnalyser)

  const remoteAnalyser = ctx.createAnalyser()
  remoteAnalyser.fftSize = 1024
  remoteAnalyser.smoothingTimeConstant = 0.7

  let gateOpenReported = false
  const reportGate = (open: boolean) => {
    if (open === gateOpenReported) return
    gateOpenReported = open
    onGateOpenChange?.(open)
  }

  let remoteSource: MediaStreamAudioSourceNode | null = null
  const vadEnabledRef = { current: vadEnabled }

  const base = getDefaultRealTimeVADOptions('legacy')
  const vad = await AudioNodeVAD.new(ctx, {
    ...base,
    baseAssetPath:
      'https://cdn.jsdelivr.net/npm/@ricky0123/vad-web@0.0.24/dist/',
    redemptionFrames: VAD_SEGMENT_REDEMPTION_FRAMES,
    negativeSpeechThreshold: VAD_NEGATIVE_SPEECH_THRESHOLD,
    // Do NOT tie gate to every frame’s prob — short dips between words would mute uplink.
    onFrameProcessed: base.onFrameProcessed,
    onSpeechStart: () => {
      if (!vadEnabledRef.current) return
      gate.gain.cancelScheduledValues(ctx.currentTime)
      gate.gain.setTargetAtTime(1.0, ctx.currentTime, 0.04)
      reportGate(true)
    },
    onSpeechEnd: () => {
      if (!vadEnabledRef.current) return
      gate.gain.cancelScheduledValues(ctx.currentTime)
      gate.gain.setTargetAtTime(0, ctx.currentTime, 0.15)
      reportGate(false)
    },
    onVADMisfire: base.onVADMisfire,
    onSpeechRealStart: base.onSpeechRealStart,
  })

  vad.receive(src)

  return {
    audioContext: ctx,
    gatedStream: dest.stream,
    rawStream,
    micAnalyser,
    uplinkAnalyser,
    remoteAnalyser,
    startVad: () => {
      if (vadEnabledRef.current) vad.start()
    },
    attachRemoteStream: (stream: MediaStream) => {
      remoteSource?.disconnect()
      remoteSource = ctx.createMediaStreamSource(stream)
      remoteSource.connect(remoteAnalyser)
    },
    setVadEnabled: (enabled: boolean) => {
      vadEnabledRef.current = enabled
      if (!enabled) {
        vad.pause()
        gate.gain.cancelScheduledValues(ctx.currentTime)
        gate.gain.value = 1
        reportGate(false)
      } else {
        gate.gain.cancelScheduledValues(ctx.currentTime)
        gate.gain.value = 0
        reportGate(false)
        vad.start()
      }
    },
    dispose: () => {
      try {
        vad.pause()
        vad.destroy()
      } catch {
        /* ignore */
      }
      remoteSource?.disconnect()
      remoteSource = null
      rawStream.getTracks().forEach((t) => t.stop())
      void ctx.close()
    },
  }
}
