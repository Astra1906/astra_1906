import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  ArrowRight, AudioLines, BadgeCheck, Bell, CalendarClock, CalendarDays,
  Check, CheckCircle2, ChevronRight, CircleHelp, CircleUserRound, ClipboardCheck, Flower2,
  Heart, Headphones, LockKeyhole, MessageCircle, Plus, RefreshCw,
  ShieldCheck, Sparkles, Sprout, Users, X,
} from 'lucide-react'
import { api, ApiError, ExpiredSessionError, type FamilyInvitation } from './api'
import { AudioPlayer } from './components/AudioPlayer'
import { AppShell, type Page } from './components/AppShell'
import { VoiceRecorder } from './components/VoiceRecorder'
import { AvailabilityPlanner } from './components/AvailabilityPlanner'
import { CommitmentsPage } from './components/CommitmentsPage'
import { ThreadLogo } from './components/ThreadLogo'
import { BackendHealthUnavailable, BackendWarmupTimedOut, SingleFlightGate, waitForBackendReady } from './backendWarmup'
import type {
  AgentResult, AvailabilitySlot, Briefing, CallProposal, Circle, FamilyEvent, FamilyCommitment,
  FamilyUpdate, Language, Member, Notification, NotificationPreference,
  PendingAction, Session, Suggestion, VoiceResult,
} from './types'

type Screen = 'landing' | 'auth' | 'setup' | 'app'
type AuthMode = 'login' | 'register'
type Toast = { kind: 'success' | 'error' | 'info'; text: string }

type FamilyData = {
  family: Circle | null
  members: Member[]
  updates: FamilyUpdate[]
  events: FamilyEvent[]
  availability: AvailabilitySlot[]
  incoming: CallProposal[]
  outgoing: CallProposal[]
  notifications: Notification[]
  suggestions: Suggestion[]
  commitments: FamilyCommitment[]
  preference: NotificationPreference | null
  languages: Language[]
}

const emptyData = (): FamilyData => ({ family: null, members: [], updates: [], events: [], availability: [], incoming: [], outgoing: [], notifications: [], suggestions: [], commitments: [], preference: null, languages: [] })
const languageCopy = {
  en: { hello: 'Good to see you', home: 'Home', family: 'My family', calls: 'Calls', updates: 'Updates', time: 'My time', settings: 'Settings', tryDemo: 'Try the live demo' },
  hi: { hello: 'आपसे मिलकर अच्छा लगा', home: 'घर', family: 'परिवार', calls: 'कॉल', updates: 'अपडेट', time: 'उपलब्धता', settings: 'सेटिंग्स', tryDemo: 'लाइव डेमो देखें' },
  mr: { hello: 'तुम्हाला भेटून छान वाटले', home: 'घर', family: 'कुटुंब', calls: 'कॉल', updates: 'अपडेट', time: 'उपलब्धता', settings: 'सेटिंग्ज', tryDemo: 'लाइव्ह डेमो पहा' },
}

function formatDate(value: string | null | undefined, options: Intl.DateTimeFormatOptions = { weekday: 'short', month: 'short', day: 'numeric' }) {
  if (!value) return 'Time to be confirmed'
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? 'Time to be confirmed' : new Intl.DateTimeFormat(undefined, options).format(date)
}

function formatTime(value: string | null | undefined) {
  if (!value) return 'Time to be confirmed'
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? 'Time to be confirmed' : new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' }).format(date)
}

function otherMember(members: Member[], currentId?: string) {
  return members.find((member) => member.id !== currentId)
}

function avatarTone(index: number) {
  return ['avatar-sage', 'avatar-terra', 'avatar-lilac', 'avatar-blue'][index % 4]
}

function initials(name: string) {
  return name.split(/\s+/).slice(0, 2).map((part) => part[0]).join('').toUpperCase()
}

function App() {
  const [screen, setScreen] = useState<Screen>('landing')
  const [authMode, setAuthMode] = useState<AuthMode>('login')
  const [session, setSession] = useState<Session | null>(null)
  const [page, setPage] = useState<Page>('home')
  const [data, setData] = useState<FamilyData>(emptyData)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState('')
  const [toast, setToast] = useState<Toast | null>(null)
  const [pendingAction, setPendingAction] = useState<PendingAction | null>(null)
  const [agentResult, setAgentResult] = useState<AgentResult | null>(null)
  const [simpleMode, setSimpleMode] = useState(() => localStorage.getItem('gharconnect-simple') === 'true')
  const [languageCode, setLanguageCode] = useState(() => localStorage.getItem('gharconnect-language') || 'hi-IN')
  const [reloadKey, setReloadKey] = useState(0)
  const [backendStatus, setBackendStatus] = useState<'checking' | 'waking' | 'connecting' | 'ready' | 'timeout' | 'error'>('checking')
  const [backendFailure, setBackendFailure] = useState('')
  const [startupActionLabel, setStartupActionLabel] = useState('')
  const loadSequence = useRef(0)
  const callLoadSequence = useRef(0)
  const warmupPromiseRef = useRef<Promise<void> | null>(null)
  const backendReadyRef = useRef(false)
  const pendingStartupActionRef = useRef<(() => Promise<void>) | null>(null)
  const startupActionGate = useRef(new SingleFlightGate())
  const retryGate = useRef(new SingleFlightGate())
  const currentMember = session?.members.find((member) => member.id === session.memberId)
  const familyTitle = data.family?.name || 'Your family'

  const ensureBackendReady = useCallback((manualRetry = false) => {
    if (manualRetry) {
      warmupPromiseRef.current = null
      backendReadyRef.current = false
    }
    if (backendReadyRef.current) return Promise.resolve()
    if (!warmupPromiseRef.current) {
      setBackendStatus('checking')
      setBackendFailure('')
      warmupPromiseRef.current = waitForBackendReady({
        check: (timeoutMs) => api.health(timeoutMs),
        onTemporaryFailure: (phase) => setBackendStatus(phase),
      }).then(() => {
        backendReadyRef.current = true
        setBackendStatus('ready')
        setBackendFailure('')
      }).catch((cause: unknown) => {
        setBackendStatus(cause instanceof BackendWarmupTimedOut ? 'timeout' : 'error')
        setBackendFailure(cause instanceof Error ? cause.message : 'Dor could not be reached.')
        throw cause
      })
    }
    return warmupPromiseRef.current
  }, [])

  useEffect(() => {
    void ensureBackendReady().catch(() => undefined)
  }, [ensureBackendReady])

  useEffect(() => {
    if (!toast) return
    const timeout = window.setTimeout(() => setToast(null), 4200)
    return () => window.clearTimeout(timeout)
  }, [toast])

  const expireSession = useCallback(() => {
    setSession(null)
    setData(emptyData())
    setPendingAction(null)
    setAgentResult(null)
    setScreen('landing')
    setToast({ kind: 'error', text: 'Your session expired. Sign in again or start a new demo.' })
  }, [])

  const handleError = useCallback((cause: unknown) => {
    if (cause instanceof ExpiredSessionError) {
      expireSession()
      return
    }
    setToast({ kind: 'error', text: cause instanceof Error ? cause.message : 'Something went wrong. Please try again.' })
  }, [expireSession])

  useEffect(() => {
    if (!session || screen !== 'app' || !session.memberId) return
    const sequence = ++loadSequence.current
    let cancelled = false
    setData(emptyData())
    setLoading(true)
    const token = session.token
    Promise.allSettled([
      api.family.circle(token),
      api.family.members(token),
      api.family.updates(token),
      api.family.events(token),
      api.family.availability(token),
      api.agent.proposals(token, 'incoming'),
      api.agent.proposals(token, 'outgoing'),
      api.agent.notifications(token),
      api.suggestions.list(token),
      api.preferences.get(token),
      api.languages(),
      api.commitments.list(token),
    ]).then((results) => {
      if (cancelled || sequence !== loadSequence.current) return
      const value = <T,>(index: number, fallback: T): T => results[index].status === 'fulfilled' ? results[index].value as T : fallback
      const rejected = results.find((result) => result.status === 'rejected')
      if (rejected?.status === 'rejected' && rejected.reason instanceof ExpiredSessionError) {
        expireSession()
        return
      }
      setData({
        family: value<Circle | null>(0, null),
        members: value<Member[]>(1, session.members),
        updates: value<FamilyUpdate[]>(2, []),
        events: value<FamilyEvent[]>(3, []),
        availability: value<AvailabilitySlot[]>(4, []),
        incoming: value<CallProposal[]>(5, []),
        outgoing: value<CallProposal[]>(6, []),
        notifications: value<Notification[]>(7, []),
        suggestions: value<Suggestion[]>(8, []),
        preference: value<NotificationPreference | null>(9, null),
        languages: value<Language[]>(10, []),
        commitments: value<FamilyCommitment[]>(11, []),
      })
      if (rejected?.status === 'rejected') handleError(rejected.reason)
      setLoading(false)
    }).catch(handleError)
    return () => { cancelled = true }
  }, [session?.token, session?.memberId, screen, reloadKey, expireSession, handleError])

  useEffect(() => {
    if (!session || screen !== 'app' || (page !== 'calls' && page !== 'home')) return
    const token = session.token
    let active = true
    let hadTransientError = false
    async function refreshCallLists() {
      const sequence = ++callLoadSequence.current
      const results = await Promise.allSettled([
        api.agent.proposals(token, 'incoming'),
        api.agent.proposals(token, 'outgoing'),
        api.agent.notifications(token),
      ])
      if (!active || sequence !== callLoadSequence.current) return
      const rejected = results.find((result) => result.status === 'rejected')
      if (rejected?.status === 'rejected') {
        if (rejected.reason instanceof ExpiredSessionError) expireSession()
        else if (!hadTransientError) handleError(rejected.reason)
        hadTransientError = true
        return
      }
      hadTransientError = false
      setData((current) => ({
        ...current,
        incoming: results[0].status === 'fulfilled' ? results[0].value : current.incoming,
        outgoing: results[1].status === 'fulfilled' ? results[1].value : current.outgoing,
        notifications: results[2].status === 'fulfilled' ? results[2].value : current.notifications,
      }))
    }
    const refreshWhenVisible = () => {
      if (document.visibilityState === 'visible') void refreshCallLists()
    }
    void refreshCallLists()
    const interval = window.setInterval(refreshWhenVisible, 15000)
    window.addEventListener('focus', refreshWhenVisible)
    document.addEventListener('visibilitychange', refreshWhenVisible)
    return () => {
      active = false
      window.clearInterval(interval)
      window.removeEventListener('focus', refreshWhenVisible)
      document.removeEventListener('visibilitychange', refreshWhenVisible)
      callLoadSequence.current += 1
    }
  }, [session?.token, session?.memberId, screen, page, expireSession, handleError])

  function notify(text: string) {
    setToast({ kind: 'success', text })
  }

  async function runAfterBackendReady(label: 'demo' | 'auth', action: () => Promise<void>) {
    if (!startupActionGate.current.tryAcquire()) return
    pendingStartupActionRef.current = action
    setStartupActionLabel(label)
    setBusy(label)
    setToast(null)
    let actionStarted = false
    try {
      await ensureBackendReady()
      pendingStartupActionRef.current = null
      setStartupActionLabel('')
      actionStarted = true
      await action()
    } catch (cause) {
      if (!actionStarted && (cause instanceof BackendWarmupTimedOut || cause instanceof BackendHealthUnavailable)) return
      pendingStartupActionRef.current = null
      setStartupActionLabel('')
      handleError(cause)
    } finally {
      if (!pendingStartupActionRef.current) {
        startupActionGate.current.release()
        setBusy('')
      }
    }
  }

  async function openDemo() {
    await runAfterBackendReady('demo', async () => {
      const demo = await api.createDemoSession()
      const members = demo.members.map((member) => ({ ...member, family_id: demo.family_id, active: true }))
      setSession({ token: demo.access_token, kind: 'demo', expiresAt: demo.expires_at, familyId: demo.family_id, memberId: demo.current_member_id, members })
      setPendingAction(null)
      setAgentResult(null)
      setPage('home')
      setScreen('app')
    })
  }

  async function retryBackend() {
    if (!retryGate.current.tryAcquire()) return
    const pendingAction = pendingStartupActionRef.current
    let actionStarted = false
    try {
      await ensureBackendReady(true)
      // Only resume an action that was already waiting when this manual retry
      // began. A newly clicked action shares the health promise and resumes itself.
      const action = pendingAction
      if (action) {
        pendingStartupActionRef.current = null
        setStartupActionLabel('')
        actionStarted = true
        await action()
      }
    } catch (cause) {
      if (!actionStarted && (cause instanceof BackendWarmupTimedOut || cause instanceof BackendHealthUnavailable)) return
      pendingStartupActionRef.current = null
      setStartupActionLabel('')
      handleError(cause)
    } finally {
      retryGate.current.release()
      if (!pendingStartupActionRef.current) {
        startupActionGate.current.release()
        setBusy('')
      } else if (pendingAction) {
        // A further manual health check can continue this not-yet-sent action.
        pendingStartupActionRef.current = pendingAction
      }
    }
  }

  async function establishAccount(token: string, expiresAt: string, email?: string) {
    try {
      const user = await api.me(token)
      if (!user.member_id) {
        setSession({ token, kind: 'account', expiresAt, email, members: [] })
        setScreen('setup')
        return
      }
      const [family, members] = await Promise.all([api.family.circle(token), api.family.members(token)])
      setSession({ token, kind: 'account', expiresAt, familyId: family.id, memberId: user.member_id, members, email })
      setScreen('app')
      setPage('home')
    } catch (cause) {
      handleError(cause)
    }
  }

  async function finishFamily(member: Member, token: string, expiresAt: string, email?: string) {
    const [family, members] = await Promise.all([api.family.circle(token), api.family.members(token)])
    setSession({ token, kind: 'account', expiresAt, familyId: family.id, memberId: member.id, members, email })
    setScreen('app')
    setPage('home')
  }

  async function switchPersona(member: Member) {
    if (!session || session.kind !== 'demo' || member.id === session.memberId || busy) return
    setBusy('switch')
    setData(emptyData())
    setPendingAction(null)
    setAgentResult(null)
    try {
      const switched = await api.switchDemoPersona(session.token, member.id)
      const members = switched.members.map((item) => ({ ...item, family_id: switched.family_id, active: true }))
      setSession({ ...session, members, memberId: switched.current_member_id })
      setPage('home')
      notify(`You are now viewing the family as ${member.display_name}.`)
    } catch (cause) {
      handleError(cause)
    } finally {
      setBusy('')
    }
  }

  async function logout() {
    if (!session) return
    if (session.kind === 'demo') {
      setBusy('logout')
      try {
        await api.endDemoSession(session.token)
      } catch (cause) {
        if (!(cause instanceof ExpiredSessionError)) handleError(cause)
      } finally {
        setBusy('')
      }
    }
    setSession(null)
    setData(emptyData())
    setPendingAction(null)
    setAgentResult(null)
    setScreen('landing')
    setToast({ kind: 'info', text: 'You have left this family space.' })
  }

  function setSimple(value: boolean) {
    setSimpleMode(value)
    localStorage.setItem('gharconnect-simple', String(value))
  }

  function setLanguage(value: string) {
    setLanguageCode(value)
    localStorage.setItem('gharconnect-language', value)
  }

  async function submitAgentMessage(message: string) {
    if (!session || !message.trim() || busy) return
    setBusy('agent')
    setAgentResult(null)
    setPendingAction(null)
    try {
      const result = await api.agent.interact(session.token, message.trim())
      setAgentResult(result)
      setPendingAction(result.pending_action)
      if (result.pending_action) notify('A call time is ready for your review. Nothing has been sent yet.')
    } catch (cause) {
      handleError(cause)
    } finally {
      setBusy('')
    }
  }

  async function submitAgentVoice(blob: Blob, fileName: string) {
    if (!session || busy) return
    setBusy('agent-voice')
    setAgentResult(null)
    setPendingAction(null)
    try {
      const result = await api.agent.voice(session.token, blob, fileName, languageCode)
      setAgentResult(result)
      setPendingAction(result.pending_action)
      if (result.pending_action) notify('A call time is ready for your review. Nothing has been sent yet.')
    } catch (cause) {
      handleError(cause)
    } finally {
      setBusy('')
    }
  }

  async function confirmCommitmentDraft(draft: NonNullable<AgentResult['commitment_draft']>) {
    if (!session || busy || !draft.target_name) return
    setBusy('commitment-confirm')
    try {
      await api.commitments.confirm(session.token, {
        description: draft.description,
        target_name: draft.target_name,
        source_event_title: draft.source_event_title,
        due_at: draft.due_at,
        event_offset_minutes: draft.event_offset_minutes,
      })
      setAgentResult(null); setReloadKey((value) => value + 1); notify('Your commitment was saved.')
    } catch (cause) { handleError(cause) } finally { setBusy('') }
  }

  async function markCommitmentFulfilled(id: string) {
    if (!session || busy) return
    setBusy(`commitment-${id}`)
    try { await api.commitments.fulfill(session.token, id); setReloadKey((value) => value + 1); notify('Promise marked fulfilled.') }
    catch (cause) { handleError(cause) } finally { setBusy('') }
  }

  function prepareCommitmentCall(targetName: string, description: string) {
    setPage('home')
    void submitAgentMessage(`I would like to call ${targetName} about ${description}`)
  }

  async function decideAction(approved: boolean) {
    if (!session || !pendingAction || busy) return
    const isReschedule = Boolean(pendingAction.reschedule_of_id)
    setBusy(approved ? 'approve' : 'reject')
    try {
      const result = await api.agent.decide(session.token, pendingAction.id, approved)
      setPendingAction(null)
      setReloadKey((key) => key + 1)
      notify(result.status === 'approved'
        ? isReschedule ? 'Your revised invitation is waiting for your family member to reply.' : 'Your invitation has been sent to your family member.'
        : 'The call invitation was declined. Nothing was sent.')
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        setPendingAction(null)
        setReloadKey((key) => key + 1)
        setToast({ kind: 'info', text: 'This request was already handled or its time changed. Your call list has been refreshed.' })
      } else {
        handleError(cause)
      }
    } finally {
      setBusy('')
    }
  }

  async function respondToCall(proposal: CallProposal, response: 'accept' | 'decline' | 'request_reschedule') {
    if (!session || busy) return
    setBusy(`proposal-${proposal.id}`)
    try {
      const result = await api.agent.respond(session.token, proposal.id, response)
      setReloadKey((key) => key + 1)
      notify(result.status === 'confirmed' ? 'The family call is confirmed.' : result.status === 'declined' ? 'The invitation was declined.' : 'A request to find another time was sent.')
    } catch (cause) {
      handleError(cause)
    } finally {
      setBusy('')
    }
  }

  async function proposeRevisedCall(proposal: CallProposal, message: string) {
    if (!session || busy) return
    setBusy(`reschedule-${proposal.id}`)
    setAgentResult(null)
    setPendingAction(null)
    try {
      const result = await api.agent.reschedule(session.token, proposal.id, message)
      setAgentResult(result)
      setPendingAction(result.pending_action)
      setReloadKey((key) => key + 1)
      if (result.pending_action) notify('Review the revised time before sending the invitation.')
      else setToast({ kind: 'info', text: result.response_text })
    } catch (cause) {
      handleError(cause)
    } finally {
      setBusy('')
    }
  }

  async function cancelCall(proposal: CallProposal) {
    if (!session || busy) return
    setBusy(`cancel-${proposal.id}`)
    try {
      await api.agent.cancel(session.token, proposal.id)
      setReloadKey((key) => key + 1)
      notify('The call was cancelled and your family member was notified.')
    } catch (cause) {
      handleError(cause)
    } finally {
      setBusy('')
    }
  }

  async function dismissSuggestion(id: string) {
    if (!session || busy) return
    setBusy(`suggestion-${id}`)
    try {
      await api.suggestions.dismiss(session.token, id)
      setReloadKey((key) => key + 1)
    } catch (cause) {
      handleError(cause)
    } finally {
      setBusy('')
    }
  }

  function refresh() {
    setReloadKey((key) => key + 1)
  }

  if (screen === 'landing') {
    return <>
      <LandingPage onDemo={() => void openDemo()} onAuth={(mode) => { setAuthMode(mode); setScreen('auth') }} busy={busy === 'demo'} toast={toast} clearToast={() => setToast(null)} backendStatus={backendStatus} backendFailure={backendFailure} onRetryBackend={() => void retryBackend()} />
      {startupActionLabel && backendStatus !== 'ready' && <BackendWarmupOverlay status={backendStatus} message={backendFailure} onRetry={() => void retryBackend()} />}
    </>
  }

  if (screen === 'auth') {
    return <>
      <AuthPage mode={authMode} setMode={setAuthMode} onBack={() => setScreen('landing')} onAuthenticated={establishAccount} onSubmitAction={(action) => void runAfterBackendReady('auth', action)} busy={busy} backendStatus={backendStatus} backendFailure={backendFailure} onRetryBackend={() => void retryBackend()} />
      {startupActionLabel && backendStatus !== 'ready' && <BackendWarmupOverlay status={backendStatus} message={backendFailure} onRetry={() => void retryBackend()} />}
    </>
  }

  if (screen === 'setup' && session) {
    return <FamilySetup token={session.token} email={session.email} onComplete={(member) => void finishFamily(member, session.token, session.expiresAt, session.email)} onBack={() => { setSession(null); setScreen('landing') }} onError={handleError} />
  }

  if (screen !== 'app' || !session) return null

  return (
    <AppShell session={{ ...session, members: data.members.length ? data.members : session.members }} currentMember={currentMember} page={page} languageCode={languageCode} onPage={setPage} onSwitch={(member) => void switchPersona(member)} onLogout={() => void logout()} simpleMode={simpleMode} onSimpleMode={() => setSimple(!simpleMode)} familyName={familyTitle}>
      {toast && <ToastBanner toast={toast} onClose={() => setToast(null)} />}
      {loading ? <LoadingView /> : <>
        {page === 'home' && <HomePage session={session} member={currentMember} data={data} busy={busy} languageCode={languageCode} pendingAction={pendingAction} agentResult={agentResult} onAgentText={submitAgentMessage} onAgentVoice={submitAgentVoice} onDecide={decideAction} onSwitch={switchPersona} onRespond={respondToCall} onRefresh={refresh} onError={handleError} onPage={setPage} onDismissSuggestion={dismissSuggestion} onConfirmCommitment={confirmCommitmentDraft} onCompleteCommitment={markCommitmentFulfilled} />}
        {page === 'speak' && <SpeakPage member={currentMember} data={data} languageCode={languageCode} onLanguage={setLanguage} busy={busy} agentResult={agentResult} pendingAction={pendingAction} onText={submitAgentMessage} onVoice={submitAgentVoice} onDecide={decideAction} onConfirmCommitment={confirmCommitmentDraft} />}
        {page === 'family' && <FamilyPage session={session} data={data} onInvite={() => api.createInvitation(session.token)} onError={handleError} />}
        {page === 'calls' && <CallsPage session={session} data={data} busy={busy} pendingAction={pendingAction} agentResult={agentResult} onDecide={decideAction} onRespond={respondToCall} onReschedule={proposeRevisedCall} onCancel={cancelCall} />}
        {page === 'updates' && <UpdatesPage session={session} data={data} languageCode={languageCode} busy={busy} onRefresh={refresh} onError={handleError} onSaved={notify} />}
        {page === 'availability' && <><PageIntro eyebrow="MAKE ROOM FOR EACH OTHER" title="Your weekly rhythm" description="Mark when you are busy. Confirm your calling hours and the open spaces can be considered for family calls." /><AvailabilityPlanner token={session.token} busy={busy} scheduleDraft={agentResult?.schedule_draft} onRefresh={refresh} onError={handleError} onSaved={notify} /></>}
        {page === 'promises' && <><PageIntro eyebrow="LITTLE PROMISES" title="Promises to keep" description="Remember the small follow-ups you chose to make. You decide what to confirm and when it is fulfilled." /><CommitmentsPage session={session} commitments={data.commitments} onRefresh={refresh} onError={handleError} onSaved={notify} onMakeTime={prepareCommitmentCall} /></>}
        {page === 'settings' && <SettingsPage session={session} data={data} languageCode={languageCode} onLanguage={setLanguage} busy={busy} onRefresh={refresh} onError={handleError} onSaved={notify} />}
      </>}
    </AppShell>
  )
}

export default App

type BackendStatus = 'checking' | 'waking' | 'connecting' | 'ready' | 'timeout' | 'error'

function LandingPage({ onDemo, onAuth, busy, toast, clearToast, backendStatus, backendFailure, onRetryBackend }: { onDemo: () => void; onAuth: (mode: AuthMode) => void; busy: boolean; toast: Toast | null; clearToast: () => void; backendStatus: BackendStatus; backendFailure: string; onRetryBackend: () => void }) {
  return (
    <div className="landing-page dor-landing">
      {toast && <ToastBanner toast={toast} onClose={clearToast} />}
      <BackendStatusNotice status={backendStatus} message={backendFailure} onRetry={onRetryBackend} />
      <header className="landing-nav dor-landing-nav"><Brand /><nav aria-label="Landing page"><a href="#how">Our thread</a><a href="#preview">A closer look</a></nav><div className="landing-nav-actions"><button className="text-button landing-signin" onClick={() => onAuth('login')} type="button">Log in</button><button className="button button-primary button-small" onClick={onDemo} disabled={busy} type="button">{busy ? <Spinner /> : 'Experience Dor'} <ArrowRight size={15} /></button></div></header>
      <main>
        <section className="hero-section dor-hero">
          <div className="hero-copy">
            <div className="eyebrow dor-kicker"><span /> A FAMILY COMPANION, MADE WITH CARE</div>
            <h1>Some bonds are<br />never meant to<br /><em>loosen.</em></h1>
            <p className="hero-intro">Remember the little promises. Make time for each other. Stay close, wherever life takes you.</p>
            <div className="hero-actions"><button className="button button-primary button-large" onClick={onDemo} disabled={busy} type="button">{busy ? <Spinner /> : <>Experience Dor <ArrowRight size={17} /></>}</button><button className="button button-plain" type="button" onClick={() => onAuth('register')}>Create your family space</button></div>
            <div className="hero-proof"><span className="thread-proof"><ThreadLogo title="" /></span><span>Powered by Sarvam AI · Built for the moments between calls.</span></div>
          </div>
          <div className="dor-thread-scene" aria-label="An orange thread flowing between two points">
            <div className="thread-scene-orbit" />
            <svg className="hero-thread" viewBox="0 0 620 500" fill="none" aria-hidden="true"><path d="M24 335C86 304 97 130 180 140c80 10 39 213 135 228 96 15 107-216 191-213 52 2 65 77 90 101" /><path d="M24 335C86 304 97 130 180 140c80 10 39 213 135 228 96 15 107-216 191-213 52 2 65 77 90 101" className="hero-thread-highlight" /></svg>
            <span className="thread-node thread-node-one"><i /> A promise remembered</span><span className="thread-node thread-node-two"><i /> A moment made</span>
            <article className="preview-float promise-float"><span className="preview-label">LITTLE PROMISES</span><b>You said you’d call Mani.</b><small>Tomorrow evening · yours to confirm</small></article>
            <article className="preview-float call-float"><span className="preview-label">UNSPOKEN MOMENTS</span><b>There’s a time for both of you.</b><small>Nothing is sent without your say.</small></article>
          </div>
        </section>
        <section className="dor-preview-section" id="preview"><div className="preview-heading"><span className="eyebrow">A CLOSER LOOK</span><h2>A little more room for what matters.</h2><p>Illustrative preview · every real moment comes from your family’s own circle.</p></div><div className="preview-product"><article className="preview-promise-card"><div className="preview-card-top"><span>Little Promises</span><span className="preview-dot" /></div><h3>You said you’d call Mani.</h3><p>Tomorrow evening</p><span className="preview-context">A small follow-through, remembered</span></article><div className="preview-connector"><ThreadLogo title="" /></div><article className="preview-invitation-card"><div className="preview-card-top"><span>Unspoken Moments</span><span>Needs your say</span></div><h3>There may be a time for both of you.</h3><p>Review a suggested moment before an invitation is sent.</p><span className="preview-approve">Review invitation <ArrowRight size={14} /></span></article></div></section>
        <section className="dor-story" id="how"><div className="story-intro"><span className="eyebrow">THE THREAD BETWEEN US</span><h2>Remember a little.<br />Make time. <em>Reconnect.</em></h2></div><div className="story-beats"><article><span>01 / REMEMBER</span><h3>Keep the little promises.</h3><p>When you choose, Dor helps hold on to the small follow-ups that matter to you.</p></article><article><span>02 / MAKE TIME</span><h3>Find room around real life.</h3><p>Shared availability can reveal a moment that works for both people.</p></article><article><span>03 / RECONNECT</span><h3>Turn good intentions into conversation.</h3><p>Review the invitation. Your family member chooses whether to accept.</p></article></div></section>
        <section className="dor-privacy" id="privacy"><ThreadLogo title="" /><div><span className="eyebrow">PRIVATE BY DESIGN</span><h2>Your family stays your family.</h2><p>Every family has its own private circle. Nothing is sent, saved or confirmed on your behalf.</p></div><button className="button button-primary" onClick={onDemo} disabled={busy} type="button">Experience Dor <ArrowRight size={16} /></button></section>
      </main>
      <footer className="landing-footer dor-landing-footer"><Brand /><span>The thread that keeps us close.</span><button type="button" onClick={() => onAuth('login')}>Your family space <ArrowRight size={15} /></button></footer>
    </div>
  )
}

function Brand() {
  return <div className="dor-brand"><ThreadLogo className="brand-thread" title="Dor continuous thread logo" /><span><strong>dor<span>.</span></strong><small>The thread that keeps us close.</small></span></div>
}

function AuthPage({ mode, setMode, onBack, onAuthenticated, onSubmitAction, busy, backendStatus, backendFailure, onRetryBackend }: { mode: AuthMode; setMode: (mode: AuthMode) => void; onBack: () => void; onAuthenticated: (token: string, expires: string, email: string) => Promise<void>; onSubmitAction: (action: () => Promise<void>) => void; busy: string; backendStatus: BackendStatus; backendFailure: string; onRetryBackend: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    onSubmitAction(async () => {
      const response = mode === 'login' ? await api.login(email, password) : await api.register(email, password)
      await onAuthenticated(response.access_token, response.expires_at, email.trim().toLowerCase())
    })
  }
  return <div className="auth-page"><BackendStatusNotice status={backendStatus} message={backendFailure} onRetry={onRetryBackend} /><button className="back-link" onClick={onBack} type="button">← Back to Dor</button><div className="auth-layout"><div className="auth-story"><Brand /><div className="auth-story-copy"><span className="eyebrow">A LITTLE MORE PRESENT</span><h1>Keep the<br />conversation<br /><em>close.</em></h1><p>Your family’s updates, time and moments together, in one private place.</p></div><div className="auth-story-foot"><span><LockKeyhole size={16} /> Private family circles</span><span><Heart size={16} /> Nothing sent without your say</span></div></div><div className="auth-card-wrap"><div className="auth-card"><div className="auth-card-icon"><Heart size={22} /></div><h2>{mode === 'login' ? 'Welcome back' : 'Make a little room'}</h2><p>{mode === 'login' ? 'Sign in to your family space.' : 'Create an account to start your family space.'}</p><div className="auth-tabs"><button type="button" className={mode === 'login' ? 'active' : ''} onClick={() => setMode('login')}>Sign in</button><button type="button" className={mode === 'register' ? 'active' : ''} onClick={() => setMode('register')}>Create account</button></div><form onSubmit={(event) => void submit(event)} className="form-stack"><label>Email address<input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" /></label><label>Password<input type="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} minLength={mode === 'register' ? 12 : 1} required value={password} onChange={(event) => setPassword(event.target.value)} placeholder={mode === 'register' ? 'At least 12 characters' : 'Your password'} /></label><button className="button button-primary auth-submit" disabled={busy === 'auth'} type="submit">{busy === 'auth' ? <Spinner /> : mode === 'login' ? 'Sign in' : 'Create account'} <ArrowRight size={17} /></button></form><div className="auth-divider"><span /> or <span /></div><button className="button button-soft auth-demo-button" onClick={onBack} type="button"><Users size={17} /> Looking for the live demo?</button><p className="auth-privacy"><ShieldCheck size={15} /> Your family information stays within your circle.</p></div><div className="auth-card-foot">By continuing, you agree to keep your family’s moments private.</div></div></div></div>
}

function FamilySetup({ token, email, onComplete, onBack, onError }: { token: string; email?: string; onComplete: (member: Member) => void; onBack: () => void; onError: (cause: unknown) => void }) {
  const [mode, setMode] = useState<'create' | 'join'>('create')
  const [familyName, setFamilyName] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    try {
      const member = mode === 'create' ? (await api.createFamily(token, familyName, displayName)).member : await api.redeemInvitation(token, code.trim(), displayName)
      onComplete(member)
    } catch (cause) { onError(cause) } finally { setBusy(false) }
  }
  return <div className="setup-page"><button className="back-link" onClick={onBack} type="button">← Sign out</button><div className="setup-card"><Brand /><div className="setup-heading"><span className="eyebrow">YOUR PEOPLE, YOUR SPACE</span><h1>Let’s bring your family<br />a little closer.</h1><p>{email ? `Signed in as ${email}` : 'Make a private space for the people who matter.'}</p></div><div className="auth-tabs setup-tabs"><button type="button" className={mode === 'create' ? 'active' : ''} onClick={() => setMode('create')}>Create a family</button><button type="button" className={mode === 'join' ? 'active' : ''} onClick={() => setMode('join')}>Join with an invite</button></div><form onSubmit={(event) => void submit(event)} className="form-stack"><label>Your name<input required minLength={1} maxLength={120} value={displayName} onChange={(event) => setDisplayName(event.target.value)} placeholder="How your family knows you" /></label>{mode === 'create' ? <label>Family name<input required maxLength={120} value={familyName} onChange={(event) => setFamilyName(event.target.value)} placeholder="The people you call home" /></label> : <label>Invitation code<input required minLength={32} value={code} onChange={(event) => setCode(event.target.value)} placeholder="Paste the private code you received" /></label>}<button className="button button-primary auth-submit" type="submit" disabled={busy}>{busy ? <Spinner /> : mode === 'create' ? 'Create family space' : 'Join my family'} <ArrowRight size={17} /></button></form></div></div>
}

function HomePage({ session, member, data, busy, languageCode, pendingAction, agentResult, onAgentText, onAgentVoice, onDecide, onSwitch, onRespond, onRefresh, onError, onPage, onDismissSuggestion, onConfirmCommitment, onCompleteCommitment }: {
  session: Session; member?: Member; data: FamilyData; busy: string; languageCode: string; pendingAction: PendingAction | null; agentResult: AgentResult | null;
  onAgentText: (text: string) => void; onAgentVoice: (blob: Blob, name: string) => void; onDecide: (approved: boolean) => void;
  onSwitch: (member: Member) => void; onRespond: (proposal: CallProposal, response: 'accept' | 'decline' | 'request_reschedule') => void; onRefresh: () => void; onError: (cause: unknown) => void; onPage: (page: Page) => void; onDismissSuggestion: (id: string) => void;
  onConfirmCommitment: (draft: NonNullable<AgentResult['commitment_draft']>) => void; onCompleteCommitment: (id: string) => void;
}) {
  const copy = languageCode.startsWith('hi') ? languageCopy.hi : languageCode.startsWith('mr') ? languageCopy.mr : languageCopy.en
  const [message, setMessage] = useState('')
  const [briefing, setBriefing] = useState<Briefing | null>(null)
  const [briefingBusy, setBriefingBusy] = useState(false)
  const [briefingAudioBusy, setBriefingAudioBusy] = useState(false)
  const [briefingError, setBriefingError] = useState('')
  const [selectedCommitmentTarget, setSelectedCommitmentTarget] = useState('')
  useEffect(() => setSelectedCommitmentTarget(agentResult?.commitment_draft?.target_name || ''), [agentResult])
  const target = otherMember(data.members, member?.id)
  const pendingIncoming = data.incoming.filter((proposal) => proposal.status === 'proposed')
  const confirmed = [...data.outgoing, ...data.incoming].filter((proposal) => proposal.status === 'confirmed')
  const uniqueConfirmed = [...new Map(confirmed.map((proposal) => [proposal.id, proposal])).values()]
  const callStep = pendingAction ? 1 : data.outgoing.some((proposal) => proposal.status === 'proposed') ? 2 : pendingIncoming.length ? 3 : uniqueConfirmed.length ? 4 : 0
  const firstEvent = data.events.find((event) => new Date(event.starts_at).valueOf() > Date.now())
  const name = member?.display_name || 'Family'
  const commitmentDraft = agentResult?.commitment_draft
  const commitmentOptions = commitmentDraft?.target_candidates?.length
    ? commitmentDraft.target_candidates
    : data.members.filter((person) => person.active && person.id !== member?.id).map((person) => ({ id: person.id, display_name: person.display_name }))

  async function createBriefing() {
    setBriefingBusy(true)
    setBriefingError('')
    try { setBriefing(await api.briefing.get(session.token, languageCode)) } catch (cause) { if (cause instanceof ExpiredSessionError) onError(cause); else setBriefingError(cause instanceof Error ? cause.message : 'Could not create your briefing.') } finally { setBriefingBusy(false) }
  }
  async function createBriefingAudio() {
    setBriefingAudioBusy(true)
    setBriefingError('')
    try { setBriefing(await api.briefing.audio(session.token, languageCode)) } catch (cause) { if (cause instanceof ExpiredSessionError) onError(cause); else setBriefingError(cause instanceof Error ? cause.message : 'Could not create audio.') } finally { setBriefingAudioBusy(false) }
  }
  function submitText(event: FormEvent) {
    event.preventDefault()
    if (!message.trim() || busy) return
    onAgentText(message)
  }

  return <div className="page-enter">
    <div className="welcome-row"><div><div className="eyebrow"><span className="eyebrow-line" /> {formatDate(new Date().toISOString(), { weekday: 'long', month: 'long', day: 'numeric' }).toUpperCase()}</div><h1>{copy.hello}, {name}.</h1><p className="muted-lead">Your family is never far from a little hello.</p></div><button className="round-refresh" type="button" onClick={onRefresh} aria-label="Refresh family information"><RefreshCw size={17} /></button></div>
    <div className="dashboard-grid">
      <div className="dashboard-main-column">
        <section className="call-invitation-card">
          <div className="call-card-top"><span className="call-kicker"><Heart size={14} fill="currentColor" /> UN-SPOKEN MOMENTS</span><span className="soft-badge"><span className="live-spark" /> A little nudge</span></div>
          <div className="call-card-title-row"><div><h2>Someone’s on your mind?</h2><p>We’ll help find a time that works for you both.</p></div><div className="call-illustration"><span className="call-person call-person-one">{initials(name)}</span><span className="call-illustration-heart"><Heart size={18} fill="currentColor" /></span><span className="call-person call-person-two">{initials(target?.display_name || 'R')}</span></div></div>
          <div className="call-composer"><form onSubmit={submitText}><textarea aria-label="Tell Dor who you would like to call" value={message} onChange={(event) => setMessage(event.target.value)} placeholder={target ? `“I’d like to talk to ${target.display_name}…”` : 'Tell us who you would like to call…'} rows={2} maxLength={10000} disabled={Boolean(busy)} /><div className="composer-footer"><div className="composer-voice"><VoiceRecorder onRecorded={onAgentVoice} disabled={Boolean(busy)} label="Or say it out loud" /></div><button className="button button-primary send-button" type="submit" disabled={!message.trim() || Boolean(busy)}>{busy === 'agent' || busy === 'agent-voice' ? <><Spinner /> Finding a moment</> : <>Find a moment <ArrowRight size={16} /></>}</button></div></form></div>
          {(agentResult || pendingAction) && <div className="agent-reply" aria-live="polite"><span className="reply-orb"><Heart size={15} /></span><div><p>{agentResult?.transcript && <span className="transcript-label">I heard: “{agentResult.transcript}”</span>}{agentResult?.response_text}</p>{agentResult?.schedule_draft && <button type="button" className="button button-soft button-small" onClick={() => onPage('availability')}>Review busy-time draft</button>}{commitmentDraft && <div className="commitment-review"><b>{commitmentDraft.description}</b><label className="commitment-target-label">Who is it for?<select aria-label="Choose the family member for this promise" value={selectedCommitmentTarget} onChange={(event) => setSelectedCommitmentTarget(event.target.value)}><option value="">Choose a family member</option>{commitmentOptions.map((person) => <option key={person.id} value={person.display_name}>{person.display_name}</option>)}</select></label>{commitmentDraft.source_event_title && <small>After {commitmentDraft.source_event_title}</small>}{commitmentDraft.due_at && <small className="commitment-due-preview">Due {formatDate(commitmentDraft.due_at, { weekday: 'long', month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short' })}</small>}{!commitmentDraft.due_at && commitmentDraft.time_reference && <small>Requested for {commitmentDraft.time_reference}. Please confirm the date and time before saving.</small>}<button type="button" className="button button-primary button-small" disabled={!selectedCommitmentTarget || Boolean(busy)} onClick={() => onConfirmCommitment({ ...commitmentDraft, target_name: selectedCommitmentTarget })}>{busy === 'commitment-confirm' ? <Spinner/> : <Check size={14}/>} Confirm and save</button></div>}{agentResult?.completion_candidates?.map((item) => <div className="commitment-review" key={item.id}><b>{item.description}</b><button type="button" className="button button-soft button-small" disabled={Boolean(busy)} onClick={() => onCompleteCommitment(item.id)}><Check size={14}/> Mark fulfilled</button></div>)}{agentResult?.commitment_items?.map((item) => <div className="commitment-inline" key={item.id}><b>{item.description}</b><small>{item.status}{item.due_at ? ` · ${formatDate(item.due_at)}` : ''}</small></div>)}{agentResult?.trace?.length ? <details className="developer-trace"><summary>Optional developer trace</summary><pre>{JSON.stringify({ classification: agentResult.classification, trace: agentResult.trace }, null, 2)}</pre></details> : null}{agentResult?.response_audio_base64 && <AudioPlayer encoded={agentResult.response_audio_base64} mime={agentResult.response_audio_mime_type || 'audio/wav'} label="Hear the reply" />}</div></div>}
          {pendingAction && <div className="approval-card"><div className="approval-heading"><span className="approval-icon"><CalendarClock size={19} /></span><div><strong>Here’s a time you could share.</strong><span>Nothing has been sent yet.</span></div><span className="awaiting-chip">Needs your say</span></div><div className="proposed-details"><div className="proposed-avatars"><span className="avatar avatar-sage">{initials(name)}</span><Heart size={15} fill="currentColor" /><span className="avatar avatar-terra">{initials(pendingAction.target_name)}</span></div><div><b>{formatDate(pendingAction.starts_at, { weekday: 'long', month: 'long', day: 'numeric' })} · {formatTime(pendingAction.starts_at)}</b><span>{pendingAction.duration_minutes} minutes with {pendingAction.target_name}</span></div></div>{pendingAction.conversation_starter && <div className="starter-note"><Sparkles size={15} /><span>A way to begin: <i>“{pendingAction.conversation_starter}”</i></span></div>}<div className="approval-actions"><button className="button button-primary" onClick={() => onDecide(true)} disabled={Boolean(busy)} type="button">{busy === 'approve' ? <Spinner /> : <Check size={17} />} Approve invitation</button><button className="button button-quiet" onClick={() => onDecide(false)} disabled={Boolean(busy)} type="button">No, thank you</button></div></div>}
        </section>

        {session.kind === 'demo' && <DemoGuide step={callStep} member={member} members={data.members} outgoing={data.outgoing} incoming={data.incoming} confirmed={uniqueConfirmed} busy={busy} onSwitch={onSwitch} onRespond={onRespond} />}

        <section className="dashboard-section briefing-card"><div className="section-head"><div><div className="eyebrow"><span className="eyebrow-line" /> A MOMENT FROM HOME</div><h2>Your family, lately</h2></div><span className="briefing-leaf"><Flower2 size={24} /></span></div>{briefing ? <div className="briefing-result">{briefing.lines.length ? briefing.lines.map((line, index) => <p key={line.source_ids[0] || index}><span>{index + 1}</span>{line.text}</p>) : <p className="empty-copy">There are no recent family notes to gather yet.</p>}{briefing.conversation_starters.map((line) => <div className="briefing-starter" key={line.source_ids[0]}><Sparkles size={15} /><span>{line.text}</span></div>)}{briefing.audio_base64 && <AudioPlayer encoded={briefing.audio_base64} mime={briefing.audio_mime_type || 'audio/wav'} label="Listen to your family briefing" />}</div> : <div className="briefing-empty"><div className="briefing-empty-icon"><AudioLines size={20} /></div><div><strong>A few family moments, gathered for you.</strong><p>This uses the family’s approved updates and events.</p></div><div className="briefing-buttons"><button className="button button-soft" type="button" onClick={() => void createBriefing()} disabled={briefingBusy || briefingAudioBusy}>{briefingBusy ? <Spinner /> : <Sparkles size={16} />} Create briefing</button><button className="button button-soft" type="button" onClick={() => void createBriefingAudio()} disabled={briefingBusy || briefingAudioBusy}>{briefingAudioBusy ? <Spinner /> : <Headphones size={16} />} Listen</button></div></div>}{briefingError && <p className="field-error">{briefingError}</p>}</section>

        <section className="dashboard-section updates-preview"><div className="section-head"><div><div className="eyebrow"><span className="eyebrow-line" /> THE LITTLE THINGS</div><h2>From around the family</h2></div><button className="text-button" onClick={() => onPage('updates')} type="button">See all <ArrowRight size={15} /></button></div>{data.updates.length ? <div className="update-preview-list">{data.updates.slice(0, 2).map((update, index) => { const author = data.members.find((item) => item.id === update.author_id); return <div className="update-preview" key={update.id}><span className={`avatar ${avatarTone(index)}`}>{initials(author?.display_name || 'Family')}</span><div><p>{update.content}</p><small>{author?.display_name || 'A family member'} · {formatDate(update.created_at, { month: 'short', day: 'numeric' })}</small></div><Sprout size={16} className="update-sprout" /></div> })}</div> : <div className="empty-inline"><Sprout size={17} /><span>No family updates shared yet.</span></div>}</section>
      </div>
      <aside className="dashboard-side-column">
        <section className="family-card"><div className="family-card-heading"><div><div className="eyebrow">YOUR CIRCLE</div><h3>{data.family?.name || 'Your family'}</h3></div><span className="circle-heart"><Heart size={16} fill="currentColor" /></span></div><div className="family-avatar-row">{data.members.slice(0, 4).map((person, index) => <span key={person.id} className={`avatar ${avatarTone(index)}`} title={person.display_name}>{initials(person.display_name)}</span>)}<span className="family-count">{data.members.length} people<br />in your circle</span></div><button className="family-link" type="button" onClick={() => onPage('family')}>A little peek at everyone <ChevronRight size={16} /></button></section>
        <section className="next-moment-card"><div className="eyebrow"><CalendarDays size={14} /> AHEAD AT HOME</div>{firstEvent ? <><div className="event-date-tile"><span>{new Date(firstEvent.starts_at).toLocaleDateString(undefined, { month: 'short' }).toUpperCase()}</span><b>{new Date(firstEvent.starts_at).getDate()}</b></div><h3>{firstEvent.title}</h3><p>{formatDate(firstEvent.starts_at, { weekday: 'long', month: 'long', day: 'numeric' })}</p></> : <><div className="event-date-tile quiet"><CalendarDays size={22} /></div><h3>No dates coming up</h3><p>When your family shares a moment, it’ll find a place here.</p></>}</section>
        {uniqueConfirmed.length > 0 && <section className="confirmed-call-card"><div className="eyebrow"><CheckCircle2 size={14} /> A MOMENT TO LOOK FORWARD TO</div>{uniqueConfirmed.slice(0, 2).map((call) => { const other = data.members.find((person) => person.id === (call.requester_id === member?.id ? call.target_id : call.requester_id)); return <div className="confirmed-call" key={call.id}><span className="avatar avatar-sage">{initials(other?.display_name || 'F')}</span><div><b>Call with {other?.display_name || 'family'}</b><small>{formatDate(call.proposed_at)} · {formatTime(call.proposed_at)}</small></div><Check size={16} /></div> })}</section>}
        <section className="suggestions-card"><div className="side-section-heading"><div><div className="eyebrow"><Sparkles size={13} /> A GENTLE NUDGE</div><h3>For a little later</h3></div></div>{data.suggestions.length ? data.suggestions.slice(0, 2).map((suggestion) => <div className="suggestion-item" key={suggestion.id}><span className="suggestion-spark"><Heart size={15} /></span><div><b>{suggestion.title}</b><p>{suggestion.message}</p><button className="suggestion-dismiss" type="button" disabled={Boolean(busy)} onClick={() => onDismissSuggestion(suggestion.id)}>Not now</button></div></div>) : <p className="side-empty">Nothing waiting for you right now. That’s okay, too.</p>}</section>
        <section className="promises-teaser"><div className="eyebrow"><Heart size={13}/> LITTLE PROMISES</div><h3>Small things you said you’d do</h3>{data.commitments.filter((item) => item.status === 'pending').slice(0, 2).map((item) => <p key={item.id}>{item.description}{item.is_overdue ? ' · overdue' : item.is_due ? ' · due now' : ''}</p>)}<button type="button" className="family-link" onClick={() => onPage('promises')}>See all promises <ArrowRight size={14}/></button></section>
        <section className="privacy-note"><span><ShieldCheck size={18} /></span><p><b>Your words stay yours.</b><br />Voice notes aren’t saved or shared with family members.</p></section>
      </aside>
    </div>
  </div>
}

function SpeakPage({ member, data, languageCode, onLanguage, busy, agentResult, pendingAction, onText, onVoice, onDecide, onConfirmCommitment }: {
  member?: Member; data: FamilyData; languageCode: string; onLanguage: (code: string) => void; busy: string
  agentResult: AgentResult | null; pendingAction: PendingAction | null; onText: (text: string) => void
  onVoice: (blob: Blob, name: string) => void; onDecide: (approved: boolean) => void
  onConfirmCommitment: (draft: NonNullable<AgentResult['commitment_draft']>) => void
}) {
  const [message, setMessage] = useState('')
  const [targetName, setTargetName] = useState('')
  useEffect(() => setTargetName(agentResult?.commitment_draft?.target_name || ''), [agentResult])
  const options = agentResult?.commitment_draft?.target_candidates?.length
    ? agentResult.commitment_draft.target_candidates
    : data.members.filter((person) => person.active && person.id !== member?.id).map((person) => ({ id: person.id, display_name: person.display_name }))
  function submit(event: FormEvent) { event.preventDefault(); if (!message.trim() || busy) return; onText(message.trim()); setMessage('') }
  return <div className="page-enter speak-page">
    <header className="speak-heading"><span className="eyebrow">A QUIET MOMENT, JUST FOR YOU</span><h1>Speak to Dor.</h1><p>Speak in the language that feels like home.</p></header>
    <section className={`voice-room ${busy === 'agent-voice' ? 'processing' : ''}`} aria-label="Voice assistant">
      <div className="voice-orb-wrap"><span className="voice-orb-halo" /><span className="voice-orb"><ThreadLogo title="Dor thread" /></span></div>
      <h2>{busy === 'agent-voice' ? 'Let me listen to that.' : 'Someone on your mind?'}</h2>
      <p>{busy === 'agent-voice' ? 'I’m putting your words together.' : 'Tap the microphone and say what’s on your mind.'}</p>
      <VoiceRecorder onRecorded={onVoice} disabled={Boolean(busy)} label="Tap to speak" />
      <label className="speak-language">Your language<select value={languageCode} onChange={(event) => onLanguage(event.target.value)} disabled={Boolean(busy)}>{data.languages.filter((language) => language.configured).map((language) => <option key={language.code} value={language.code}>{language.name}</option>)}</select></label>
    </section>
    <form className="speak-text-fallback" onSubmit={submit}><label htmlFor="speak-message">Prefer to type?</label><div><input id="speak-message" value={message} onChange={(event) => setMessage(event.target.value)} placeholder="Write it in your own words" maxLength={10000} disabled={Boolean(busy)} /><button className="button button-primary" type="submit" disabled={!message.trim() || Boolean(busy)}>{busy === 'agent' ? <Spinner /> : <>Send <ArrowRight size={15} /></>}</button></div></form>
    {(agentResult || pendingAction) && <section className="speak-response" aria-live="polite"><span className="eyebrow">YOUR CONVERSATION</span>{agentResult?.transcript && <p className="speak-transcript">“{agentResult.transcript}”</p>}{agentResult?.response_text && <p>{agentResult.response_text}</p>}{agentResult?.response_audio_base64 && <AudioPlayer encoded={agentResult.response_audio_base64} mime={agentResult.response_audio_mime_type || 'audio/wav'} label="Listen to Dor" />}
      {pendingAction && <div className="speak-confirmation"><span className="eyebrow">NEEDS YOUR SAY</span><h3>Invite {pendingAction.target_name}?</h3><p>{formatDate(pendingAction.starts_at, { weekday: 'long', month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit' })} · {pendingAction.duration_minutes} minutes</p>{pendingAction.conversation_starter && <blockquote>{pendingAction.conversation_starter}</blockquote>}<div><button className="button button-primary" type="button" disabled={Boolean(busy)} onClick={() => onDecide(true)}>Approve invitation</button><button className="button button-quiet" type="button" disabled={Boolean(busy)} onClick={() => onDecide(false)}>Not now</button></div></div>}
      {agentResult?.commitment_draft && <div className="speak-confirmation"><span className="eyebrow">LITTLE PROMISE</span><h3>{agentResult.commitment_draft.description}</h3><label className="commitment-target-label">Who is it for?<select value={targetName} onChange={(event) => setTargetName(event.target.value)}><option value="">Choose a family member</option>{options.map((person) => <option key={person.id} value={person.display_name}>{person.display_name}</option>)}</select></label>{agentResult.commitment_draft.due_at && <p>Due {formatDate(agentResult.commitment_draft.due_at, { weekday: 'long', month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short' })}</p>}<button className="button button-primary" type="button" disabled={!targetName || Boolean(busy)} onClick={() => onConfirmCommitment({ ...agentResult.commitment_draft!, target_name: targetName })}>Review and save promise</button></div>}
      {agentResult?.trace?.length ? <details className="developer-trace"><summary>Optional developer trace</summary><pre>{JSON.stringify({ classification: agentResult.classification, trace: agentResult.trace }, null, 2)}</pre></details> : null}
    </section>}
    <p className="speak-privacy"><Heart size={14} /> Your voice note is used for this request and isn’t saved to the family feed.</p>
  </div>
}

function DemoGuide({ step, member, members, outgoing, incoming, confirmed, busy, onSwitch, onRespond }: { step: number; member?: Member; members: Member[]; outgoing: CallProposal[]; incoming: CallProposal[]; confirmed: CallProposal[]; busy: string; onSwitch: (member: Member) => void; onRespond: (proposal: CallProposal, response: 'accept' | 'decline' | 'request_reschedule') => void }) {
  const targetName = step === 2 ? outgoing.find((item) => item.status === 'proposed')?.target_id : undefined
  const incomingProposal = incoming.find((item) => item.status === 'proposed')
  const target = targetName ? members.find((item) => item.id === targetName) : members.find((item) => item.display_name === 'Ravi')
  const steps = [
    { title: 'Asha asks to talk', sub: 'Voice or text, in her own words' },
    { title: 'Asha reviews the time', sub: 'A gentle suggestion, never an automatic call' },
    { title: 'Ravi gets the invitation', sub: 'Only after Asha approves' },
    { title: 'Ravi decides', sub: 'Accept, decline, or ask to reschedule' },
    { title: 'The call is confirmed', sub: 'A moment for the two of them' },
  ]
  const active = confirmed.length ? 4 : incomingProposal ? 3 : outgoing.some((item) => item.status === 'proposed') ? 2 : step >= 1 ? 1 : 0
  return <section className="demo-guide-card"><div className="guide-top"><span className="guide-symbol"><Heart size={16} fill="currentColor" /></span><span className="eyebrow">FOLLOW THE MOMENT</span><span className="guide-count">{Math.min(active + 1, 5)} <i>of</i> 5</span></div><div className="guide-content"><div className="guide-copy"><h3>{steps[active].title}</h3><p>{steps[active].sub}</p>{active === 2 && target && member?.display_name !== target.display_name && <button className="button button-primary button-small" type="button" onClick={() => onSwitch(target)} disabled={Boolean(busy)}>Switch to {target.display_name} <ArrowRight size={15} /></button>}{active === 3 && incomingProposal && <div className="guide-actions"><button className="button button-primary button-small" type="button" onClick={() => onRespond(incomingProposal, 'accept')} disabled={Boolean(busy)}>{busy.startsWith('proposal-') ? <Spinner /> : <Check size={15} />} Accept invitation</button><button className="button button-quiet button-small" type="button" onClick={() => onRespond(incomingProposal, 'request_reschedule')} disabled={Boolean(busy)}>Find another time</button></div>}{active === 4 && <p className="guide-confirmed"><CheckCircle2 size={16} /> A real invitation was accepted.</p>}</div><div className="guide-step-list">{steps.map((item, index) => <div className={`guide-step ${index < active ? 'complete' : ''} ${index === active ? 'current' : ''}`} key={item.title}><span>{index < active ? <Check size={13} /> : String(index + 1).padStart(2, '0')}</span><b>{item.title}</b></div>)}</div></div><div className="guide-progress"><span style={{ width: `${Math.max(8, ((active + 1) / steps.length) * 100)}%` }} /></div></section>
}

function FamilyPage({ session, data, onInvite, onError }: { session: Session; data: FamilyData; onInvite: () => Promise<FamilyInvitation>; onError: (cause: unknown) => void }) {
  const [showDetails, setShowDetails] = useState(false)
  const [invitation, setInvitation] = useState<FamilyInvitation | null>(null)
  const [inviteBusy, setInviteBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [copyHelp, setCopyHelp] = useState('')
  async function createInvitation() {
    if (inviteBusy) return
    setInviteBusy(true)
    setInvitation(null)
    setCopyHelp('')
    try { setInvitation(await onInvite()) } catch (cause) { onError(cause) } finally { setInviteBusy(false) }
  }
  async function copyInvitation() {
    if (!invitation) return
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard is unavailable')
      await navigator.clipboard.writeText(invitation.code)
      setCopied(true)
      setCopyHelp('Code copied. Share it privately with one family member.')
    } catch {
      setCopied(false)
      setCopyHelp('Automatic copy is unavailable. Select the code above and copy it manually.')
    }
  }
  return <div className="page-enter"><PageIntro eyebrow="THE PEOPLE WHO MAKE YOU, YOU" title={data.family?.name || 'Your family'} description="A private circle for the notes, plans and little moments you share." action={session.kind === 'account' && data.members.find((item) => item.id === session.memberId)?.role === 'admin' ? <button className="button button-primary button-small" type="button" disabled={inviteBusy} onClick={() => void createInvitation()}>{inviteBusy ? <Spinner /> : <Plus size={16} />} Invite family</button> : undefined} />
    {invitation && <div className="invite-backdrop" role="presentation"><section className="invite-dialog" role="dialog" aria-modal="true" aria-labelledby="invite-title"><button className="invite-close" type="button" onClick={() => setInvitation(null)} aria-label="Close invitation">×</button><span className="invite-emblem"><Users size={19} /></span><div className="eyebrow">A PRIVATE INVITATION</div><h2 id="invite-title">Bring one more person in.</h2><p>This one-use code is ready. Dor does not send it by email or text; share it privately with your family member so they can join.</p><label className="invite-code-label" htmlFor="family-invite-code">Invitation code</label><input id="family-invite-code" className="invite-code-input" value={invitation.code} readOnly onFocus={(event) => event.currentTarget.select()} onClick={(event) => event.currentTarget.select()} /><button className="button button-primary invite-copy-button" type="button" onClick={() => void copyInvitation()}><ClipboardCheck size={16} /> {copied ? 'Copied' : 'Copy invitation code'}</button>{copyHelp && <p className="invite-copy-help" role="status">{copyHelp}</p>}<p className="invite-expiry">Expires {formatDate(invitation.expires_at, { month: 'long', day: 'numeric' })} at {formatTime(invitation.expires_at)}. The code can be used once.</p></section></div>}
    <section className="family-people-grid">{data.members.map((member, index) => <article className="person-card" key={member.id}><div className={`person-portrait ${avatarTone(index)}`}><span>{initials(member.display_name)}</span><div className="portrait-flower"><Flower2 size={26} /></div></div><div className="person-card-info"><div><h3>{member.display_name}</h3><span className="person-role">{member.id === session.memberId ? 'You, right here' : member.role === 'admin' ? 'Family admin' : 'Family member'}</span></div>{member.id === session.memberId && <BadgeCheck size={18} className="verified-icon" />}</div><p className="person-card-note">{member.id === session.memberId ? 'A voice your family knows by heart.' : `A little closer to ${member.display_name}, every day.`}</p></article>)}</section>
    <div className="family-two-col"><section className="paper-card"><CardHeading eyebrow="WHAT'S HAPPENING" title="Coming up" icon={<CalendarDays size={19} />} />{data.events.length ? <div className="event-list">{data.events.map((event) => <div key={event.id} className="event-row"><span className="event-date-chip"><b>{new Date(event.starts_at).getDate()}</b><small>{new Date(event.starts_at).toLocaleDateString(undefined, { month: 'short' })}</small></span><div><b>{event.title}</b><p>{formatDate(event.starts_at, { weekday: 'long', month: 'long', day: 'numeric' })}{event.ends_at ? ` · until ${formatTime(event.ends_at)}` : ''}</p></div></div>)}</div> : <EmptyMessage icon={<CalendarDays size={18} />} title="No family dates yet" text="Shared family events will appear here." />}</section><section className="paper-card"><CardHeading eyebrow="ALWAYS IN YOUR CIRCLE" title="Recent notes" icon={<Sprout size={19} />} />{data.updates.length ? <div className="event-list">{data.updates.slice(0, 5).map((update) => { const author = data.members.find((item) => item.id === update.author_id); return <div key={update.id} className="event-row update-row"><span className={`avatar avatar-mini ${avatarTone(data.members.indexOf(author || data.members[0]))}`}>{initials(author?.display_name || 'G')}</span><div><b>{author?.display_name || 'A family member'}</b><p>{update.content}</p><small>{formatDate(update.created_at, { month: 'short', day: 'numeric' })}</small></div></div> })}</div> : <EmptyMessage icon={<Heart size={18} />} title="Your family story starts here" text="Share a little update in your own words." />}</section></div>
    {session.kind === 'demo' && <section className="demo-persona-info"><span className="guide-symbol"><Users size={17} /></span><div><b>A little note about this live demo</b><p>Every demo session has its own synthetic family. Switching personas only changes who you’re viewing inside this family.</p></div><button className="text-button" type="button" onClick={() => setShowDetails((value) => !value)}>{showDetails ? 'Less' : 'More'}</button>{showDetails && <p className="demo-details">These family notes and call times came from the Dor backend for this demo session. You can end the demo from the account menu at any time.</p>}</section>}
  </div>
}

function CallsPage({ session, data, busy, pendingAction, agentResult, onDecide, onRespond, onReschedule, onCancel }: {
  session: Session; data: FamilyData; busy: string; pendingAction: PendingAction | null; agentResult: AgentResult | null
  onDecide: (approved: boolean) => void
  onRespond: (proposal: CallProposal, response: 'accept' | 'decline' | 'request_reschedule') => void
  onReschedule: (proposal: CallProposal, message: string) => void
  onCancel: (proposal: CallProposal) => void
}) {
  const unique = [...new Map([...data.incoming, ...data.outgoing].map((proposal) => [proposal.id, proposal])).values()]
  const upcoming = unique.filter((proposal) => proposal.status === 'confirmed' && proposal.proposed_at && new Date(proposal.proposed_at).valueOf() > Date.now())
  const waiting = unique.filter((proposal) => proposal.status === 'reschedule_requested' || (proposal.status === 'proposed' && proposal.proposed_at && new Date(proposal.proposed_at).valueOf() > Date.now()))
  const past = unique.filter((proposal) => !upcoming.includes(proposal) && !waiting.includes(proposal))
  const hasAnything = unique.length > 0 || Boolean(pendingAction)
  return <div className="page-enter calls-page-content">
    <PageIntro eyebrow="A LITTLE TIME, TOGETHER" title="Calls" description="A shared time is only confirmed when both people are ready." />
    {pendingAction && <section className="paper-card calls-pending"><CardHeading eyebrow="YOUR REVIEW" title={pendingAction.reschedule_of_id ? 'Review a revised time' : 'One invitation is waiting'} icon={<CalendarClock size={19} />} /><ProposalTime startsAt={pendingAction.starts_at} /><p>Invite {pendingAction.target_name} for {pendingAction.duration_minutes} minutes Nothing is sent until you approve.</p>{agentResult?.response_text && <p className="proposal-footnote">{agentResult.response_text}</p>}{pendingAction.conversation_starter && <blockquote className="starter-quote">“{pendingAction.conversation_starter}”</blockquote>}<div className="inline-actions"><button className="button button-primary button-small" onClick={() => onDecide(true)} disabled={Boolean(busy)} type="button">{busy === 'approve' ? <Spinner /> : <Check size={16} />} Approve invitation</button><button className="button button-quiet button-small" onClick={() => onDecide(false)} disabled={Boolean(busy)} type="button">No, thank you</button></div></section>}
    {upcoming.length > 0 && <section className="calls-section"><div className="calls-section-heading"><div className="eyebrow">A MOMENT TO LOOK FORWARD TO</div><h2>Upcoming calls</h2></div><div className="calls-card-grid">{upcoming.map((proposal) => <ProposalLifecycleCard key={proposal.id} proposal={proposal} members={data.members} currentMemberId={session.memberId} busy={busy} onRespond={onRespond} onReschedule={onReschedule} onCancel={onCancel} />)}</div></section>}
    {waiting.length > 0 && <section className="calls-section"><div className="calls-section-heading"><div className="eyebrow">A LITTLE MORE TO SETTLE</div><h2>Invitations needing action</h2></div><div className="calls-card-grid">{waiting.map((proposal) => <ProposalLifecycleCard key={proposal.id} proposal={proposal} members={data.members} currentMemberId={session.memberId} busy={busy} onRespond={onRespond} onReschedule={onReschedule} onCancel={onCancel} />)}</div></section>}
    {past.length > 0 && <section className="calls-section"><div className="calls-section-heading"><div className="eyebrow">KEPT FOR CONTEXT</div><h2>Past invitations</h2></div><div className="calls-card-grid">{past.map((proposal) => <ProposalLifecycleCard key={proposal.id} proposal={proposal} members={data.members} currentMemberId={session.memberId} busy={busy} onRespond={onRespond} onReschedule={onReschedule} onCancel={onCancel} />)}</div></section>}
    {!hasAnything && <section className="calls-empty paper-card"><span className="calls-empty-icon"><Heart size={24} /></span><h2>No invitations just now</h2><p>When someone comes to mind, Dor can help find a time that works for you both.</p></section>}
  </div>
}

function ProposalLifecycleCard({ proposal, members, currentMemberId, busy, onRespond, onReschedule, onCancel }: {
  proposal: CallProposal; members: Member[]; currentMemberId?: string; busy: string
  onRespond: (proposal: CallProposal, response: 'accept' | 'decline' | 'request_reschedule') => void
  onReschedule: (proposal: CallProposal, message: string) => void
  onCancel: (proposal: CallProposal) => void
}) {
  const [preferredAt, setPreferredAt] = useState('')
  const [cancelPrompt, setCancelPrompt] = useState(false)
  const incoming = proposal.target_id === currentMemberId
  const personId = incoming ? proposal.requester_id : proposal.target_id
  const person = members.find((member) => member.id === personId)
  const personName = person?.display_name || 'your family member'
  const isFuture = Boolean(proposal.proposed_at && new Date(proposal.proposed_at).valueOf() > Date.now())
  const statusLabel: Record<CallProposal['status'], string> = {
    proposed: incoming ? 'Needs your reply' : `Waiting for ${personName}`,
    confirmed: 'Confirmed',
    declined: 'Declined',
    reschedule_requested: 'New time requested',
    superseded: 'Replaced by a revised invitation',
    cancelled: 'Cancelled',
  }
  const heading = proposal.status === 'declined' ? 'This invitation was declined.'
    : proposal.status === 'cancelled' ? 'This call was cancelled.'
      : proposal.status === 'superseded' ? 'A revised invitation replaced this one.'
        : proposal.status === 'confirmed' ? `Your call with ${personName} is confirmed.`
          : proposal.status === 'reschedule_requested' ? 'A new time is needed for this invitation.'
            : incoming ? `${personName} would love to talk.` : `Your invitation is waiting for ${personName}.`
  const submitRevisedTime = (event: FormEvent) => {
    event.preventDefault()
    if (!preferredAt || busy) return
    onReschedule(proposal, `I would like to have a 15-minute call with ${personName} on ${preferredAt.replace('T', ' at ')}.`)
  }
  return <article className="proposal-card">
    <div className="proposal-card-top"><span className={`status-pill status-${proposal.status}`}>{statusLabel[proposal.status]}</span><span className={`avatar avatar-mini ${avatarTone(Math.max(0, members.findIndex((item) => item.id === personId)))}`}>{initials(personName)}</span></div>
    <h3>{heading}</h3>
    {proposal.proposed_at && <div className="proposal-time"><CalendarDays size={16} /><span>{formatDate(proposal.proposed_at, { weekday: 'long', month: 'long', day: 'numeric' })}<b>{formatTime(proposal.proposed_at)} · {proposal.duration_minutes || 15} min</b></span></div>}
    {proposal.reschedule_of_id && <p className="proposal-footnote">This is a revised invitation; the earlier invitation remains in the history.</p>}
    {proposal.status === 'confirmed' && isFuture && <div className="confirmed-line"><CheckCircle2 size={16} /> Confirmed with your family <CallCountdown startsAt={proposal.proposed_at} /></div>}
    {proposal.status === 'proposed' && incoming && <div className="proposal-actions"><button className="button button-primary button-small" type="button" disabled={Boolean(busy)} onClick={() => onRespond(proposal, 'accept')}>{busy === `proposal-${proposal.id}` ? <Spinner /> : <Check size={15} />} Accept</button><button className="button button-soft button-small" type="button" disabled={Boolean(busy)} onClick={() => onRespond(proposal, 'request_reschedule')}>Find another time</button><button className="button text-button button-small" type="button" disabled={Boolean(busy)} onClick={() => onRespond(proposal, 'decline')}>Decline</button></div>}
    {proposal.status === 'proposed' && !incoming && <p className="proposal-footnote">Waiting for {personName} to accept, decline, or ask for another time.</p>}
    {proposal.status === 'reschedule_requested' && <><p className="proposal-footnote">{incoming ? isFuture ? 'You asked to reschedule. Suggest a time, or accept the original if it still works.' : 'You asked to reschedule. Suggest a new time; the original time has passed.' : `${personName} asked for another time. You can suggest one here.`}</p><form className="reschedule-form" onSubmit={submitRevisedTime}><label>Suggest a time in the family timezone<input type="datetime-local" required value={preferredAt} onChange={(event) => setPreferredAt(event.target.value)} /></label><button className="button button-soft button-small" type="submit" disabled={!preferredAt || Boolean(busy)}>{busy === `reschedule-${proposal.id}` ? <Spinner /> : <CalendarClock size={15} />}{incoming ? 'Suggest another time' : 'Propose a new time'}</button></form>{incoming && <div className="proposal-actions">{isFuture && <button className="button button-primary button-small" type="button" disabled={Boolean(busy)} onClick={() => onRespond(proposal, 'accept')}><Check size={15} /> Accept original time</button>}<button className="button text-button button-small" type="button" disabled={Boolean(busy)} onClick={() => onRespond(proposal, 'decline')}>Decline invitation</button></div>}</>}
    {proposal.status === 'confirmed' && isFuture && <div className="cancel-call-actions">{cancelPrompt ? <><span>Cancel this confirmed call?</span><button className="button button-quiet button-small" type="button" disabled={Boolean(busy)} onClick={() => setCancelPrompt(false)}>Keep it</button><button className="button button-danger button-small" type="button" disabled={Boolean(busy)} onClick={() => onCancel(proposal)}>{busy === `cancel-${proposal.id}` ? <Spinner /> : 'Cancel call'}</button></> : <button className="button button-quiet button-small" type="button" disabled={Boolean(busy)} onClick={() => setCancelPrompt(true)}>Cancel this call</button>}</div>}
  </article>
}

function CallCountdown({ startsAt }: { startsAt: string | null }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 15000)
    return () => window.clearInterval(timer)
  }, [])
  if (!startsAt) return null
  const remaining = Math.max(0, new Date(startsAt).valueOf() - now)
  const totalMinutes = Math.floor(remaining / 60000)
  const days = Math.floor(totalMinutes / 1440)
  const hours = Math.floor((totalMinutes % 1440) / 60)
  const minutes = totalMinutes % 60
  const label = remaining === 0 ? 'Starting now' : remaining < 60000 ? 'In under a minute' : days ? `In ${days}d ${hours}h` : hours ? `In ${hours}h ${minutes}m` : `In ${minutes}m`
  return <span className="call-countdown" aria-live="off">{label}</span>
}
function UpdatesPage({ session, data, languageCode, busy, onRefresh, onError, onSaved }: { session: Session; data: FamilyData; languageCode: string; busy: string; onRefresh: () => void; onError: (cause: unknown) => void; onSaved: (text: string) => void }) {
  const [draft, setDraft] = useState('')
  const [preview, setPreview] = useState('')
  const [voiceResult, setVoiceResult] = useState<VoiceResult | null>(null)
  const [voiceBusy, setVoiceBusy] = useState(false)
  const [confirmBusy, setConfirmBusy] = useState(false)
  async function transcribe(blob: Blob, fileName: string) {
    setVoiceBusy(true)
    setVoiceResult(null)
    setPreview('')
    try {
      const result = await api.voice.process(session.token, blob, fileName, languageCode)
      setVoiceResult(result)
      setPreview(result.transcript)
    } catch (cause) { onError(cause) } finally { setVoiceBusy(false) }
  }
  async function confirm() {
    if (!preview.trim() || confirmBusy) return
    setConfirmBusy(true)
    try {
      await api.family.confirmUpdate(session.token, preview.trim())
      setDraft('')
      setPreview('')
      setVoiceResult(null)
      onSaved('Your family update was shared.')
      onRefresh()
    } catch (cause) { onError(cause) } finally { setConfirmBusy(false) }
  }
  return <div className="page-enter"><PageIntro eyebrow="THE LITTLE THINGS THAT MAKE A FAMILY" title="Family updates" description="Share a small piece of your day. Read the moments your family has chosen to share." />
    <section className="update-share-card"><div className="share-card-copy"><span className="share-icon"><Sprout size={19} /></span><div><h2>What’s something you’d like them to know?</h2><p>Your update is a draft until you preview it and choose to share.</p></div></div><label className="sr-only" htmlFor="update-draft">Write a family update</label><textarea id="update-draft" className="update-textarea" rows={3} maxLength={5000} value={draft} onChange={(event) => { setDraft(event.target.value); setPreview(''); setVoiceResult(null) }} placeholder="A small thing from your day…" disabled={Boolean(busy) || voiceBusy} /><div className="composer-footer update-composer-footer"><VoiceRecorder onRecorded={transcribe} disabled={Boolean(busy) || voiceBusy} label="Speak an update" /><button className="button button-soft" type="button" onClick={() => setPreview(draft)} disabled={!draft.trim() || Boolean(busy)}>Preview update <ArrowRight size={15} /></button></div>{voiceBusy && <div className="inline-loading"><Spinner /> Listening to your update…</div>}{voiceResult?.response_audio_base64 && <div className="voice-preview-reply"><AudioPlayer encoded={voiceResult.response_audio_base64} mime={voiceResult.response_audio_mime_type} label="Hear the response" /><span>Transcript is shown below for your review.</span></div>}{preview && <div className="update-preview-box"><div className="preview-label"><span><ClipboardCheck size={16} /> PREVIEW BEFORE SHARING</span><span>{preview.length}/5,000</span></div><p>{preview}</p><div className="preview-disclaimer">This will be shared with your family as an approved update after you confirm.</div><button className="button button-primary button-small" type="button" onClick={() => void confirm()} disabled={confirmBusy}>{confirmBusy ? <Spinner /> : <Check size={15} />} Share this update</button></div>}</section>
    <section className="updates-list-section"><div className="section-head"><div><div className="eyebrow"><span className="eyebrow-line" /> SHARED WITH YOUR CIRCLE</div><h2>Recent family notes</h2></div><span className="count-chip">{data.updates.length} updates</span></div>{data.updates.length ? <div className="timeline">{data.updates.map((update, index) => { const author = data.members.find((member) => member.id === update.author_id); return <article className="timeline-card" key={update.id}><span className={`avatar ${avatarTone(index)}`}>{initials(author?.display_name || 'G')}</span><div className="timeline-content"><div className="timeline-meta"><b>{author?.display_name || 'A family member'}</b><span>{formatDate(update.created_at, { month: 'short', day: 'numeric' })}</span></div><p>{update.content}</p><span className="approved-mark"><CheckCircle2 size={13} /> Approved family update</span></div><Heart className="timeline-heart" size={16} /></article> })}</div> : <div className="empty-large"><span><Sprout size={24} /></span><h3>Every family story starts somewhere.</h3><p>When someone shares a note, it will find its way here.</p></div>}</section>
  </div>
}


function SettingsPage({ session, data, languageCode, onLanguage, busy, onRefresh, onError, onSaved }: { session: Session; data: FamilyData; languageCode: string; onLanguage: (value: string) => void; busy: string; onRefresh: () => void; onError: (cause: unknown) => void; onSaved: (text: string) => void }) {
  const [preferences, setPreferences] = useState<Omit<NotificationPreference, 'member_id'>>({ proactive_enabled: true, quiet_start: '21:00:00', quiet_end: '08:00:00', cooldown_hours: 24, timezone: 'Asia/Kolkata' })
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    if (data.preference) setPreferences({ proactive_enabled: data.preference.proactive_enabled, quiet_start: data.preference.quiet_start, quiet_end: data.preference.quiet_end, cooldown_hours: data.preference.cooldown_hours, timezone: data.preference.timezone })
  }, [data.preference])
  async function savePreferences(event: FormEvent) {
    event.preventDefault()
    if (saving) return
    setSaving(true)
    try { await api.preferences.save(session.token, preferences); onSaved('Your family reminder preferences are saved.'); onRefresh() } catch (cause) { onError(cause) } finally { setSaving(false) }
  }
  return <div className="page-enter"><PageIntro eyebrow="MAKE IT FEEL LIKE YOURS" title="Settings" description="Choose how Dor feels, sounds and checks in with you." />
    <div className="settings-grid"><section className="paper-card settings-card"><CardHeading eyebrow="HOW WE SPEAK" title="Language" icon={<MessageCircle size={18} />} /><p className="settings-help">Choose the language for voice conversations and family briefings.</p><label className="form-select-label">Conversation language<select value={languageCode} onChange={(event) => onLanguage(event.target.value)}>{data.languages.filter((language) => language.configured).map((language) => <option key={language.code} value={language.code}>{language.name} · {language.code}</option>)}</select></label><div className="language-status-list">{data.languages.slice(0, 4).map((language) => <div key={language.code} className="language-status"><span><b>{language.name}</b><small>{language.code} · {language.speaker}</small></span><span className={`language-badge ${language.tested_live ? 'tested' : ''}`}>{language.tested_live ? 'Live tested' : 'Configured'}</span></div>)}</div></section><section className="paper-card settings-card"><CardHeading eyebrow="A GENTLE CHECK-IN" title="Family reminders" icon={<Bell size={18} />} /><p className="settings-help">Dor can offer a thoughtful nudge when there’s a moment worth sharing. It never sends a call automatically.</p><form className="form-stack preference-form" onSubmit={(event) => void savePreferences(event)}><label className="toggle-row"><span><b>Allow gentle nudges</b><small>Based on shared family moments</small></span><input type="checkbox" checked={preferences.proactive_enabled} onChange={(event) => setPreferences({ ...preferences, proactive_enabled: event.target.checked })} /></label><div className="quiet-hours-grid"><label>Quiet from<input type="time" value={preferences.quiet_start.slice(0, 5)} onChange={(event) => setPreferences({ ...preferences, quiet_start: `${event.target.value}:00` })} /></label><label>Until<input type="time" value={preferences.quiet_end.slice(0, 5)} onChange={(event) => setPreferences({ ...preferences, quiet_end: `${event.target.value}:00` })} /></label></div><label>Time zone<select value={preferences.timezone} onChange={(event) => setPreferences({ ...preferences, timezone: event.target.value })}><option>Asia/Kolkata</option><option>Asia/Dubai</option><option>Europe/London</option><option>America/New_York</option><option>Australia/Sydney</option></select></label><button className="button button-primary button-small" type="submit" disabled={saving || Boolean(busy)}>{saving ? <Spinner /> : <Check size={15} />} Save preferences</button></form></section></div>
    <section className="paper-card account-details"><span className="account-details-icon"><CircleUserRound size={20} /></span><div><b>{session.kind === 'demo' ? 'Private live demo' : session.email || 'Your account'}</b><p>{session.kind === 'demo' ? `This family session ends ${formatDate(session.expiresAt, { month: 'short', day: 'numeric' })} at ${formatTime(session.expiresAt)}.` : 'Your sign-in is private to this browser session.'}</p></div>{session.kind === 'demo' && <span className="status-pill status-confirmed">Synthetic family</span>}</section>
  </div>
}

function PageIntro({ eyebrow, title, description, action }: { eyebrow: string; title: string; description: string; action?: ReactNode }) {
  return <div className="page-intro"><div><div className="eyebrow"><span className="eyebrow-line" /> {eyebrow}</div><h1>{title}</h1><p>{description}</p></div>{action}</div>
}

function CardHeading({ eyebrow, title, icon }: { eyebrow: string; title: string; icon: ReactNode }) {
  return <div className="card-heading"><span className="card-heading-icon">{icon}</span><div><div className="eyebrow">{eyebrow}</div><h2>{title}</h2></div></div>
}

function EmptyMessage({ icon, title, text }: { icon: ReactNode; title: string; text: string }) {
  return <div className="empty-message"><span>{icon}</span><div><b>{title}</b><p>{text}</p></div></div>
}

function ProposalTime({ startsAt }: { startsAt: string | null }) {
  return <div className="large-proposal-time"><CalendarDays size={17} /><b>{formatDate(startsAt, { weekday: 'long', month: 'long', day: 'numeric' })}</b><span>{formatTime(startsAt)}</span></div>
}

function ToastBanner({ toast, onClose }: { toast: Toast; onClose: () => void }) {
  return <div className={`toast toast-${toast.kind}`} role={toast.kind === 'error' ? 'alert' : 'status'}><span>{toast.kind === 'success' ? <CheckCircle2 size={18} /> : toast.kind === 'error' ? <CircleHelp size={18} /> : <Heart size={18} />}</span><p>{toast.text}</p><button type="button" aria-label="Dismiss message" onClick={onClose}><X size={16} /></button></div>
}

function LoadingView() {
  return <div className="loading-view"><span className="loading-mark"><Heart size={23} /></span><h2>Making room for your family…</h2><p>Gathering your circle’s shared moments.</p><Spinner /></div>
}

function Spinner() { return <span className="spinner" aria-label="Loading" /> }

function BackendStatusNotice({ status, message, onRetry }: { status: BackendStatus; message: string; onRetry: () => void }) {
  if (status === 'ready') return null
  if (status === 'checking' || status === 'waking' || status === 'connecting') return <div className="backend-status-notice is-checking" role="status" aria-live="polite"><Spinner /><span>{status === 'waking' ? 'Getting your family space ready. Dor is waking after a quiet spell.' : 'Checking Dor’s connection. This health check uses no AI credits.'}</span></div>
  return <div className="backend-status-notice" role="status" aria-live="polite">
    <span>{status === 'timeout' ? 'Dor is taking longer than usual to wake.' : 'Dor’s backend could not be reached. Check your connection or the service configuration.'}</span>
    {message && <small>{status === 'timeout' ? 'The automatic 120-second wait has ended.' : message}</small>}
    <button type="button" onClick={onRetry}><RefreshCw size={14} /> Check again</button>
  </div>
}

function BackendWarmupOverlay({ status, message, onRetry }: { status: BackendStatus; message: string; onRetry: () => void }) {
  const waiting = status === 'checking' || status === 'waking' || status === 'connecting'
  const timedOut = status === 'timeout'
  return <div className="backend-warmup-scrim" role="dialog" aria-modal="true" aria-labelledby="backend-warmup-title" aria-describedby="backend-warmup-copy">
    <section className="backend-warmup-card" aria-live="polite" aria-busy={waiting}>
      <div className={`backend-warmup-mark${waiting ? ' is-warming' : ''}`}><ThreadLogo title="Dor continuous thread, loading" /></div>
      <span className="eyebrow">A MOMENT, PLEASE</span>
      <h2 id="backend-warmup-title">{waiting ? 'Getting your family space ready' : timedOut ? 'Dor is taking longer than usual' : 'We couldn’t reach Dor'}</h2>
      <p id="backend-warmup-copy">{waiting
        ? status === 'waking' ? 'Dor is waking after a quiet spell. Your request will continue as soon as it is ready.' : 'Checking the connection to your family space. This does not use any AI credits.'
        : timedOut ? 'We waited for up to two minutes. Check again to resume the action you started.' : 'The backend responded in an unexpected way. Check the service URL and CORS settings, then try again.'}</p>
      {waiting ? <div className="backend-warmup-progress"><i /><i /><i /></div> : <>
        {message && <small className="backend-warmup-detail">{message}</small>}
        <button className="button button-primary" type="button" onClick={onRetry}><RefreshCw size={16} /> Check again</button>
      </>}
    </section>
  </div>
}

