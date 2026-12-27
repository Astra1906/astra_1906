import { useEffect, useRef, useState } from 'react'
import { Pause, Play } from 'lucide-react'

export function AudioPlayer({ encoded, mime = 'audio/wav', label = 'Play audio' }: { encoded: string; mime?: string; label?: string }) {
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const urlRef = useRef<string | null>(null)
  const [playing, setPlaying] = useState(false)

  useEffect(() => () => {
    audioRef.current?.pause()
    if (urlRef.current) URL.revokeObjectURL(urlRef.current)
  }, [])

  async function toggle() {
    const audio = audioRef.current
    if (audio && !audio.paused) {
      audio.pause()
      setPlaying(false)
      return
    }
    if (!audio) {
      const binary = atob(encoded)
      const bytes = new Uint8Array(binary.length)
      for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index)
      urlRef.current = URL.createObjectURL(new Blob([bytes], { type: mime }))
      audioRef.current = new Audio(urlRef.current)
      audioRef.current.onended = () => setPlaying(false)
      audioRef.current.onerror = () => setPlaying(false)
    }
    try {
      await audioRef.current?.play()
      setPlaying(true)
    } catch {
      setPlaying(false)
    }
  }

  return (
    <button className="audio-play" type="button" onClick={() => void toggle()} aria-label={playing ? 'Pause audio' : label}>
      {playing ? <Pause size={17} fill="currentColor" /> : <Play size={17} fill="currentColor" />}
      <span>{playing ? 'Pause' : label}</span>
    </button>
  )
}
