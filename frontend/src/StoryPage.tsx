import { useEffect, useState } from 'react'
import { activeJobs, api, type Character, type Draft, type Live, type Meta, type Project } from './api'
import ProjectSide, { NewProject, pickCurrent, useProjects } from './ProjectSide'
import { duration, moveItem } from './journey'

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
  const [n, setN] = useState(p.story?.n ?? 6)
  const [drag, setDrag] = useState<number | null>(null)
  const [dropAt, setDropAt] = useState<number | null>(null)
  const [previews, setPreviews] = useState<Record<string, { identity: string; prompt: string }>>({})
  const [draft, setDraft] = useState<Draft[] | null>(p.draft ?? null)
  const draftKey = JSON.stringify(p.draft ?? null)  // reset only when the saved draft really changed
  useEffect(() => {
    setDraft(p.draft ?? null)
    if (p.draft?.length) api<{ id: string; identity: string; prompt: string }[]>('GET', `/api/projects/${p.id}/draft/prompts`)
      .then(l => setPreviews(Object.fromEntries(l.map(x => [x.id, x])))).catch(() => {})
  }, [draftKey])  // eslint-disable-line react-hooks/exhaustive-deps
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
        : draft?.length ? `prompt แนะนำ ${draft.length} ช็อต (รวมราว ${total} วินาที) ลากหรือกด ↑↓ เพื่อสลับลำดับ แก้ได้ทุกช่อง แล้วกด “ใช้ ${draft.length} ช็อตนี้ในสตอรีบอร์ด”`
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
          <input className="num" type="number" min={3} max={12} value={n} onChange={e => setN(Math.max(3, Math.min(12, Number(e.target.value) || 3)))} onBlur={saveStory} />
          {draft?.length ? <button className="ghost" disabled={!ready || !!planning} onClick={plan}>แบ่งใหม่</button> : null}
        </div>
      </div>

      {draft?.map((d, i) => (
        <div key={d.id ?? i}>
          <DraftCard d={d} i={i} last={i === draft.length - 1} chars={chars} meta={meta} preview={previews[d.id ?? '']}
            redoing={!!activeJobs(live?.queue, j => j.target?.kind === 'plan' && j.target?.project_id === p.id && (j.target as { redo?: string }).redo === d.id).length}
            dragging={drag === i} dropping={dropAt === i && drag !== i}
            onDrag={(k: 'start' | 'over' | 'drop' | 'end') => {
              if (k === 'start') setDrag(i)
              else if (k === 'over') setDropAt(i)
              else if (k === 'drop' && drag !== null) { saveDraft(moveItem(draft, drag, i)); setDrag(null); setDropAt(null) }
              else { setDrag(null); setDropAt(null) }
            }}
            change={patch => editD(i, patch)} commit={patch => saveDraft(draft.map((x, k) => k === i ? { ...x, ...patch } : x))}
            move={dir => saveDraft(moveItem(draft, i, i + dir))}
            duplicate={() => saveDraft([...draft.slice(0, i + 1), { ...d, id: undefined }, ...draft.slice(i + 1)])}
            remove={() => saveDraft(draft.filter((_, k) => k !== i))}
            redo={note => api('POST', `/api/projects/${p.id}/draft/${d.id}/redo`, { note }).catch(onError)} />
          <button className="insert" onClick={() => saveDraft([...draft.slice(0, i + 1),
            { character_id: d.character_id, size: 'medium', description: '', en: '', lighting: d.lighting, camera: 'static', motion: '', duration: 4 },
            ...draft.slice(i + 1)])}>＋ แทรกช็อตตรงนี้</button>
        </div>
      ))}
      <p className="muted">อยากเขียนช็อตเอง? <button className="link" onClick={goBoard}>ไปสตอรีบอร์ด →</button></p>
    </div>
  )
}

function DraftCard({ d, i, last, chars, meta, preview, redoing, dragging, dropping, onDrag, change, commit, move, duplicate, remove, redo }: {
  d: Draft; i: number; last: boolean; chars: Character[]; meta: Meta; preview?: { identity: string; prompt: string }
  redoing: boolean; dragging: boolean; dropping: boolean; onDrag: (k: 'start' | 'over' | 'drop' | 'end') => void
  change: (p: Partial<Draft>) => void; commit: (p: Partial<Draft>) => void; move: (dir: number) => void
  duplicate: () => void; remove: () => void; redo: (note: string) => void
}) {
  const [asking, setAsking] = useState<string | null>(null)
  return (
    <div className={'card shot draft' + (dragging ? ' dragging' : '') + (dropping ? ' drop' : '') + (redoing ? ' redoing' : '')}
      onDragOver={e => { e.preventDefault(); onDrag('over') }} onDrop={e => { e.preventDefault(); onDrag('drop') }}>
      <div className="shot-form">
        <div className="row">
          <span className="grip" draggable onDragStart={() => onDrag('start')} onDragEnd={() => onDrag('end')} title="ลากเพื่อสลับลำดับ">⠿</span>
          <b>ช็อต {i + 1}</b>
          <select value={d.character_id} onChange={e => commit({ character_id: e.target.value })}>
            {chars.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          <div className="seg small">
            {Object.entries(meta.sizes).map(([k, v]) => <button key={k} className={d.size === k ? 'on' : ''} onClick={() => commit({ size: k })}>{v}</button>)}
          </div>
          <select value={d.camera} onChange={e => commit({ camera: e.target.value })} title="การเคลื่อนกล้องในวิดีโอ">
            {Object.entries(meta.cameras ?? {}).map(([k, v]) => <option key={k} value={k}>🎥 {v}</option>)}
          </select>
          <span className="muted">{d.duration} วิ</span>
          <span className="card-tools">
            <button title="เลื่อนขึ้น" aria-label="เลื่อนขึ้น" disabled={i === 0} onClick={() => move(-1)}>↑</button>
            <button title="เลื่อนลง" aria-label="เลื่อนลง" disabled={last} onClick={() => move(1)}>↓</button>
            <button onClick={duplicate}>ทำซ้ำ</button>
            <button disabled={redoing || !d.id} onClick={() => setAsking('')}>ปรับใหม่</button>
            <button className="danger" onClick={remove}>ลบ</button>
          </span>
        </div>
        {redoing && <div className="warn">✨ AI กำลังคิดช็อตนี้ใหม่…</div>}
        <label className="field">เรื่องย่อของช็อต
          <textarea rows={1} value={d.description} onChange={e => change({ description: e.target.value })} onBlur={() => commit({})} /></label>
        <label className="field">Prompt แนะนำ (ภาษาอังกฤษ: การกระทำ ฉาก มุมกล้อง อารมณ์)
          <textarea rows={3} value={d.en} onChange={e => change({ en: e.target.value })} onBlur={() => commit({})}
            placeholder="ว่างไว้ได้ แอปจะแปลจากเรื่องย่อให้" /></label>
        {preview && <div className="identity">🔒 หน้าตาตัวละคร ใส่ให้ทุกช็อตเหมือนกัน: <span>{preview.identity}</span></div>}
        <div className="row">
          <span className="label">แสง</span>
          <select value={d.lighting} onChange={e => commit({ lighting: e.target.value })}>
            {Object.entries(meta.lighting).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        {asking !== null && (
          <form className="ask" onSubmit={e => { e.preventDefault(); redo(asking); setAsking(null) }}>
            <input autoFocus value={asking} onChange={e => setAsking(e.target.value)} placeholder="อยากให้ต่างยังไง เช่น ให้เธอยืนใต้ร่ม (ว่างไว้ = ให้ AI คิดใหม่)" />
            <button className="primary small" type="submit">ให้ AI ปรับช็อตนี้</button>
            <button className="ghost" type="button" onClick={() => setAsking(null)}>ยกเลิก</button>
          </form>
        )}
        <details className="adv">
          <summary>ปรับละเอียด</summary>
          <label>การเคลื่อนไหวในวิดีโอ
            <textarea rows={2} value={d.motion} onChange={e => change({ motion: e.target.value })} onBlur={() => commit({})} /></label>
          {preview && <label>Prompt เต็มที่ส่งให้โมเดลวาดภาพ<textarea rows={4} readOnly value={preview.prompt} /></label>}
        </details>
      </div>
    </div>
  )
}
