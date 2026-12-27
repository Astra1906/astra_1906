import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { CalendarClock, CalendarDays, Check, Heart, MessageCircle, Plus, Sparkles, Sun } from 'lucide-react'
import { api } from '../api'
import type { BusyInterval, ScheduleWeek, SchedulingPreference } from '../types'

type Draft = { start_date?: string | null; start_time?: string | null; end_time?: string | null; recurrence_weekdays?: number[] | null; all_day?: boolean; timezone?: string }
type Props = { token: string; busy: string; scheduleDraft?: Draft | null; onError: (error: unknown) => void; onSaved: (message: string) => void; onRefresh: () => void }
const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
function Spinner() { return <span className="spinner" aria-label="Working" /> }
function timeAt(value: string, timezone: string) { return new Intl.DateTimeFormat('en-GB', { timeZone: timezone, hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(value)) }
function dateAt(value: string, timezone: string) {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date(value))
  const get = (type: string) => parts.find((part) => part.type === type)?.value || ''
  return `${get('year')}-${get('month')}-${get('day')}`
}

export function AvailabilityPlanner({ token, busy, scheduleDraft, onError, onSaved, onRefresh }: Props) {
  const [week, setWeek] = useState<ScheduleWeek | null>(null)
  const [pref, setPref] = useState<SchedulingPreference | null>(null)
  const [rows, setRows] = useState<BusyInterval[]>([])
  const [timezone, setTimezone] = useState('Asia/Kolkata')
  const [callStart, setCallStart] = useState('08:00')
  const [callEnd, setCallEnd] = useState('22:00')
  const [availabilityEnabled, setAvailabilityEnabled] = useState(true)
  const [start, setStart] = useState(''); const [end, setEnd] = useState('')
  const [recurrence, setRecurrence] = useState<number[]>([]); const [allDay, setAllDay] = useState(false)
  const [editing, setEditing] = useState<string | null>(null); const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState(''); const [preview, setPreview] = useState<unknown>(null); const [loadError, setLoadError] = useState('')
  const load = useCallback(async () => {
    try {
      const [nextWeek, nextPref, nextRows] = await Promise.all([api.family.scheduleWeek(token), api.family.schedulePreferences(token), api.family.busyIntervals(token)])
      setWeek(nextWeek); setPref(nextPref); setRows(nextRows); setTimezone(nextPref.timezone)
      setCallStart(nextPref.preferred_call_start.slice(0, 5)); setCallEnd(nextPref.preferred_call_end.slice(0, 5)); setAvailabilityEnabled(nextPref.availability_enabled); setLoadError('')
    } catch (error) { setLoadError(error instanceof Error ? error.message : 'Could not load your weekly plan.') }
  }, [token])
  useEffect(() => { void load() }, [load])
  useEffect(() => {
    if (!scheduleDraft) return
    if (scheduleDraft.timezone) setTimezone(scheduleDraft.timezone)
    if (scheduleDraft.start_time && scheduleDraft.end_time) {
      const day = scheduleDraft.start_date || dateAt(new Date().toISOString(), scheduleDraft.timezone || timezone)
      setStart(`${day}T${scheduleDraft.start_time.slice(0, 5)}`); setEnd(`${day}T${scheduleDraft.end_time.slice(0, 5)}`)
      setRecurrence(scheduleDraft.recurrence_weekdays || []); setAllDay(scheduleDraft.all_day || false)
    }
  }, [scheduleDraft, timezone])
  async function confirmHours(event: FormEvent) {
    event.preventDefault(); if (saving) return; setSaving(true)
    try { await api.family.confirmSchedulePreferences(token, { timezone, preferred_call_start: callStart, preferred_call_end: callEnd, availability_enabled: availabilityEnabled }); await load(); onRefresh(); onSaved(availabilityEnabled ? 'Your My Time preferences are saved.' : 'Potential call availability is paused.') }
    catch (error) { onError(error) } finally { setSaving(false) }
  }
  async function saveInterval(event: FormEvent) {
    event.preventDefault(); if (!start || !end || saving || pref?.mode !== 'busy_time') return; setSaving(true)
    const value = { starts_at_local: start, ends_at_local: end, timezone, recurrence_weekdays: recurrence.length ? recurrence : null, all_day: allDay }
    try { if (editing) await api.family.updateBusy(token, editing, value); else await api.family.createBusy(token, value); setStart(''); setEnd(''); setRecurrence([]); setEditing(null); await load(); onRefresh(); onSaved('Busy time saved.') }
    catch (error) { onError(error) } finally { setSaving(false) }
  }
  async function removeInterval(id: string) {
    if (saving) return; setSaving(true)
    try { await api.family.deleteBusy(token, id); await load(); onRefresh(); onSaved('Busy time removed.') }
    catch (error) { onError(error) } finally { setSaving(false) }
  }
  function edit(row: BusyInterval) {
    setEditing(row.id); setTimezone(row.timezone); setStart(`${dateAt(row.starts_at, row.timezone)}T${timeAt(row.starts_at, row.timezone)}`)
    setEnd(`${dateAt(row.ends_at, row.timezone)}T${timeAt(row.ends_at, row.timezone)}`); setRecurrence(row.recurrence_weekdays || []); setAllDay(row.all_day)
  }
  async function interpret() {
    if (!message.trim() || saving) return; setSaving(true)
    try { setPreview(await api.family.interpretBusy(token, message)) } catch (error) { onError(error) } finally { setSaving(false) }
  }
  function usePreview() {
    if (!preview || typeof preview !== 'object' || !('drafts' in preview)) return
    const draft = (preview as { drafts?: Array<Record<string, unknown>> }).drafts?.[0]
    if (!draft || typeof draft.start_time !== 'string' || typeof draft.end_time !== 'string') return
    const today = dateAt(new Date().toISOString(), timezone)
    const day = typeof draft.start_date === 'string' ? draft.start_date : today
    setStart(`${day}T${draft.start_time.slice(0, 5)}`); setEnd(`${day}T${draft.end_time.slice(0, 5)}`)
    setRecurrence(Array.isArray(draft.recurrence_weekdays) ? draft.recurrence_weekdays.filter((value): value is number => typeof value === 'number') : [])
    setAllDay(draft.all_day === true)
  }
  return <div className="busy-planner">
    {loadError && <p className="field-error" role="alert">{loadError}</p>}
    <section className="paper-card planner-preferences"><header><span className="eyebrow">YOUR CALLING WINDOW</span><h2><Sun size={19}/> Your default calling hours</h2></header>
      <p className="planner-default-copy">The default is <b>08:00–22:00</b>. Your current window is <b>{callStart}–{callEnd}</b> every day in {timezone}. Time outside your busy blocks can be considered for a call; invitations still need your approval.</p>
      <form className="planner-preference-form" onSubmit={(event) => void confirmHours(event)}><label>Timezone (IANA)<input value={timezone} onChange={(event) => setTimezone(event.target.value)} placeholder="Asia/Kolkata" autoComplete="off"/></label><label>From<input type="time" value={callStart} onChange={(event) => setCallStart(event.target.value)}/></label><label>Until<input type="time" value={callEnd} onChange={(event) => setCallEnd(event.target.value)}/></label><button className="button button-primary" disabled={saving || Boolean(busy)}>{saving ? <Spinner/> : <Check size={15}/>}Save My Time</button>
        <label className="toggle-row planner-availability-toggle"><span><b>Allow potential call times</b><small>Pause this to keep all open time unavailable to scheduling.</small></span><input type="checkbox" checked={availabilityEnabled} onChange={(event) => setAvailabilityEnabled(event.target.checked)}/></label>
      </form>
      {pref?.mode === 'legacy_explicit' && <p className="planner-notice">Your old confirmed free times are preserved. They are not treated as busy; after you switch, open time will come from these calling hours minus your busy blocks.</p>}{pref?.mode === 'unconfigured' && <p className="planner-notice">Open time is not considered available until you confirm these hours.</p>}
    </section>
    <div className="planner-columns"><section className="paper-card planner-week"><header><span className="eyebrow">WEEKLY VIEW</span><h2><CalendarDays size={19}/> Busy and potentially open</h2></header><p className="planner-zone">Times shown in {timezone}</p><div className="planner-legend"><span><i className="legend-free"/>Potentially open</span><span><i className="legend-busy"/>Busy</span></div>
      {!week ? <Spinner/> : <div className="week-grid">{week.days.map((day, index) => <article className="week-day" key={day.date}><h3>{days[index]} <small>{day.date.slice(5)}</small></h3>{day.potential_free.map((slot, i) => <div className="time-block free-block" key={`f${i}`}>{timeAt(slot.starts_at, timezone)}–{timeAt(slot.ends_at, timezone)}</div>)}{day.busy.map((slot, i) => <div className="time-block busy-block" key={`b${i}`}>{slot.label ? `${slot.label} · ` : ''}{timeAt(slot.starts_at, timezone)}–{timeAt(slot.ends_at, timezone)}</div>)}{!day.potential_free.length && !day.busy.length && <p className="day-empty">{!availabilityEnabled ? 'Availability paused' : week.mode === 'unconfigured' ? 'Set calling hours' : 'No open time'}</p>}</article>)}</div>}
    </section>
    <section className="paper-card planner-add"><header><span className="eyebrow">BLOCK TIME</span><h2><CalendarClock size={19}/> {editing ? 'Edit busy time' : 'Add a busy time'}</h2></header><form className="form-stack" onSubmit={(event) => void saveInterval(event)}><label>Starts<input type="datetime-local" required value={start} onChange={(event) => setStart(event.target.value)}/></label><label>Ends<input type="datetime-local" required value={end} onChange={(event) => setEnd(event.target.value)}/></label><label className="planner-check"><input type="checkbox" checked={allDay} onChange={(event) => setAllDay(event.target.checked)}/>Unavailable all day</label><fieldset className="weekday-picker"><legend>Repeat on (leave blank for one time)</legend>{days.map((day, index) => <label key={day}><input type="checkbox" checked={recurrence.includes(index)} onChange={() => setRecurrence((value) => value.includes(index) ? value.filter((item) => item !== index) : [...value, index].sort())}/>{day}</label>)}</fieldset><button className="button button-primary" disabled={!start || !end || saving || pref?.mode !== 'busy_time' || Boolean(busy)}>{saving ? <Spinner/> : <Plus size={15}/>} {editing ? 'Save changes' : 'Add busy time'}</button>{editing && <button type="button" className="button button-quiet" onClick={() => { setEditing(null); setStart(''); setEnd('') }}>Cancel edit</button>}</form>
      {rows.map((row) => <article className="busy-row" key={row.id}><span>{row.all_day ? 'All day' : `${dateAt(row.starts_at, row.timezone)} · ${timeAt(row.starts_at, row.timezone)}–${timeAt(row.ends_at, row.timezone)}`}<small>{row.recurrence_weekdays ? `Repeats ${row.recurrence_weekdays.map((value) => days[value]).join(', ')}` : 'One time'}</small></span><button className="text-button" onClick={() => edit(row)}>Edit</button><button className="text-button planner-delete" onClick={() => void removeInterval(row.id)}>Delete</button></article>)}
    </section></div>
    <section className="paper-card planner-language"><header><span className="eyebrow">SAY IT YOUR WAY</span><h2><MessageCircle size={19}/> Preview a busy time in your words</h2></header><textarea rows={2} value={message} onChange={(event) => { setMessage(event.target.value); setPreview(null) }} placeholder="I have class every weekday from 9 AM to 4 PM…"/><button type="button" className="button button-soft" disabled={!message.trim() || saving} onClick={() => void interpret()}>{saving ? <Spinner/> : <Sparkles size={15}/>} Preview busy time</button>{preview !== null && <div className="planner-draft" role="status"><p>Review the extracted details and add them with the planner above. Nothing has been saved yet.</p><pre>{JSON.stringify(preview, null, 2)}</pre><button type="button" className="button button-primary" onClick={usePreview}>Use this draft in the form</button></div>}</section>
    <p className="availability-footnote"><Heart size={16}/> Availability only finds a possible time. Call invitations still need approval.</p>
  </div>
}
