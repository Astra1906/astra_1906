import { useEffect, useRef, useState } from 'react'
import { Mic, Square } from 'lucide-react'

type VoiceRecorderProps = {
  onRecorded: (blob: Blob, fileName: string) => void | Promise<void>
  disabled?: boolean
  label?: string
}

export function VoiceRecorder({ onRecorded, disabled = false, label = 'Speak your message' }: VoiceRecorderProps) {
  const recorderRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const chunksRef = useRef<BlobPart[]>([])
  const intervalRef = useRef<number | undefined>(undefined)
  const [recording, setRecording] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState('')

  useEffect(() => () => {
    window.clearInterval(intervalRef.current)
    recorderRef.current?.state === 'recording' && recorderRef.current.stop()
    streamRef.current?.getTracks().forEach((track) => track.stop())
  }, [])

  async function start() {
    setError('')
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
        throw new Error('Voice recording is not available in this browser. You can type instead.')
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      streamRef.current = stream
      const supportedMime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4'].find((type) => MediaRecorder.isTypeSupported(type))
      const recorder = supportedMime ? new MediaRecorder(stream, { mimeType: supportedMime }) : new MediaRecorder(stream)
      chunksRef.current = []
      recorderRef.current = recorder
      recorder.ondataavailable = (event) => { if (event.data.size) chunksRef.current.push(event.data) }
      recorder.onstop = () => {
        const mime = recorder.mimeType || 'audio/webm'
        const blob = new Blob(chunksRef.current, { type: mime })
        chunksRef.current = []
        stream.getTracks().forEach((track) => track.stop())
        streamRef.current = null
        if (blob.size) {
          const extension = mime.includes('mp4') ? 'm4a' : 'webm'
          void onRecorded(blob, `gharconnect-voice.${extension}`)
        }
      }
      recorder.start()
      setSeconds(0)
      setRecording(true)
      intervalRef.current = window.setInterval(() => setSeconds((current) => current + 1), 1000)
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Microphone access was not available. You can type instead.'
      setError(message.includes('Permission') || message.includes('NotAllowed') ? 'Please allow microphone access in your browser settings, or type your message.' : message)
      streamRef.current?.getTracks().forEach((track) => track.stop())
      streamRef.current = null
    }
  }

  function stop() {
    window.clearInterval(intervalRef.current)
    setRecording(false)
    recorderRef.current?.stop()
  }

  const time = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`

  return (
    <div className="voice-recorder">
      <button
        className={`record-button ${recording ? 'is-recording' : ''}`}
        type="button"
        onClick={recording ? stop : () => void start()}
        disabled={disabled}
        aria-label={recording ? 'Stop recording' : label}
        title={recording ? 'Stop recording' : label}
      >
        {recording ? <Square size={17} fill="currentColor" /> : <Mic size={19} />}
      </button>
      <span className="record-copy" aria-live="polite">
        {recording ? <><span className="recording-dot" /> Recording · {time}</> : label}
      </span>
      {error && <p className="field-error">{error}</p>}
    </div>
  )
}
