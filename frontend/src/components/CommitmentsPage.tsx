import { useState } from 'react'
import { CalendarClock, Check, CheckCircle2, Clock3, HandHeart, Heart, MessageCircle, X } from 'lucide-react'
import { api } from '../api'
import type { FamilyCommitment, Session } from '../types'

type Props = { session: Session; commitments: FamilyCommitment[]; onRefresh: () => void; onError: (error: unknown) => void; onSaved: (message: string) => void; onMakeTime: (targetName: string, description: string) => void }
function humanWhen(value: string | null) { if (!value) return 'No date set'; return new Intl.DateTimeFormat(undefined, { weekday: 'long', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }).format(new Date(value)) }

export function CommitmentsPage({ session, commitments, onRefresh, onError, onSaved, onMakeTime }: Props) {
  const [busy, setBusy] = useState('')
  async function run(id: string, action: 'fulfilled' | 'dismiss' | 'remind') {
    if (busy) return; setBusy(`${action}-${id}`)
    try {
      if (action === 'fulfilled') await api.commitments.fulfill(session.token, id)
      else if (action === 'dismiss') await api.commitments.dismiss(session.token, id)
      else await api.commitments.remindLater(session.token, id, new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString())
      onRefresh(); onSaved(action === 'fulfilled' ? 'Promise marked fulfilled.' : action === 'dismiss' ? 'Promise dismissed.' : 'We’ll bring this promise back tomorrow.')
    } catch (error) { onError(error) } finally { setBusy('') }
  }
  const pending = commitments.filter((item) => item.status === 'pending')
  const past = commitments.filter((item) => item.status !== 'pending')
  return <div className="page-enter promises-page">
    <header className="promises-intro"><span className="promise-mark"><HandHeart size={23}/></span><div><span className="eyebrow">LITTLE PROMISES</span><h1>Things you said you’d do</h1><p>Small follow-ups, kept in your hands. Nothing is saved until you confirm it.</p></div></header>
    <section className="promises-section"><div className="section-head"><div><span className="eyebrow">YOUR FAMILY CIRCLE</span><h2>To remember</h2></div><span className="count-chip">{pending.length} open</span></div>
      {pending.length ? <div className="promise-grid">{pending.map((item) => <article className={`promise-card ${item.is_overdue ? 'promise-overdue' : item.is_due ? 'promise-due' : ''}`} key={item.id}><div className="promise-top"><span className="promise-icon"><Heart size={16}/></span><span className={`promise-status ${item.is_overdue ? 'overdue' : item.is_due ? 'due' : ''}`}>{item.is_overdue ? 'Past due' : item.is_due ? 'Due now' : 'Confirmed'}</span></div><h3>{item.description}</h3><p className="promise-person">{item.target_name ? `For ${item.target_name}` : `Owner: ${item.owner_name}`}</p>{(item.source_event_title || item.source_context) && <p className="promise-context"><CalendarClock size={14}/> {item.source_event_title || item.source_context}{item.event_offset_minutes !== null ? ` · ${item.event_offset_minutes >= 0 ? 'after' : 'before'} the event` : ''}</p>}<p className="promise-due-time"><Clock3 size={14}/> {humanWhen(item.due_at)}</p><div className="promise-actions">{item.target_name && <button className="button button-primary button-small" disabled={Boolean(busy)} onClick={() => onMakeTime(item.target_name!, item.description)}><CalendarClock size={14}/> Make time</button>}{item.owner_id === session.memberId && <><button className="button button-soft button-small" disabled={Boolean(busy)} onClick={() => void run(item.id,'fulfilled')}>{busy===`fulfilled-${item.id}`?'Saving…':<><Check size={14}/> Mark fulfilled</>}</button><button className="button button-quiet button-small" disabled={Boolean(busy)} onClick={() => void run(item.id,'remind')}>Remind me tomorrow</button><button className="promise-dismiss" aria-label="Dismiss commitment" disabled={Boolean(busy)} onClick={() => void run(item.id,'dismiss')}><X size={16}/></button></>}</div></article>)}</div> : <div className="promises-empty"><span><MessageCircle size={21}/></span><h3>No little promises to follow up on</h3><p>Tell Dor about something you promised, then review and confirm the draft.</p></div>}
    </section>
    <section className="promises-section"><div className="section-head"><div><span className="eyebrow">A QUIET RECORD</span><h2>Completed and set aside</h2></div></div>{past.length ? <div className="promise-history">{past.map((item) => <article key={item.id}><span className={item.status==='fulfilled'?'history-check':'history-dismiss'}>{item.status==='fulfilled'?<CheckCircle2 size={17}/>:<X size={16}/>}</span><div><b>{item.description}</b><small>{item.status==='fulfilled'?'Fulfilled': 'Dismissed'}{item.target_name?` · for ${item.target_name}`:''}</small></div>{item.completed_at&&<time>{humanWhen(item.completed_at)}</time>}</article>)}</div> : <p className="promise-history-empty">Completed promises will find their place here.</p>}</section>
  </div>
}
