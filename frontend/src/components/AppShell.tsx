import { useState, type ReactNode } from 'react'
import { CalendarDays, Check, ChevronDown, House, LogOut, Menu, Mic, MoreHorizontal, Settings, Users, Volume2, X, HandHeart, Sprout } from 'lucide-react'
import { ThreadLogo } from './ThreadLogo'
import type { Member, Session } from '../types'

export type Page = 'home' | 'family' | 'calls' | 'updates' | 'availability' | 'promises' | 'settings' | 'speak'
const primary: Array<{ id: Page; label: string; icon: typeof House }> = [
  { id: 'home', label: 'Home', icon: House },
  { id: 'promises', label: 'Promises', icon: HandHeart },
  { id: 'speak', label: 'Speak', icon: Mic },
  { id: 'calls', label: 'Together', icon: CalendarDays },
  { id: 'family', label: 'Family', icon: Users },
]
const secondary: Array<{ id: Page; label: string; icon: typeof House }> = [
  { id: 'updates', label: 'Family notes', icon: Sprout },
  { id: 'availability', label: 'Weekly rhythm', icon: CalendarDays },
  { id: 'settings', label: 'Settings', icon: Settings },
]

type Props = {
  session: Session
  currentMember: Member | undefined
  familyName: string
  page: Page
  languageCode: string
  onPage: (page: Page) => void
  onSwitch: (member: Member) => void
  onLogout: () => void
  simpleMode: boolean
  onSimpleMode: () => void
  children: ReactNode
}

function Brand({ onClick }: { onClick?: () => void }) {
  const content = <><ThreadLogo className="brand-thread" title="Dor continuous thread logo" /><span><strong>dor<span>.</span></strong><small>The thread that keeps us close.</small></span></>
  return onClick
    ? <button className="dor-brand" type="button" onClick={onClick} aria-label="Dor home">{content}</button>
    : <div className="dor-brand">{content}</div>
}

export function AppShell({ session, currentMember, familyName, page, languageCode, onPage, onSwitch, onLogout, simpleMode, onSimpleMode, children }: Props) {
  const [moreOpen, setMoreOpen] = useState(false)
  const [familyOpen, setFamilyOpen] = useState(false)
  const [mobileMenu, setMobileMenu] = useState(false)
  const name = currentMember?.display_name || 'Family'
  const hindi = languageCode.startsWith('hi')
  const marathi = languageCode.startsWith('mr')
  const simpleLabels: Record<Page, string> = hindi
    ? { home: 'घर', promises: 'वचन', speak: 'बोलें', calls: 'साथ', family: 'परिवार', updates: 'परिवार की बातें', availability: 'समय', settings: 'सेटिंग' }
    : marathi
      ? { home: 'घर', promises: 'वचने', speak: 'बोला', calls: 'एकत्र', family: 'कुटुंब', updates: 'घरच्या गोष्टी', availability: 'वेळ', settings: 'सेटिंग' }
      : { home: 'Home', promises: 'Promises', speak: 'Speak', calls: 'Together', family: 'Family', updates: 'Family notes', availability: 'Weekly rhythm', settings: 'Settings' }
  const navLabel = (item: { id: Page; label: string }) => simpleMode ? simpleLabels[item.id] : item.label
  const go = (target: Page) => { onPage(target); setMoreOpen(false); setMobileMenu(false) }

  return <div className={`dor-app ${simpleMode ? 'simple-mode' : ''}`}>
    <header className="dor-nav">
      <Brand onClick={() => go('home')} />
      <nav className="dor-primary-nav" aria-label="Main navigation">
        {primary.filter((item) => item.id !== 'speak').map((item) => <button key={item.id} className={page === item.id ? 'active' : ''} type="button" onClick={() => go(item.id)}>{navLabel(item)}</button>)}
        <button className={`dor-more-button ${secondary.some((item) => item.id === page) ? 'active' : ''}`} type="button" aria-expanded={moreOpen} onClick={() => setMoreOpen((value) => !value)}><MoreHorizontal size={16} />{simpleMode ? (hindi ? 'और' : marathi ? 'अधिक' : 'More') : 'More'}</button>
      </nav>
      <div className="dor-nav-actions">
        {session.kind === 'demo' && <span className="demo-pill"><span /> Demo</span>}
        <button className={`dor-speak-link ${page === 'speak' ? 'active' : ''}`} type="button" onClick={() => go('speak')}><Mic size={16} /> Speak to Dor</button>
        <div className="persona-menu-wrap">
          {session.kind === 'demo' ? <>
            <button className="persona-button" type="button" onClick={() => setFamilyOpen((value) => !value)} aria-expanded={familyOpen}><span className="avatar avatar-small">{name.slice(0, 1)}</span><span className="persona-name">{name}</span><ChevronDown size={15} /></button>
            {familyOpen && <div className="persona-dropdown" role="menu"><p>View as</p>{session.members.map((member) => <button key={member.id} role="menuitem" type="button" className={member.id === currentMember?.id ? 'selected' : ''} onClick={() => { onSwitch(member); setFamilyOpen(false) }}><span className="avatar avatar-mini">{member.display_name.slice(0, 1)}</span>{member.display_name}{member.id === currentMember?.id && <Check size={15} />}</button>)}</div>}
          </> : <div className="persona-button persona-static"><span className="avatar avatar-small">{name.slice(0, 1)}</span><span className="persona-name">{name}</span></div>}
        </div>
        <button className="dor-icon-button" type="button" onClick={onSimpleMode} aria-pressed={simpleMode} aria-label={simpleMode ? 'Turn off simple mode' : 'Turn on simple mode'}><Volume2 size={17} /></button>
        <button className="dor-icon-button dor-mobile-menu" type="button" aria-label={mobileMenu ? 'Close navigation' : 'Open navigation'} onClick={() => setMobileMenu((value) => !value)}>{mobileMenu ? <X size={19} /> : <Menu size={19} />}</button>
      </div>
      {moreOpen && <div className="dor-more-menu" role="menu">{secondary.map((item) => { const Icon = item.icon; return <button key={item.id} role="menuitem" type="button" onClick={() => go(item.id)}><Icon size={16} />{navLabel(item)}</button> })}<button role="menuitem" type="button" onClick={onLogout}><LogOut size={16} />{session.kind === 'demo' ? 'End demo' : 'Sign out'}</button></div>}
    </header>
    {mobileMenu && <div className="dor-mobile-menu-panel">{secondary.map((item) => { const Icon = item.icon; return <button key={item.id} className={page === item.id ? 'active' : ''} type="button" onClick={() => go(item.id)}><Icon size={18} />{navLabel(item)}</button> })}<button type="button" onClick={onLogout}><LogOut size={18} />{session.kind === 'demo' ? 'End demo' : 'Sign out'}</button></div>}
    <main id="main-content" className="dor-main">{children}</main>
    <footer className="dor-footer"><span><ThreadLogo title="" /> {familyName} · The thread that keeps us close.</span><button type="button" onClick={onSimpleMode}>{simpleMode ? 'Standard view' : 'Simple view'}</button></footer>
    <nav className="dor-bottom-nav" aria-label="Primary navigation">
      {primary.map(({ id, label, icon: Icon }) => <button key={id} type="button" className={`${page === id ? 'active' : ''} ${id === 'speak' ? 'speak-tab' : ''}`} onClick={() => go(id)} aria-label={id === 'speak' ? (hindi ? 'डोर से बात करें' : marathi ? 'डोरशी बोला' : 'Speak to Dor') : navLabel({ id, label })}><span className="bottom-icon"><Icon size={id === 'speak' ? 21 : 18} /></span><small>{navLabel({ id, label })}</small></button>)}
    </nav>
  </div>
}
