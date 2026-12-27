export function ThreadLogo({ className = '', title = 'Dor thread mark' }: { className?: string; title?: string }) {
  return (
    <svg className={`thread-logo ${className}`} viewBox="0 0 48 48" role="img" aria-label={title} fill="none">
      <path d="M4 25.5C9.8 10.4 19.1 8 23 19.3c3.3 9.6-2.4 17.5-8.7 16.2C8.1 34.2 7.6 27 12.5 22.2c5.2-5.2 14.7-5.8 20.1-.6 5.3 5.1 3.7 12.7-2.1 13.7-5.9 1-10.4-5.2-7.7-12.7C27.1 11 38.1 10.2 44 24" stroke="currentColor" strokeWidth="2.35" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="44" cy="24" r="1.8" fill="currentColor" />
    </svg>
  )
}
