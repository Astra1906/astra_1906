import { useEffect, useRef, useState } from 'react'
import { Pause, Play } from 'lucide-react'

function clock(value: number) {
  if (!Number.isFinite(value) || value < 0) return ''
  return `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, '0')}`
}

export function AudioPlayer({ encoded, mime = 'audio/wav', label = 'Play audio', language }: { encoded: string; mime?: string; label?: string; language?: string }) {
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const urlRef = useRef<string | null>(null)
  const [playing, setPlaying] = useState(false)
  const [duration, setDuration] = useState(0)
  const [current, setCurrent] = useState(0)
  const progress = duration > 0 ? Math.min(100, current / duration * 100) : 0

  useEffect(() => {
    const binary = atob(encoded)
    const bytes = new Uint8Array(binary.length)
    for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index)
    urlRef.current = URL.createObjectURL(new Blob([bytes], { type: mime }))
    const audio = new Audio(urlRef.current)
    audio.preload = 'metadata'
    audioRef.current = audio
    const metadata = () => setDuration(Number.isFinite(audio.duration) ? audio.duration : 0)
    const update = () => setCurrent(audio.currentTime)
    const ended = () => { setPlaying(false); setCurrent(0) }
    audio.addEventListener('loadedmetadata', metadata)
    audio.addEventListener('durationchange', metadata)
    audio.addEventListener('timeupdate', update)
    audio.addEventListener('ended', ended)
    audio.addEventListener('error', ended)
    return () => {
      audio.pause()
      audio.removeEventListener('loadedmetadata', metadata)
      audio.removeEventListener('durationchange', metadata)
      audio.removeEventListener('timeupdate', update)
      audio.removeEventListener('ended', ended)
      audio.removeEventListener('error', ended)
      URL.revokeObjectURL(urlRef.current || '')
      audioRef.current = null
    }
  }, [encoded, mime])

  async function toggle() {
    const audio = audioRef.current
    if (!audio) return
    if (!audio.paused) { audio.pause(); setPlaying(false); return }
    try { await audio.play(); setPlaying(true) } catch { setPlaying(false) }
  }

  return <div className="dor-audio-player">
    <button type="button" className="dor-audio-toggle" onClick={() => void toggle()} aria-label={playing ? 'Pause audio' : label}>{playing ? <Pause size={17} fill="currentColor" /> : <Play size={17} fill="currentColor" />}</button>
    <div className="dor-audio-track"><div className="dor-audio-meta"><span>{playing ? 'Playing' : label}</span>{language && <small>{language}</small>}</div><div className="dor-audio-wave" role="progressbar" aria-label="Audio playback progress" aria-valuemin={0} aria-valuemax={duration || 0} aria-valuenow={current}><span style={{ width: `${progress}%` }} />{Array.from({ length: 32 }, (_, index) => <i key={index} style={{ height: `${6 + ((index * 13 + 7) % 13)}px` }} />)}</div></div>
    {duration > 0 && <time className="dor-audio-time">{clock(current)} / {clock(duration)}</time>}
  </div>
}
