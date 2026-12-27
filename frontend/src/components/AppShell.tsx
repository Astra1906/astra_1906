import { useState, type ReactNode } from 'react'
import { Bell, CalendarDays, Check, ChevronDown, CircleHelp, Heart, House, LogOut, Menu, Settings, Sprout, Users, Volume2, X } from 'lucide-react'
import type { Member, Session } from '../types'

export type Page = 'home' | 'family' | 'calls' | 'updates' | 'availability' | 'settings'

const navItems: Array<{ id: Page; label: string; hi: string; icon: typeof House }> = [
  { id: 'home', label: 'Home', hi: 'घर', icon: House },
  { id: 'family', label: 'My family', hi: 'परिवार', icon: Users },
  { id: 'calls', label: 'Calls', hi: 'कॉल', icon: CalendarDays },
  { id: 'updates', label: 'Updates', hi: 'अपडेट', icon: Sprout },
  { id: 'availability', label: 'My time', hi: 'उपलब्धता', icon: CalendarDays },
  { id: 'settings', label: 'Settings', hi: 'सेटिंग्स', icon: Settings },
]

type Props = {
  session: Session
  currentMember: Member | undefined
  familyName: string
  page: Page
  onPage: (page: Page) => void
  onSwitch: (member: Member) => void
  onLogout: () => void
  simpleMode: boolean
  onSimpleMode: () => void
  children: ReactNode
}

export function AppShell({ session, currentMember, familyName, page, onPage, onSwitch, onLogout, simpleMode, onSimpleMode, children }: Props) {
  const [menuOpen, setMenuOpen] = useState(false)
  const [familyOpen, setFamilyOpen] = useState(false)
  const name = currentMember?.display_name || 'Family'

  return (
    <div className={`app-layout ${simpleMode ? 'simple-mode' : ''}`}>
      <aside className="sidebar">
        <button className="brand brand-button" type="button" onClick={() => onPage('home')} aria-label="GharConnect home">
          <span className="brand-mark"><Heart size={20} strokeWidth={2.2} /></span>
          <span><strong>gharconnect</strong><small>closer, every day</small></span>
        </button>
        <div className="side-family-label">YOUR HOME</div>
        <div className="side-family">
          <span className="family-monogram">{familyName.slice(0, 1)}</span>
          <span className="family-title">{familyName}<small>{session.members.length} family members</small></span>
          <Check size={14} className="side-check" />
        </div>
        <nav aria-label="Main navigation" className="desktop-nav">
          {navItems.map(({ id, label, icon: Icon }) => (
            <button key={id} className={`nav-item ${page === id ? 'active' : ''}`} onClick={() => onPage(id)} type="button">
              <Icon size={18} strokeWidth={1.8} /><span>{label}</span>
              {id === 'calls' && <span className="nav-indicator" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-note"><span className="note-icon"><Heart size={16} /></span><p>Small moments make<br />a close family.</p></div>
          <button className="nav-item" type="button" onClick={onSimpleMode} aria-pressed={simpleMode}><Volume2 size={18} /><span>{simpleMode ? 'Standard view' : 'Simple view'}</span></button>
          <button className="nav-item logout-link" type="button" onClick={onLogout}><LogOut size={18} /><span>{session.kind === 'demo' ? 'End demo' : 'Sign out'}</span></button>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <button className="mobile-brand" onClick={() => onPage('home')} type="button"><span className="brand-mark"><Heart size={18} /></span><strong>gharconnect</strong></button>
          <span className="topbar-date">A little closer, every day</span>
          <div className="topbar-actions">
            {session.kind === 'demo' && <span className="demo-pill"><span /> Live demo</span>}
            <button className="icon-button notifications-button" type="button" onClick={() => onPage('calls')} aria-label="View calls and notifications"><Bell size={19} /><span className="tiny-dot" /></button>
            <div className="persona-menu-wrap">
              {session.kind === 'demo' ? <>
                <button className="persona-button" type="button" onClick={() => setFamilyOpen((value) => !value)} aria-expanded={familyOpen}>
                  <span className="avatar avatar-small">{name.slice(0, 1)}</span><span className="persona-name">{name}</span><ChevronDown size={15} />
                </button>
                {familyOpen && <div className="persona-dropdown" role="menu">
                  <p>View as</p>
                  {session.members.map((member) => <button key={member.id} role="menuitem" type="button" className={member.id === currentMember?.id ? 'selected' : ''} onClick={() => { onSwitch(member); setFamilyOpen(false) }}><span className="avatar avatar-mini">{member.display_name.slice(0, 1)}</span>{member.display_name}{member.id === currentMember?.id && <Check size={15} />}</button>)}
                </div>}
              </> : <div className="persona-button persona-static"><span className="avatar avatar-small">{name.slice(0, 1)}</span><span className="persona-name">{name}</span></div>}
            </div>
            <button className="mobile-menu" type="button" aria-label={menuOpen ? 'Close navigation' : 'Open navigation'} onClick={() => setMenuOpen((value) => !value)}>{menuOpen ? <X /> : <Menu />}</button>
          </div>
        </header>
        {menuOpen && <div className="mobile-drawer">{navItems.map(({ id, label, hi, icon: Icon }) => <button key={id} className={page === id ? 'active' : ''} type="button" onClick={() => { onPage(id); setMenuOpen(false) }}><Icon size={18} /><span>{label}</span><small>{hi}</small></button>)}<button type="button" onClick={onLogout}><LogOut size={18} />{session.kind === 'demo' ? 'End demo' : 'Sign out'}</button></div>}
        <main id="main-content" className="main-content">{children}</main>
        <footer className="app-footer"><span><Heart size={13} fill="currentColor" /> Made for the people who make you, you.</span><button type="button" onClick={onSimpleMode}><CircleHelp size={15} /> {simpleMode ? 'Exit simple mode' : 'Need a simpler view?'}</button></footer>
      </div>
      <nav className="mobile-bottom-nav" aria-label="Mobile navigation">
        {navItems.slice(0, 5).map(({ id, label, hi, icon: Icon }) => <button key={id} type="button" className={page === id ? 'active' : ''} onClick={() => onPage(id)}><Icon size={19} /><span>{simpleMode ? hi : label}</span></button>)}
      </nav>
    </div>
  )
}
