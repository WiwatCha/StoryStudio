import { useCallback, useEffect, useState } from 'react'
import { api, useLive, type Character, type Meta, type Project } from './api'
import CharacterPage from './CharacterPage'
import StoryboardPage from './StoryboardPage'
import StoryPage from './StoryPage'
import VideoPage from './VideoPage'
import EditPage from './EditPage'
import VoicePage from './VoicePage'
import HomePage from './HomePage'
import SetupPage, { useSetup } from './SetupPage'
import LicencesPage from './LicencesPage'
import QueueBar from './QueueBar'
import { journeyStep } from './journey'

export type Tab = 'setup' | 'licences' | 'home' | 'char' | 'story' | 'board' | 'video' | 'voice' | 'edit'
type Toast = { id: number; text: string }

const STEPS: { n: number; tab?: Tab; label: string }[] = [
  { n: 1, tab: 'char', label: 'ตัวละคร' },
  { n: 2, tab: 'story', label: 'เรื่อง' },
  { n: 3, tab: 'board', label: 'สตอรีบอร์ด' },
  { n: 4, tab: 'video', label: 'วิดีโอ' },
  { n: 5, tab: 'voice', label: 'เสียงพากย์' },
  { n: 6, tab: 'edit', label: 'ตัดต่อ' },
]

export default function App() {
  const [tab, setTabRaw] = useState<Tab>(() => (localStorage.getItem('tab') as Tab) || 'home')
  const setTab = (t: Tab) => { setTabRaw(t); localStorage.setItem('tab', t); window.scrollTo(0, 0) }
  const [pid, setPidRaw] = useState<string | null>(() => localStorage.getItem('project'))
  const setPid = (id: string) => { setPidRaw(id); if (id !== 'new') localStorage.setItem('project', id) }
  const [meta, setMeta] = useState<Meta | null>(null)
  const [toasts, setToasts] = useState<Toast[]>([])
  const [step, setStep] = useState(1)
  const [theme, setTheme] = useState(() => localStorage.getItem('theme') || 'light')
  const [notify, setNotify] = useState<boolean | null>(null)
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem('theme', theme) }, [theme])
  useEffect(() => { api<{ notify: boolean }>('GET', '/api/settings').then(s => setNotify(s.notify)).catch(() => {}) }, [])
  const toggleNotify = () => api<{ notify: boolean }>('PUT', '/api/settings', { notify: !notify }).then(s => setNotify(s.notify)).catch(onError)
  const live = useLive()
  const [setup, reloadSetup] = useSetup()
  const needSetup = !!setup?.packaged && !setup.ready
  useEffect(() => { if (needSetup) setTab('setup') }, [needSetup])  // stay on setup until the user leaves it, so optional packs can follow
  const rev = live?.rev
  const onError = useCallback((e: unknown) => {
    const text = e instanceof Error ? e.message : String(e)
    const id = Date.now() + Math.random()
    setToasts(t => [...t.filter(x => x.text !== text), { id, text }])
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), 8000)
  }, [])
  useEffect(() => { api<Meta>('GET', '/api/meta').then(setMeta).catch(onError) }, [onError])
  useEffect(() => {
    Promise.all([api<Character[]>('GET', '/api/characters'), api<Project[]>('GET', '/api/projects')])
      .then(([c, p]) => setStep(journeyStep(c, p, pid ?? undefined))).catch(() => {})
  }, [rev, pid])

  return (
    <div className="app">
      <header>
        <button className={'logo' + (tab === 'home' ? ' on' : '')} onClick={() => setTab('home')} title="หน้าแรก: เรื่องทั้งหมด เทมเพลต และเริ่มจากประโยคเดียว">⌂ Story Studio</button>
        <nav className="steps" aria-label="ขั้นตอน">
          {STEPS.map((s, i) => (
            <span key={s.n} className="step-wrap">
              {i > 0 && <span className="step-arrow">›</span>}
              <button className={'step' + (s.tab === tab ? ' on' : '') + (step > s.n ? ' done' : '')}
                disabled={!s.tab} onClick={() => s.tab && setTab(s.tab)}
                title={s.tab ? undefined : 'กำลังพัฒนา'}>
                <span className="num">{step > s.n ? '✓' : s.n}</span>{s.label}
              </button>
            </span>
          ))}
        </nav>
        <div className="tools">
          {setup?.packaged && <button onClick={() => setTab('setup')} title="โมเดล">⚙️</button>}
          <button onClick={() => setTab('licences')} title="ใบอนุญาต">ⓘ</button>
          {notify !== null && <button className={notify ? '' : 'off'} onClick={toggleNotify}
            title={notify ? 'แจ้งเตือนเมื่องานเสร็จ: เปิด (กดเพื่อปิด)' : 'แจ้งเตือนเมื่องานเสร็จ: ปิด (กดเพื่อเปิด)'}>{notify ? '🔔' : '🔕'}</button>}
          <button onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
            title={theme === 'dark' ? 'เปลี่ยนเป็นธีมสว่าง' : 'เปลี่ยนเป็นธีมมืด'}>{theme === 'dark' ? '☀️' : '🌙'}</button>
        </div>
      </header>
      {meta && setup?.packaged && tab !== 'licences' && (needSetup || tab === 'setup') && <SetupPage s={setup} reload={reloadSetup} onError={onError} done={() => setTab('home')} />}
      {tab === 'licences' && <LicencesPage s={setup} back={() => setTab(needSetup ? 'setup' : 'home')} />}
      {!needSetup && tab !== 'setup' && tab !== 'licences' && <>
      {meta && tab === 'home' && <HomePage live={live} meta={meta} onError={onError}
        open={(id, t) => { if (id) setPid(id); setTab(t) }} />}
      {meta && tab === 'char' && <CharacterPage live={live} meta={meta} onError={onError} goBoard={() => setTab('story')} />}
      {meta && tab === 'story' && <StoryPage live={live} meta={meta} onError={onError} sel={pid} setSel={setPid}
        goBoard={() => setTab('board')} goChars={() => setTab('char')} />}
      {meta && tab === 'board' && <StoryboardPage live={live} meta={meta} onError={onError} sel={pid} setSel={setPid}
        goChars={() => setTab('char')} goVideo={() => setTab('video')} />}
      {meta && tab === 'video' && <VideoPage live={live} meta={meta} onError={onError} sel={pid} setSel={setPid}
        goBoard={() => setTab('board')} goEdit={() => setTab('voice')} />}
      {meta && tab === 'voice' && <VoicePage live={live} meta={meta} onError={onError} sel={pid} setSel={setPid}
        goVideo={() => setTab('video')} goEdit={() => setTab('edit')} />}
      {meta && tab === 'edit' && <EditPage live={live} meta={meta} onError={onError} sel={pid} setSel={setPid}
        goVideo={() => setTab('voice')} goTab={setTab} />}
      </>}
      <div className="toasts" role="status">
        {toasts.map(t => (
          <div key={t.id} className="toast" onClick={() => setToasts(x => x.filter(y => y.id !== t.id))}>
            ⚠️ {t.text}
          </div>
        ))}
      </div>
      <QueueBar live={live} onError={onError} />
    </div>
  )
}
