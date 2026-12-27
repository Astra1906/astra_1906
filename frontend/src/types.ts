export type Member = {
  id: string
  family_id: string
  display_name: string
  role: 'admin' | 'member'
  active: boolean
}

export type Session = {
  token: string
  kind: 'demo' | 'account'
  expiresAt: string
  familyId?: string
  memberId?: string
  members: Member[]
  email?: string
}

export type DemoSession = {
  access_token: string
  expires_at: string
  family_id: string
  current_member_id: string
  members: Array<{ id: string; display_name: string; role: Member['role'] }>
}

export type Circle = { id: string; name: string; created_at: string }
export type FamilyUpdate = {
  id: string
  family_id: string
  author_id: string
  content: string
  status: string
  created_at: string
}
export type FamilyEvent = {
  id: string
  family_id: string
  source_update_id: string | null
  title: string
  starts_at: string
  ends_at: string | null
}
export type AvailabilitySlot = {
  id: string
  family_id: string
  member_id: string
  starts_at: string
  ends_at: string
  confirmed: boolean
}
export type SchedulingPreference = { mode: 'unconfigured' | 'legacy_explicit' | 'busy_time'; timezone: string; preferred_call_start: string; preferred_call_end: string; availability_enabled: boolean; confirmed_at: string | null }
export type BusyInterval = { id: string; starts_at: string; ends_at: string; timezone: string; recurrence_weekdays: number[] | null; recurrence_until: string | null; all_day: boolean }
export type ScheduleDay = { date: string; busy: Array<{ starts_at: string; ends_at: string; label?: string }>; potential_free: Array<{ starts_at: string; ends_at: string }> }
export type ScheduleWeek = { mode: SchedulingPreference['mode']; timezone: string; preferred_call_start: string; preferred_call_end: string; days: ScheduleDay[] }
export type PendingAction = {
  id: string
  target_name: string
  starts_at: string
  duration_minutes: number
  conversation_starter: string | null
  expires_at: string
  reschedule_of_id?: string | null
}
export type AgentResult = {
  response_text: string
  intents: { intents?: string[]; call_requests?: Array<{ target: string | null; preferred_time: string | null }> } | null
  pending_action: PendingAction | null
  schedule_draft?: { start_date?: string | null; start_time?: string | null; end_time?: string | null; recurrence_weekdays?: number[] | null; all_day?: boolean; timezone?: string } | null
  commitment_draft?: { description: string; target_name?: string | null; target_resolution?: 'resolved' | 'unknown' | 'ambiguous' | 'selection_required'; target_candidates?: Array<{ id: string; display_name: string }>; source_event_title?: string | null; due_at?: string | null; event_offset_minutes?: number | null; time_reference?: string | null; classification?: { classification: string; probability: number; source: 'sarvam_prism' | 'validated_fallback' } } | null
  completion_candidates?: Array<{ id: string; description: string }>
  commitment_items?: Array<{ id: string; description: string; status: string; due_at: string | null; target_id: string | null }>
  classification?: { classification: string; probability: number; source: 'sarvam_prism' | 'validated_fallback' } | null
  trace: Array<{ node: string; status: string; detail: string }>
  transcript?: string
  response_audio_base64?: string
  response_audio_mime_type?: string
}
export type CallProposal = {
  id: string
  requester_id: string
  target_id: string
  proposed_at: string | null
  duration_minutes: number
  status: 'proposed' | 'confirmed' | 'declined' | 'reschedule_requested' | 'superseded' | 'cancelled'
  reschedule_of_id: string | null
  created_at: string
}
export type Notification = { id: string; content: string; status: string; created_at: string }
export type Suggestion = {
  id: string
  target_id: string | null
  trigger: string
  title: string
  message: string
  source_update_id: string | null
  source_event_id: string | null
  source_call_proposal_id: string | null
  source_commitment_id?: string | null
  proposed_at: string | null
  status: string
  created_at: string
}
export type FamilyCommitment = {
  id: string
  owner_id: string
  owner_name: string
  target_id: string | null
  target_name: string | null
  description: string
  source_update_id: string | null
  source_event_id: string | null
  source_event_title: string | null
  source_context: string | null
  due_at: string | null
  event_offset_minutes: number | null
  status: 'pending' | 'fulfilled' | 'dismissed'
  created_at: string
  completed_at: string | null
  is_due: boolean
  is_overdue: boolean
}
export type BriefingLine = { text: string; source_ids: string[] }
export type Briefing = {
  member_id: string
  language_code: string
  lines: BriefingLine[]
  conversation_starters: BriefingLine[]
  references: Array<{ source_type: string; source_id: string; label: string }>
  audio_base64: string | null
  audio_mime_type: string | null
}
export type Language = {
  code: string
  name: string
  configured: boolean
  tested_live: boolean
  tested_components: { llm: boolean; stt: boolean; tts: boolean }
  speaker: string
}
export type NotificationPreference = {
  member_id: string
  proactive_enabled: boolean
  quiet_start: string
  quiet_end: string
  cooldown_hours: number
  timezone: string
}
export type VoiceResult = {
  transcript: string
  extracted_information: {
    intents?: string[]
    events?: Array<{ description: string; person?: string | null }>
    call_requests?: unknown[]
    availability?: unknown[]
  }
  response_text: string
  response_audio_base64: string
  response_audio_mime_type: string
}
