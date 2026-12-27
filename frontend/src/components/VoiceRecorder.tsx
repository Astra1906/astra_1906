import { useEffect, useRef, useState } from 'react'
import { Mic, Square } from 'lucide-react'

type VoiceRecorderProps = {
  onRecorded: (blob: Blob, fileName: string) => void | Promise<void>
  disabled?: boolean
  label?: string
}

const MAX_RECORDING_BYTES = 15 * 1024 * 1024
const RECORDING_TYPES = [
  'audio/webm;codecs=opus',
  'audio/ogg;codecs=opus',
  'audio/mp4',
  'audio/webm',
  'audio/ogg',
]

export function VoiceRecorder({ onRecorded, disabled = false, label = 'Speak your message' }: VoiceRecorderProps) {
  const recorderRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const contextRef = useRef<AudioContext | null>(null)
  const frameRef = useRef<number | null>(null)
  const chunksRef = useRef<BlobPart[]>([])
  const intervalRef = useRef<number | undefined>(undefined)
  const durationRef = useRef(0)
  const [recording, setRecording] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState('')
  const [levels, setLevels] = useState<number[]>(Array(24).fill(0.08))

  function stopMeter(reset = true) {
    if (frameRef.current !== null) cancelAnimationFrame(frameRef.current)
    frameRef.current = null
    const context = contextRef.current
    contextRef.current = null
    if (context && context.state !== 'closed') void context.close()
    if (reset) setLevels(Array(24).fill(0.08))
  }

  useEffect(() => () => {
    window.clearInterval(intervalRef.current)
    recorderRef.current?.state === 'recording' && recorderRef.current.stop()
    streamRef.current?.getTracks().forEach((track) => track.stop())
    stopMeter(false)
  }, [])

  async function start() {
    setError('')
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
        throw new Error('Voice recording is not available in this browser. You can type instead.')
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      streamRef.current = stream
      const AudioContextType = window.AudioContext
      if (AudioContextType) {
        const context = new AudioContextType()
        const analyser = context.createAnalyser()
        analyser.fftSize = 128
        context.createMediaStreamSource(stream).connect(analyser)
        contextRef.current = context
        const samples = new Uint8Array(analyser.frequencyBinCount)
        const readLevel = () => {
          analyser.getByteFrequencyData(samples)
          const next = Array.from({ length: 24 }, (_, index) => {
            const start = Math.floor(index * samples.length / 24)
            const end = Math.max(start + 1, Math.floor((index + 1) * samples.length / 24))
            const average = samples.slice(start, end).reduce((sum, value) => sum + value, 0) / (end - start)
            return Math.max(0.08, Math.min(1, average / 150))
          })
          setLevels(next)
          frameRef.current = requestAnimationFrame(readLevel)
        }
        frameRef.current = requestAnimationFrame(readLevel)
      }
      const supportedType = RECORDING_TYPES.find((mime) => MediaRecorder.isTypeSupported(mime))
      if (!supportedType) {
        stream.getTracks().forEach((track) => track.stop())
        streamRef.current = null
        throw new Error('This browser cannot create an audio format supported by Dor. Please type your message instead.')
      }
      const recorder = new MediaRecorder(stream, { mimeType: supportedType })
      chunksRef.current = []
      recorderRef.current = recorder
      recorder.ondataavailable = (event) => { if (event.data.size) chunksRef.current.push(event.data) }
      recorder.onstop = () => {
        const mime = recorder.mimeType || supportedType
        const blob = new Blob(chunksRef.current, { type: mime })
        chunksRef.current = []
        stream.getTracks().forEach((track) => track.stop())
        streamRef.current = null
        stopMeter()
        if (!blob.size) { setError('No audio was captured. Please try recording again.'); return }
        if (blob.size > MAX_RECORDING_BYTES) { setError('This recording is too large. Please record a shorter message.'); return }
        const baseMime = mime.split(';', 1)[0].trim().toLowerCase()
        const extension = baseMime === 'audio/mp4' ? 'm4a' : baseMime === 'audio/ogg' ? 'ogg' : baseMime === 'audio/webm' ? 'webm' : ''
        if (!extension) { setError('This browser created an unsupported audio format. Please type your message instead.'); return }
        void Promise.resolve(onRecorded(blob, `dor-voice.${extension}`)).catch((cause: unknown) => {
          setError(cause instanceof Error ? cause.message : 'The recording could not be uploaded. Please try again.')
        })
      }
      recorder.onerror = () => setError('The browser could not finish this recording. Please try again.')
      recorder.start()
      setSeconds(0)
      durationRef.current = 0
      setRecording(true)
      intervalRef.current = window.setInterval(() => {
        durationRef.current += 1
        setSeconds(durationRef.current)
        if (durationRef.current >= 30) {
          window.clearInterval(intervalRef.current)
          setRecording(false)
          recorderRef.current?.state === 'recording' && recorderRef.current.stop()
          setError('')
        }
      }, 1000)
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Microphone access was not available. You can type instead.'
      setError(message.includes('Permission') || message.includes('NotAllowed') ? 'Please allow microphone access in your browser settings, or type your message.' : message)
      streamRef.current?.getTracks().forEach((track) => track.stop())
      streamRef.current = null
      stopMeter()
    }
  }

  function stop() {
    window.clearInterval(intervalRef.current)
    setRecording(false)
    recorderRef.current?.stop()
  }

  const time = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`

  return (
    <div className={`voice-recorder ${recording ? 'voice-recorder-live' : ''}`}>
      <div className="voice-waveform" aria-label={recording ? 'Live microphone level' : 'Microphone waveform idle'} role="img">{levels.map((level, index) => <i key={index} style={{ height: `${Math.max(4, Math.round(level * 32))}px` }} />)}</div>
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
