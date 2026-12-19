import { useEffect, useState } from 'react'
import { activeJobs, api, img, pendingFor, useEngine, type Character, type Live, type Meta, type Project } from './api'
import { useProjects } from './ProjectSide'
import { duration, finishAt, shotEstimate } from './journey'
import { guideStage, shortName, storyCard, templateFor, TEMPLATES, type HomeTab, type Template } from './home'

type Props = { live: Live | null; meta: Meta; onError: (e: unknown) => void; open: (pid: string, tab: HomeTab | 'char') => void }

/** Home: start from one sentence or a template, and every story as a card that opens where it left off. */
export default function HomePage({ live, meta, onError, open }: Props) {
  const [projects, setProjects] = useProjects(live?.rev, onError)
  const [chars, setChars] = useState<Character[]>([])
  useEffect(() => { api<Character[]>('GET', '/api/characters').then(setChars).catch(onError) }, [live?.rev, onError])
  const [guide, setGuideRaw] = useState(() => localStorage.getItem('guide'))
  const setGuide = (id: string | null) => { setGuideRaw(id); if (id) localStorage.setItem('guide', id); else localStorage.removeItem('guide') }
  const locked = chars.filter(c => c.locked)
  const guided = projects.find(p => p.id === guide)

  const start = async (name: string, style: string, aspect: string, cid: string, idea: string, n: number) => {
    const p = await api<Project>('POST', '/api/projects', { name, style, aspect })
    await api('PUT', `/api/projects/${p.id}/story`, { idea, character_ids: [cid], n })
    setProjects(l => [...l, p])
    return p
  }
  const fromTemplate = async (t: Template, c: Character) => {
    try { const p = await start(t.name, t.style, t.aspect, c.id, t.idea(c.name), t.n); open(p.id, 'story') } catch (e) { onError(e) }
  }

  return (
    <div className="home">
      {!locked.length ? (
        <div className="card hero-card">
          <h2>เริ่มจากสร้างตัวละครก่อน</h2>
          <p className="muted">ทุกเรื่องต้องมีตัวละครที่ “ล็อก” แล้วอย่างน้อย 1 ตัว แอปจะใช้หน้าตานี้ทุกช็อต</p>
          <button className="primary" onClick={() => open('', 'char')}>สร้างตัวละคร →</button>
        </div>
      ) : <OneSentence chars={locked} meta={meta} onError={onError} start={start} onStarted={id => setGuide(id)} />}

      {guided && <Guide p={guided} live={live} meta={meta} onError={onError} open={open} close={() => setGuide(null)} />}

      {projects.length > 0 && <>
        <h3 className="home-h">เรื่องของฉัน</h3>
        <div className="story-grid">
          {[...projects].reverse().map(p => {
            const c = storyCard(p)
            const cover = p.shots.find(s => s.chosen)?.chosen ?? p.shots.find(s => s.candidates.length)?.candidates[0]
            return (
              <button key={p.id} className="story-card" onClick={() => open(p.id, c.tab)}>
                <span className={'story-cover' + (p.aspect === '9:16' ? ' tall' : '')}>
                  {cover ? <img src={img(cover)} alt="" /> : <span className="ph">🎬</span>}
                </span>
                <span className="story-body">
                  <b>{p.name}</b>
                  <span className="muted">{meta.styles[p.style]} · {p.aspect ?? '16:9'}{p.shots.length ? ` · ${p.shots.length} ช็อต` : ''}</span>
                  <span className={'chip ' + (c.label === 'เสร็จแล้ว' ? 'ready' : 'draft')}>{c.label}</span>
                  {c.total > 0 && <span className="bar"><i style={{ width: `${Math.round(100 * c.done / c.total)}%` }} /></span>}
                </span>
              </button>
            )
          })}
        </div>
      </>}

      <h3 className="home-h">เริ่มจากเทมเพลต</h3>
      <div className="tpl-grid">
        {TEMPLATES.map(t => {
          const c = templateFor(t, chars)
          return (
            <div key={t.id} className="tpl-card">
              <span className="tpl-icon" aria-hidden="true">{t.icon}</span>
              <b>{t.name}</b>
              <span className="muted">{t.blurb} · {t.aspect}</span>
              <span className="tpl-idea">“{t.idea(c?.name ?? 'ตัวละคร')}”</span>
              {c ? <button className="ghost" onClick={() => fromTemplate(t, c)}>ใช้กับ {c.name} →</button>
                : <span className="muted small">ต้องมีตัวละครสไตล์{meta.styles[t.style]}ที่ล็อกแล้ว</span>}
            </div>
          )
        })}
      </div>
    </div>
  )
}

function OneSentence({ chars, meta, onError, start, onStarted }: {
  chars: Character[]; meta: Meta; onError: (e: unknown) => void
  start: (name: string, style: string, aspect: string, cid: string, idea: string, n: number) => Promise<Project>; onStarted: (id: string) => void
}) {
  const [text, setText] = useState('')
  const [cid, setCid] = useState(chars[chars.length - 1].id)
  const [aspect, setAspect] = useState('16:9')
  const [busy, setBusy] = useState(false)
  const c = chars.find(x => x.id === cid) ?? chars[0]
  const go = async () => {
    setBusy(true)
    try {
      const p = await start(shortName(text), c.style, aspect, c.id, text.trim(), 6)
      await api('POST', `/api/projects/${p.id}/plan`)
      onStarted(p.id)
      setText('')
    } catch (e) { onError(e) } finally { setBusy(false) }
  }
  return (
    <div className="card hero-card">
      <h2>อยากเล่าเรื่องอะไร?</h2>
      <p className="muted">พิมพ์ประโยคเดียว แอปจะพาไปทีละขั้นจนได้สตอรีบอร์ด: AI แบ่งช็อต → คุณตรวจ → วาดภาพ → เลือกภาพ</p>
      <form className="one-line" onSubmit={e => { e.preventDefault(); if (text.trim()) go() }}>
        <input value={text} onChange={e => setText(e.target.value)} placeholder={`เช่น ${c.name}ไปทะเลตอนเช้า เก็บเปลือกหอย แล้ววิ่งหนีคลื่น`} />
        <button className="primary" disabled={!text.trim() || busy}>✨ เริ่มเลย</button>
      </form>
      <div className="row wrap">
        <span className="label">ตัวละคร</span>
        <select value={cid} onChange={e => setCid(e.target.value)}>
          {chars.map(x => <option key={x.id} value={x.id}>{x.name} ({meta.styles[x.style]})</option>)}
        </select>
        <div className="seg small">
          <button type="button" className={aspect === '16:9' ? 'on' : ''} onClick={() => setAspect('16:9')}>แนวนอน 16:9</button>
          <button type="button" className={aspect === '9:16' ? 'on' : ''} onClick={() => setAspect('9:16')}>แนวตั้ง 9:16</button>
        </div>
        <span className="muted">6 ช็อต · แก้ได้ทุกขั้น</span>
      </div>
    </div>
  )
}

const GUIDE_STEPS = [['plan', 'AI แบ่งช็อต'], ['review', 'คุณตรวจช็อต'], ['draw', 'วาดภาพ'], ['pick', 'เลือกภาพ']] as const

function Guide({ p, live, meta, onError, open, close }: {
  p: Project; live: Live | null; meta: Meta; onError: (e: unknown) => void; open: Props['open']; close: () => void
}) {
  const [engine] = useEngine(meta)
  const count = Number(localStorage.getItem('shotCount')) || 2
  const planning = activeJobs(live?.queue, j => j.target?.kind === 'plan' && j.target?.project_id === p.id).length > 0
  const drawing = pendingFor(live?.queue, j => j.target?.kind === 'shot' && j.target?.project_id === p.id)
  const stage = guideStage(p, planning, drawing)
  const at = stage === 'failed' ? 0 : stage === 'done' ? 4 : GUIDE_STEPS.findIndex(s => s[0] === stage)
  const made = p.shots.filter(s => s.candidates.length).length
  const drawLeft = shotEstimate(p.shots.length - made, count, live?.queue.avg, engine || 'flux3')
  const useAndDraw = async () => {
    try { await api('POST', `/api/projects/${p.id}/plan/apply`); await api('POST', `/api/projects/${p.id}/generate`, { count, engine }) }
    catch (e) { onError(e) }
  }
  return (
    <div className="card guide">
      <div className="row">
        <b>“{p.story?.idea}”</b><span className="grow" />
        <button className="ghost small" onClick={close} title="ซ่อนตัวช่วยนี้ (เรื่องยังอยู่ใน “เรื่องของฉัน”)">✕</button>
      </div>
      <ol className="guide-steps">
        {GUIDE_STEPS.map(([k, label], i) => (
          <li key={k} className={i < at ? 'done' : i === at ? 'now' : ''}><span>{i < at ? '✓' : i + 1}</span>{label}</li>
        ))}
      </ol>
      <div className="guide-now">
        {stage === 'plan' && <p>⏳ AI ในเครื่องกำลังอ่านเรื่องและแบ่งเป็น {p.story?.n ?? 6} ช็อต ใช้เวลา{duration(live?.queue.avg?.plan ?? 40)} รอตรงนี้ได้เลย</p>}
        {stage === 'failed' && <>
          <p className="warn">⚠️ AI แบ่งช็อตไม่สำเร็จ ลองอีกครั้ง หรือเขียนเรื่องให้ชัดขึ้น</p>
          <button className="primary" onClick={() => api('POST', `/api/projects/${p.id}/plan`).catch(onError)}>ลองอีกครั้ง</button>
          <button className="ghost" onClick={() => open(p.id, 'story')}>แก้เรื่อง</button>
        </>}
        {stage === 'review' && <>
          <p>AI แบ่งได้ {p.draft!.length} ช็อต ดูว่าตรงกับที่คิดไหม:</p>
          <ol className="draft-list">{p.draft!.map((d, i) => <li key={d.id ?? i}>{d.description} <span className="muted">· {meta.sizes[d.size]}</span></li>)}</ol>
          <button className="primary" onClick={useAndDraw}>ใช้ {p.draft!.length} ช็อตนี้ แล้ววาดภาพเลย</button>
          <button className="ghost" onClick={() => open(p.id, 'story')}>แก้ช็อตก่อน</button>
          <span className="muted"> วาดช็อตละ {count} ภาพ ใช้เวลา{duration(shotEstimate(p.draft!.length, count, live?.queue.avg, engine || 'flux3'))}</span>
        </>}
        {stage === 'draw' && !drawing && <><p>ยังมี {p.shots.length - made} ช็อตที่ไม่มีภาพ (งานวาดหยุดหรือไม่สำเร็จ)</p>
          <button className="primary" onClick={() => api('POST', `/api/projects/${p.id}/generate`, { count, engine }).catch(onError)}>วาดช็อตที่เหลือ</button>
          <button className="ghost" onClick={() => open(p.id, 'board')}>เปิดสตอรีบอร์ด</button></>}
        {stage === 'draw' && drawing > 0 && <p>🎨 กำลังวาด ได้แล้ว {made}/{p.shots.length} ช็อต · {duration(drawLeft)} · {finishAt(live?.queue.eta_s || drawLeft) || 'ใกล้เสร็จ'} ปิดหน้านี้ได้ เสร็จแล้วจะแจ้งเตือน
          {' '}<button className="link" onClick={() => open(p.id, 'board')}>ดูภาพที่เสร็จแล้ว →</button></p>}
        {stage === 'pick' && <><p>ภาพครบทุกช็อตแล้ว เหลือเลือกภาพที่ชอบช็อตละ 1 ภาพ</p>
          <button className="primary" onClick={() => open(p.id, 'board')}>ไปเลือกภาพ →</button></>}
        {stage === 'done' && <><p>🎉 สตอรีบอร์ดเสร็จแล้ว ต่อไปทำให้แต่ละช็อตเคลื่อนไหว</p>
          <button className="primary" onClick={() => open(p.id, 'video')}>ไปทำวิดีโอ →</button></>}
      </div>
    </div>
  )
}
