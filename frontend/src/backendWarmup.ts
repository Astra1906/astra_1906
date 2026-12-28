export type HealthFailure = { status?: number; message?: string }
export type WarmupPhase = 'waking' | 'connecting'

export class BackendHealthUnavailable extends Error {
  constructor(readonly failure: HealthFailure) {
    super(failure.status ? `Dor's health endpoint returned HTTP ${failure.status}.` : failure.message || 'Dor could not be reached.')
    this.name = 'BackendHealthUnavailable'
  }
}

export class BackendWarmupTimedOut extends Error {
  constructor(readonly lastFailure: HealthFailure | undefined) {
    super('Dor did not become available within 120 seconds.')
    this.name = 'BackendWarmupTimedOut'
  }
}

export function isTemporaryHealthFailure(error: unknown): boolean {
  const status = typeof error === 'object' && error !== null && 'status' in error
    ? Number((error as HealthFailure).status)
    : undefined
  return status === undefined || status === 0 || status === 408 || status === 502 || status === 503 || status === 504
}

export async function waitForBackendReady(options: {
  check: (timeoutMs: number) => Promise<void>
  maxWaitMs?: number
  initialDelayMs?: number
  maxDelayMs?: number
  now?: () => number
  sleep?: (milliseconds: number) => Promise<void>
  onTemporaryFailure?: (phase: WarmupPhase, error: unknown) => void
}): Promise<void> {
  const maxWaitMs = options.maxWaitMs ?? 120_000
  const initialDelayMs = options.initialDelayMs ?? 1_000
  const maxDelayMs = options.maxDelayMs ?? 10_000
  const now = options.now ?? Date.now
  const sleep = options.sleep ?? ((milliseconds) => new Promise<void>((resolve) => window.setTimeout(resolve, milliseconds)))
  const startedAt = now()
  let delay = initialDelayMs
  let lastFailure: HealthFailure | undefined

  while (true) {
    const remaining = maxWaitMs - (now() - startedAt)
    if (remaining <= 0) throw new BackendWarmupTimedOut(lastFailure)
    try {
      await options.check(Math.min(10_000, remaining))
      return
    } catch (error) {
      if (!isTemporaryHealthFailure(error)) {
        const failure = error as HealthFailure
        throw new BackendHealthUnavailable({ status: failure.status, message: failure.message })
      }
      const failure = typeof error === 'object' && error !== null ? error as HealthFailure : { message: String(error) }
      lastFailure = { status: failure.status, message: failure.message }
      const phase: WarmupPhase = [502, 503, 504].includes(Number(failure.status)) ? 'waking' : 'connecting'
      options.onTemporaryFailure?.(phase, error)
      const timeLeft = maxWaitMs - (now() - startedAt)
      if (timeLeft <= 0) throw new BackendWarmupTimedOut(lastFailure)
      await sleep(Math.min(delay, timeLeft))
      delay = Math.min(delay * 2, maxDelayMs)
    }
  }
}

export class SingleFlightGate {
  private active = false

  tryAcquire(): boolean {
    if (this.active) return false
    this.active = true
    return true
  }

  release(): void {
    this.active = false
  }
}
