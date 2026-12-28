import type {
  AgentResult, AvailabilitySlot, Briefing, CallProposal, Circle, DemoSession,
  FamilyEvent, FamilyUpdate, Language, Member, Notification, NotificationPreference,
  Suggestion, VoiceResult,
  BusyInterval, SchedulingPreference, ScheduleWeek,
  FamilyCommitment,
} from './types'

const configuredBaseUrl = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim().replace(/\/$/, '')
if (import.meta.env.PROD && !configuredBaseUrl) {
  throw new Error('VITE_API_BASE_URL must point to the deployed Dor API before building for production.')
}
const baseUrl = configuredBaseUrl || 'http://127.0.0.1:8000'

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = 'ApiError'
  }
}

export class ExpiredSessionError extends ApiError {
  constructor() {
    super('Your session has expired. Please sign in again.', 401)
    this.name = 'ExpiredSessionError'
  }
}

async function request<T>(path: string, token?: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, { ...init, headers })
  } catch {
    throw new ApiError(import.meta.env.PROD ? 'Could not reach Dor. Check your connection and try again.' : 'Could not reach Dor. Check that the local API is running.', 0)
  }
  if (response.status === 401 && token) throw new ExpiredSessionError()
  if (!response.ok) {
    let message = `The request could not be completed (${response.status}).`
    try {
      const body = await response.json() as { detail?: string | Array<{ msg?: string }> }
      if (typeof body.detail === 'string') message = body.detail
      else if (Array.isArray(body.detail)) message = body.detail.map((item) => item.msg).filter(Boolean).join(' · ') || message
    } catch { /* retain the safe status fallback */ }
    throw new ApiError(message, response.status)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

const json = (value: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(value) })
function deviceTimezone(): string | undefined {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || undefined } catch { return undefined }
}

export type FamilyInvitation = { code: string; expires_at: string; max_uses: number }

export const api = {
  baseUrl,
  health: async (timeoutMs = 10_000): Promise<void> => {
    const controller = new AbortController()
    const timeout = window.setTimeout(() => controller.abort(), timeoutMs)
    try {
      const response = await fetch(`${baseUrl}/health`, { method: 'GET', cache: 'no-store', headers: { Accept: 'application/json' }, signal: controller.signal })
      if (!response.ok) throw new ApiError(`Dor health check returned HTTP ${response.status}.`, response.status)
      const body = await response.json() as { status?: string }
      if (body.status !== 'ok') throw new ApiError('Dor health check returned an unexpected response.', 502)
    } catch (cause) {
      if (cause instanceof ApiError) throw cause
      throw new ApiError(controller.signal.aborted ? 'Dor health check timed out.' : 'Dor could not be reached. Check the connection and backend URL.', 0)
    } finally {
      window.clearTimeout(timeout)
    }
  },
  demoEnabled: import.meta.env.PROD
    ? (import.meta.env.VITE_DEMO_ENABLED as string | undefined) === 'true'
    : (import.meta.env.VITE_DEMO_ENABLED as string | undefined) !== 'false',
  register: (email: string, password: string) => request<{ access_token: string; expires_at: string; user_id: string }>('/api/v1/auth/register', undefined, json({ email, password })),
  login: (email: string, password: string) => request<{ access_token: string; expires_at: string; user_id: string }>('/api/v1/auth/login', undefined, json({ email, password })),
  me: (token: string) => request<{ id: string; email: string; member_id: string | null }>('/api/v1/auth/me', token),
  createFamily: (token: string, family_name: string, display_name: string) => request<{ family: Circle; member: Member }>('/api/v1/auth/families', token, json({ family_name, display_name, timezone: deviceTimezone() })),
  redeemInvitation: (token: string, code: string, display_name: string) => request<Member>('/api/v1/auth/invitations/redeem', token, json({ code, display_name, timezone: deviceTimezone() })),
  createInvitation: (token: string, expires_in_hours = 168) => request<FamilyInvitation>('/api/v1/auth/invitations', token, json({ expires_in_hours, max_uses: 1 })),
  createDemoSession: () => request<DemoSession>('/api/v1/demo/sessions', undefined, json({ timezone: deviceTimezone() })),
  switchDemoPersona: (token: string, member_id: string) => request<Omit<DemoSession, 'access_token'>>('/api/v1/demo/sessions/switch', token, json({ member_id })),
  endDemoSession: (token: string) => request<void>('/api/v1/demo/sessions/current', token, { method: 'DELETE' }),
  family: {
    circle: (token: string) => request<Circle>('/api/v1/family/me', token),
    members: (token: string) => request<Member[]>('/api/v1/family/members', token),
    addMember: (token: string, display_name: string) => request<Member>('/api/v1/family/members', token, json({ display_name, timezone: deviceTimezone() })),
    updates: (token: string) => request<FamilyUpdate[]>('/api/v1/family/updates', token),
    confirmUpdate: (token: string, content: string) => request<FamilyUpdate>('/api/v1/family/updates/confirm', token, json({ content })),
    events: (token: string) => request<FamilyEvent[]>('/api/v1/family/events', token),
    availability: (token: string) => request<AvailabilitySlot[]>('/api/v1/family/availability', token),
    confirmAvailability: (token: string, starts_at: string, ends_at: string) => request<AvailabilitySlot>('/api/v1/family/availability/confirm', token, json({ starts_at, ends_at })),
    schedulePreferences: (token: string) => request<SchedulingPreference>('/api/v1/family/scheduling/preferences', token),
    confirmSchedulePreferences: (token: string, value: { timezone: string; preferred_call_start: string; preferred_call_end: string; availability_enabled: boolean }) => request<SchedulingPreference>('/api/v1/family/scheduling/preferences/confirm', token, { method: 'PUT', body: JSON.stringify(value) }),
    scheduleWeek: (token: string) => request<ScheduleWeek>('/api/v1/family/scheduling/week', token),
    busyIntervals: (token: string) => request<BusyInterval[]>('/api/v1/family/scheduling/busy', token),
    createBusy: (token: string, value: unknown) => request<BusyInterval>('/api/v1/family/scheduling/busy', token, json(value)),
    updateBusy: (token: string, id: string, value: unknown) => request<BusyInterval>(`/api/v1/family/scheduling/busy/${id}`, token, { method: 'PUT', body: JSON.stringify(value) }),
    deleteBusy: (token: string, id: string) => request<void>(`/api/v1/family/scheduling/busy/${id}`, token, { method: 'DELETE' }),
    interpretBusy: (token: string, message: string) => request<{ intents: string[]; drafts: Array<Record<string, unknown>>; requires_confirmation: boolean }>('/api/v1/family/scheduling/interpret', token, json({ message })),
  },
  agent: {
    interact: (token: string, message: string) => request<AgentResult>('/api/v1/agent/interactions', token, json({ message })),
    voice: (token: string, file: Blob, fileName: string, language_code: string) => {
      const form = new FormData()
      form.append('file', file, fileName)
      form.append('language_code', language_code)
      return request<AgentResult>('/api/v1/agent/interactions/voice', token, { method: 'POST', body: form })
    },
    decide: (token: string, id: string, approved: boolean) => request<{ status: string; proposal?: CallProposal | null }>(`/api/v1/agent/actions/${id}/decision`, token, json({ approved })),
    proposals: (token: string, direction: 'incoming' | 'outgoing') => request<CallProposal[]>(`/api/v1/agent/call-proposals?direction=${direction}`, token),
    respond: (token: string, id: string, response: 'accept' | 'decline' | 'request_reschedule') => request<CallProposal>(`/api/v1/agent/call-proposals/${id}/response`, token, json({ response })),
    reschedule: (token: string, id: string, message: string) => request<AgentResult>(`/api/v1/agent/call-proposals/${id}/reschedule`, token, json({ message })),
    cancel: (token: string, id: string) => request<CallProposal>(`/api/v1/agent/call-proposals/${id}/cancel`, token, { method: 'POST' }),
    notifications: (token: string) => request<Notification[]>('/api/v1/agent/notifications', token),
  },
  commitments: {
    list: (token: string) => request<FamilyCommitment[]>('/api/v1/commitments', token),
    confirm: (token: string, value: { description: string; target_name?: string | null; source_event_title?: string | null; source_context?: string | null; source_update_id?: string | null; due_at?: string | null; event_offset_minutes?: number | null }) => request<FamilyCommitment>('/api/v1/commitments/confirm', token, json(value)),
    fulfill: (token: string, id: string) => request<FamilyCommitment>(`/api/v1/commitments/${id}/fulfilled`, token, json({})),
    dismiss: (token: string, id: string) => request<FamilyCommitment>(`/api/v1/commitments/${id}/dismiss`, token, json({})),
    remindLater: (token: string, id: string, due_at: string) => request<FamilyCommitment>(`/api/v1/commitments/${id}/remind-later`, token, json({ due_at })),
  },
  voice: {
    process: (token: string, file: Blob, fileName: string, language_code: string) => {
      const form = new FormData()
      form.append('file', file, fileName)
      form.append('language_code', language_code)
      return request<VoiceResult>('/api/v1/voice', token, { method: 'POST', body: form })
    },
  },
  briefing: {
    get: (token: string, language_code: string) => request<Briefing>(`/api/v1/briefings?language_code=${encodeURIComponent(language_code)}`, token),
    audio: (token: string, language_code: string) => request<Briefing>('/api/v1/briefings/audio', token, json({ language_code })),
  },
  suggestions: {
    list: (token: string) => request<Suggestion[]>('/api/v1/proactive/suggestions', token),
    dismiss: (token: string, id: string) => request<Suggestion>(`/api/v1/proactive/suggestions/${id}/dismiss`, token, { method: 'POST' }),
  },
  preferences: {
    get: (token: string) => request<NotificationPreference>('/api/v1/notifications/preferences', token),
    save: (token: string, value: Omit<NotificationPreference, 'member_id'>) => request<NotificationPreference>('/api/v1/notifications/preferences', token, { method: 'PUT', body: JSON.stringify(value) }),
  },
  languages: async () => (await request<{ languages: Language[] }>('/api/v1/languages')).languages,
}

export function playBase64Wav(encoded: string, mime = 'audio/wav'): HTMLAudioElement {
  const binary = atob(encoded)
  const bytes = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index)
  const url = URL.createObjectURL(new Blob([bytes], { type: mime }))
  const audio = new Audio(url)
  audio.addEventListener('ended', () => URL.revokeObjectURL(url), { once: true })
  audio.addEventListener('error', () => URL.revokeObjectURL(url), { once: true })
  void audio.play()
  return audio
}
