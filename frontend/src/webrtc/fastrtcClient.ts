/**
 * FastRTC HTTP signaling (matches backend Stream.mount path + Body schema).
 */

export interface OfferResponse {
  sdp: string
  type: RTCSdpType
  status?: string
  meta?: { error?: string }
}

function normalizeApiBase(apiBase: string): string {
  return apiBase.replace(/\/$/, '')
}

function waitIceGatheringComplete(
  pc: RTCPeerConnection,
  signal: AbortSignal | undefined,
  timeoutMs: number,
): Promise<void> {
  if (pc.iceGatheringState === 'complete') {
    return Promise.resolve()
  }
  return new Promise((resolve, reject) => {
    const onAbort = () => reject(new DOMException('aborted', 'AbortError'))
    signal?.addEventListener('abort', onAbort)

    const finish = () => {
      pc.removeEventListener('icegatheringstatechange', onIce)
      clearTimeout(timer)
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }

    const onIce = () => {
      if (pc.iceGatheringState === 'complete') {
        finish()
      }
    }

    pc.addEventListener('icegatheringstatechange', onIce)
    const timer = window.setTimeout(() => {
      if (pc.iceGatheringState !== 'complete') {
        console.warn(
          '[FastRTC] ICE gathering still',
          pc.iceGatheringState,
          'after',
          timeoutMs,
          'ms — proceeding with current SDP',
        )
      }
      finish()
    }, timeoutMs)
  })
}

export interface ConnectFastRtcAudioOptions {
  /** e.g. http://127.0.0.1:8000 (no trailing slash) */
  apiBase: string
  /** Mount path on FastAPI, default "/voice" */
  streamPath?: string
  webrtcId?: string
  onRemoteStream?: (stream: MediaStream) => void
  onConnectionState?: (state: RTCPeerConnectionState) => void
  signal?: AbortSignal
  /** Max wait for ICE gathering before POSTing offer */
  iceGatherTimeoutMs?: number
}

/**
 * Creates a PC with mic uplink, POSTs offer to FastRTC, sets remote answer.
 * Caller owns closing the returned PC and stopping localStream tracks.
 */
export async function connectFastRtcAudioSession(
  localStream: MediaStream,
  options: ConnectFastRtcAudioOptions,
): Promise<RTCPeerConnection> {
  const {
    apiBase,
    streamPath = '/voice',
    webrtcId = crypto.randomUUID(),
    onRemoteStream,
    onConnectionState,
    signal,
    iceGatherTimeoutMs = 5000,
  } = options

  const offerUrl = `${normalizeApiBase(apiBase)}${streamPath.replace(/\/$/, '')}/webrtc/offer`

  const pc = new RTCPeerConnection({
    iceServers: [{ urls: 'stun:stun.l.google.com:19302' }],
  })

  pc.createDataChannel('sync')

  for (const t of localStream.getTracks()) {
    pc.addTrack(t, localStream)
  }

  pc.ontrack = (ev) => {
    const [first] = ev.streams
    if (first && onRemoteStream) {
      onRemoteStream(first)
    }
  }

  pc.onconnectionstatechange = () => {
    onConnectionState?.(pc.connectionState)
  }

  const offer = await pc.createOffer()
  await pc.setLocalDescription(offer)
  await waitIceGatheringComplete(pc, signal, iceGatherTimeoutMs)

  const body = {
    sdp: pc.localDescription?.sdp ?? '',
    type: pc.localDescription?.type ?? 'offer',
    webrtc_id: webrtcId,
  }

  const res = await fetch(offerUrl, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })

  if (!res.ok) {
    const text = await res.text()
    throw new Error(`Signaling HTTP ${res.status}: ${text.slice(0, 200)}`)
  }

  const ans = (await res.json()) as OfferResponse
  if (ans.status === 'failed') {
    throw new Error(ans.meta?.error ?? 'signaling failed')
  }
  if (!ans.sdp || !ans.type) {
    throw new Error('Invalid answer payload from server')
  }

  await pc.setRemoteDescription({ type: ans.type, sdp: ans.sdp })
  return pc
}

export { normalizeApiBase }
