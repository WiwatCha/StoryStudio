import { useEffect, useState } from 'react'
import { activeJobs, api, type Character, type Draft, type Live, type Meta, type Project } from './api'
import ProjectSide, { NewProject, pickCurrent, useProjects } from './ProjectSide'
import { duration } from './journey'

type Props = {
  live: Live | null; meta: Meta; onError: (e: unknown) => void; sel: string | null; setSel: (id: string) => void
  goBoard: () => void; goChars: () => void
}

export default function StoryPage(props: Props) {
  const { live, meta, onError, sel, setSel } = props
  const [projects, setProjects, loaded] = useProjects(live?.rev, onError)
  const [chars, setChars] = useState<Character[]>([])
  useEffect(() => { api<Character[]>('GET', '/api/characters').then(setChars).catch(onError) }, [live?.rev, onError])
  const current = pickCurrent(projects, sel)
  return (
    <div className="split">
      <ProjectSide projects={projects} sel={current?.id ?? sel} setSel={setSel} chip={p => ({
        ok: p.shots.length > 0, text: p.draft?.length ? 'AI แบ่งช็อตแล้ว' : p.shots.length ? `${p.shots.length} ช็อต` : 'ยังไม่มีเรื่อง' })} />
      <section className="main">
        {loaded && !current && <NewProject meta={meta} onError={onError} onCreated={p => { setProjects(l => [...l, p]); setSel(p.id) }} />}
        {current && <Story key={current.id} p={current} chars={chars.filter(c => c.locked)} {...props} />}
      </section>
    </div>
  )
}

function Story({ p, chars, live, meta, onError, goBoard, goChars }: Props & { p: Project; chars: Character[] }) {
  const [idea, setIdea] = useState(p.story?.idea ?? '')
  const [cids, setCids] = useState<string[]>(p.story?.character_ids?.length ? p.story.character_ids : chars.slice(0, 1).map(c => c.id))
  const [n, setN] = useState(p.story?.n ?? 4)
  const [draft, setDraft] = useState<Draft[] | null>(p.draft ?? null)
  const draftKey = JSON.stringify(p.draft ?? null)  // reset only when the saved draft really changed
  useEffect(() => { setDraft(p.draft ?? null) }, [draftKey])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!cids.length && !p.story?.character_ids?.length && chars.length) setCids([chars[0].id]) }, [chars.length])  // eslint-disable-line react-hooks/exhaustive-deps
  const planning = activeJobs(live?.queue, j => j.target?.kind === 'plan' && j.target?.project_id === p.id)[0]
  const failed = [...(live?.queue.jobs ?? [])].reverse().find(j => j.target?.kind === 'plan' && j.target?.project_id === p.id
    && j.status === 'failed' && (j.finished ?? 0) > Date.now() / 1000 - 900 && !p.draft?.length)

  if (!chars.length) return (
    <div className="card empty">
      <h2>{p.name}</h2>
      <p>ต้องมีตัวละครที่ “ล็อก” แล้วอย่างน้อย 1 ตัว แอปจึงจะวางช็อตให้ตัวละครนั้นได้</p>
      <button className="primary" onClick={goChars}>← ไปสร้างตัวละคร</button>
    </div>
  )
  const saveStory = () => api('PUT', `/api/projects/${p.id}/story`, { idea, character_ids: cids, n }).catch(onError)
  const plan = async () => {
    try { await api('PUT', `/api/projects/${p.id}/story`, { idea, character_ids: cids, n }); await api('POST', `/api/projects/${p.id}/plan`) }
    catch (e) { onError(e) }
  }
  const saveDraft = (d: Draft[] | null) => { setDraft(d); api('PUT', `/api/projects/${p.id}/draft`, d ?? []).catch(onError) }
  const editD = (i: number, patch: Partial<Draft>) => setDraft(d => d && d.map((x, j) => j === i ? { ...x, ...patch } : x))
  const apply = async () => {
    const made = p.shots.filter(s => s.candidates.length).length
    if (made && !window.confirm(`เรื่องนี้มี ${p.shots.length} ช็อตอยู่แล้ว (มีภาพแล้ว ${made} ช็อต) ใช้ช็อตใหม่แทนทั้งหมดไหม?`)) return
    try { await api('PUT', `/api/projects/${p.id}/draft`, draft); await api('POST', `/api/projects/${p.id}/plan/apply`); goBoard() }
    catch (e) { onError(e) }
  }
  const ready = idea.trim() && cids.length
  const total = (draft ?? []).reduce((a, d) => a + d.duration, 0)

  return (
    <div>
      <div className="head">
        <h2>{p.name} <small>{meta.styles[p.style]} · {p.aspect ?? '16:9'}</small></h2>
        {draft?.length
          ? <button className="primary" onClick={apply}>ใช้ {draft.length} ช็อตนี้ในสตอรีบอร์ด →</button>
          : <button className="primary" disabled={!ready || !!planning} onClick={plan}>
              {planning ? 'AI กำลังแบ่งช็อต…' : `ให้ AI แบ่งเป็น ${n} ช็อต`}</button>}
      </div>
      <div className={'next' + (planning ? ' busy' : '')}>👉 {planning ? `AI กำลังอ่านเรื่องและวางช็อต ใช้เวลา${duration(live?.queue.avg?.plan ?? 40)}`
        : draft?.length ? `ตรวจและแก้ช็อตด้านล่างได้ (รวมราว ${total} วินาที) แล้วกด “ใช้ ${draft.length} ช็อตนี้ในสตอรีบอร์ด”`
        : 'เล่าเรื่องสั้นๆ เป็นภาษาไทย เลือกตัวละครและจำนวนช็อต แล้วให้ AI ในเครื่องนี้แบ่งช็อตให้'}</div>
      {failed && !planning && <div className="warn">⚠️ AI แบ่งช็อตไม่สำเร็จ: {failed.error?.split('\n').pop()} ลองกดอีกครั้ง หรือปรับเรื่องให้สั้นลง</div>}

      <div className="card form story">
        <label>เรื่องของคุณ (หรือวางบทที่เขียนไว้)
          <textarea rows={5} value={idea} onChange={e => setIdea(e.target.value)} onBlur={saveStory}
            placeholder="เช่น มายด์ไปร้านกาแฟตอนเช้า นั่งวาดรูปในสมุด แล้วมีแมวมานั่งข้างๆ เธอยิ้มและลูบหัวแมว" />
        </label>
        <div className="row wrap">
          <span className="label">ตัวละคร</span>
          {chars.map(c => (
            <label key={c.id} className="check-pill">
              <input type="checkbox" checked={cids.includes(c.id)}
                onChange={e => setCids(l => e.target.checked ? [...l, c.id] : l.filter(x => x !== c.id))} />{c.name}
            </label>
          ))}
          <span className="label">จำนวนช็อต</span>
          <input className="num" type="number" min={1} max={12} value={n} onChange={e => setN(Math.max(1, Math.min(12, Number(e.target.value) || 1)))} onBlur={saveStory} />
          {draft?.length ? <button className="ghost" disabled={!ready || !!planning} onClick={plan}>แบ่งใหม่</button> : null}
        </div>
      </div>

      {draft?.map((d, i) => (
        <div key={i} className="card shot draft"><div className="shot-form">
          <div className="row">
            <b>ช็อต {i + 1}</b>
            <select value={d.character_id} onChange={e => saveDraft(draft.map((x, j) => j === i ? { ...x, character_id: e.target.value } : x))}>
              {chars.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            <div className="seg small">
              {Object.entries(meta.sizes).map(([k, v]) => (
                <button key={k} className={d.size === k ? 'on' : ''} onClick={() => saveDraft(draft.map((x, j) => j === i ? { ...x, size: k } : x))}>{v}</button>
              ))}
            </div>
            <select value={d.camera} onChange={e => saveDraft(draft.map((x, j) => j === i ? { ...x, camera: e.target.value } : x))} title="การเคลื่อนกล้อง">
              {Object.entries(meta.cameras ?? {}).map(([k, v]) => <option key={k} value={k}>🎥 {v}</option>)}
            </select>
            <span className="muted">{d.duration} วิ</span>
            <button className="link danger" onClick={() => saveDraft(draft.filter((_, j) => j !== i))}>ลบ</button>
          </div>
          <textarea rows={2} value={d.description} onChange={e => editD(i, { description: e.target.value, en: '' })} onBlur={() => saveDraft(draft)} />
          <div className="row">
            <span className="label">แสง</span>
            <select value={d.lighting} onChange={e => saveDraft(draft.map((x, j) => j === i ? { ...x, lighting: e.target.value } : x))}>
              {Object.entries(meta.lighting).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <details className="adv">
            <summary>ปรับละเอียด</summary>
            <label>ภาษาอังกฤษสำหรับวาดภาพ (ว่างไว้ แอปจะแปลให้)
              <textarea rows={2} value={d.en} onChange={e => editD(i, { en: e.target.value })} onBlur={() => saveDraft(draft)} /></label>
            <label>การเคลื่อนไหวในวิดีโอ (ใช้ตอนทำวิดีโอ)
              <textarea rows={2} value={d.motion} onChange={e => editD(i, { motion: e.target.value })} onBlur={() => saveDraft(draft)} /></label>
          </details>
        </div></div>
      ))}
      <p className="muted">อยากเขียนช็อตเอง? <button className="link" onClick={goBoard}>ไปสตอรีบอร์ด →</button></p>
    </div>
  )
}
