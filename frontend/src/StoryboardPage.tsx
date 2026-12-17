import { useEffect, useRef, useState } from 'react'
import { api, BACKLIGHT, img, pendingFor, useEngine, type Character, type Live, type Meta, type Project, type Shot } from './api'
import { EnginePicker } from './EnginePicker'
import { Thumb } from './CharacterPage'

const blank = (cid: string): Shot => ({ character_id: cid, size: 'medium', description: '', lighting: 'soft_day', extra: '', candidates: [], chosen: null, warning: false })

const THAI = /[\u0e00-\u0e7f]/

export default function StoryboardPage({ live, meta, onError }: { live: Live | null; meta: Meta; onError: (e: unknown) => void }) {
  const [projects, setProjects] = useState<Project[]>([])
  const [chars, setChars] = useState<Character[]>([])
  const [sel, setSel] = useState<string | 'new' | null>(null)
  const rev = live?.rev

  useEffect(() => {
    Promise.all([api<Project[]>('GET', '/api/projects'), api<Character[]>('GET', '/api/characters')]).then(([p, c]) => {
      setProjects(p); setChars(c)
      setSel(s => s ?? (p.length ? p[p.length - 1].id : 'new'))
    }).catch(onError)
  }, [rev, onError])

  const current = projects.find(p => p.id === sel)
  return (
    <div className="split">
      <aside className="side">
        {projects.map(p => (
          <button key={p.id} className={'item' + (p.id === sel ? ' on' : '')} onClick={() => setSel(p.id)}>
            <span className="ph">🎬</span><span>{p.name}</span>
          </button>
        ))}
        <button className={'item add' + (sel === 'new' ? ' on' : '')} onClick={() => setSel('new')}>＋ เรื่องใหม่</button>
      </aside>
      <section className="main">
        {sel === 'new' && <NewProject meta={meta} onError={onError} onCreated={p => { setProjects(l => [...l, p]); setSel(p.id) }} />}
        {current && <Board key={current.id} p={current} chars={chars.filter(c => c.locked)} live={live} meta={meta} onError={onError} />}
      </section>
    </div>
  )
}

function NewProject({ meta, onCreated, onError }: { meta: Meta; onCreated: (p: Project) => void; onError: (e: unknown) => void }) {
  const [name, setName] = useState('')
  const [style, setStyle] = useState('real')
  return (
    <div className="card form">
      <h2>เรื่องใหม่</h2>
      <label>ชื่อเรื่อง<input value={name} onChange={e => setName(e.target.value)} placeholder="เช่น วันหนึ่งในคาเฟ่" /></label>
      <div className="label">สไตล์ทั้งเรื่อง</div>
      <div className="seg">
        {Object.entries(meta.styles).map(([k, v]) => <button key={k} className={style === k ? 'on' : ''} onClick={() => setStyle(k)}>{v}</button>)}
      </div>
      <button className="primary" disabled={!name.trim()}
        onClick={() => api<Project>('POST', '/api/projects', { name, style }).then(onCreated).catch(onError)}>สร้างเรื่อง</button>
    </div>
  )
}

function Board({ p, chars, live, meta, onError }: { p: Project; chars: Character[]; live: Live | null; meta: Meta; onError: (e: unknown) => void }) {
  const [shots, setShots] = useState<Shot[]>(p.shots)
  const [engine, setEngine] = useEngine(meta)
  const [count, setCount] = useState(4)
  const [zoom, setZoom] = useState<string | null>(null)
  const dirty = useRef(false)
  const [sending, setSending] = useState(false)

  // take server updates (new candidates, picks) unless the user has unsaved typing
  const withServerResults = (local: Shot[], server: Shot[]) =>
    local.map(x => { const sv = server.find(y => y.id && y.id === x.id); return sv ? { ...x, candidates: sv.candidates, chosen: sv.chosen, warning: sv.warning, en: { ...sv.en, ...x.en } } : x })
  useEffect(() => { setShots(cur => dirty.current ? withServerResults(cur, p.shots) : p.shots) }, [p])

  const save = async (list = shots) => {
    const saved = await api<Project>('PUT', `/api/projects/${p.id}/shots`, list)
    dirty.current = false
    // keep anything typed while the request was in flight; take ids and results from the server
    setShots(cur => cur.length === saved.shots.length
      ? cur.map((x, i) => ({ ...x, id: saved.shots[i].id, candidates: saved.shots[i].candidates, chosen: saved.shots[i].chosen, warning: saved.shots[i].warning, en: saved.shots[i].en }))
      : saved.shots)
    return saved
  }
  const edit = (i: number, patch: Partial<Shot>) => {
    dirty.current = true
    setShots(s => s.map((x, j) => j === i ? { ...x, ...patch } : x))
  }
  const pending = (sid?: string) => pendingFor(live?.queue, j => j.target?.project_id === p.id && (!sid || j.target?.shot_id === sid))
  const anyPending = pending()
  const ready = shots.length > 0 && shots.every(s => s.character_id && s.description.trim())
  const todo = shots.filter(s => !s.candidates.length).length

  const generateAll = async () => {
    setSending(true)
    try { await save(); await api('POST', `/api/projects/${p.id}/generate`, { count, engine }) } catch (e) { onError(e) }
    finally { setTimeout(() => setSending(false), 1500) }  // until the live queue shows the new jobs
  }
  const reroll = async (s: Shot, extra?: string) => {
    try {
      if (dirty.current) await save()
      await api('POST', `/api/projects/${p.id}/shots/${s.id}/reroll`, extra === undefined ? { count: 2, engine } : { count: 2, extra, engine })
    } catch (e) { onError(e) }
  }

  if (!chars.length) return <div className="card"><h2>{p.name}</h2><p>ยังไม่มีตัวละครที่ล็อกแล้ว ไปที่แท็บ 👤 ตัวละคร สร้างและกด “ล็อกตัวละคร” ก่อน</p></div>

  return (
    <div>
      <div className="head">
        <h2>{p.name} <small>{meta.styles[p.style]}</small></h2>
        <button className="primary" disabled={!ready || !todo || sending || !!anyPending} onClick={generateAll}>
          {anyPending ? `กำลังสร้าง… (${anyPending} ภาพ)` : !shots.length ? 'เพิ่มช็อตก่อน' : todo ? `สร้างทุกช็อต (${todo} ช็อต)` : 'ทุกช็อตมีภาพแล้ว'}
        </button>
      </div>
      {shots.map((s, i) => {
        const warn = BACKLIGHT.test(s.description + ' ' + s.extra)
        const wait = s.id ? pending(s.id) : 0
        return (
          <div key={s.id ?? 'n' + i} className="card shot">
            <div className="shot-form">
              <div className="row">
                <b>ช็อต {i + 1}</b>
                <select value={s.character_id} onChange={e => edit(i, { character_id: e.target.value })} onBlur={() => save().catch(onError)}>
                  {chars.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
                <div className="seg small">
                  {Object.entries(meta.sizes).map(([k, v]) => (
                    <button key={k} className={s.size === k ? 'on' : ''} onClick={() => { const n = shots.map((x, j) => j === i ? { ...x, size: k } : x); setShots(n); save(n).catch(onError) }}>{v}</button>
                  ))}
                </div>
                <button className="link danger" onClick={() => { const n = shots.filter((_, j) => j !== i); setShots(n); save(n).catch(onError) }}>ลบ</button>
              </div>
              <textarea rows={2} value={s.description} placeholder="เกิดอะไรขึ้นในช็อตนี้ เช่น เธอนั่งริมหน้าต่างร้านกาแฟ ยิ้มให้สมุดสเก็ตช์"
                onChange={e => edit(i, { description: e.target.value })} onBlur={() => save().catch(onError)} />
              <div className="row">
                <span className="label">แสง</span>
                <select value={s.lighting} onChange={e => { const n = shots.map((x, j) => j === i ? { ...x, lighting: e.target.value } : x); setShots(n); save(n).catch(onError) }}>
                  {Object.entries(meta.lighting).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
                {s.extra && <span className="muted">เพิ่มเติม: {s.extra}</span>}
              </div>
              {THAI.test(s.description) && (
                <details className="adv">
                  <summary>ปรับละเอียด</summary>
                  <label>ข้อความภาษาอังกฤษที่ส่งให้โมเดล (แอปแปลให้ตอนสร้างภาพ แก้เองได้)
                    <textarea rows={2} value={s.en?.[s.description.trim()] ?? ''}
                      placeholder="ยังไม่ได้แปล แอปจะแปลให้ตอนกดสร้างภาพ"
                      onChange={e => edit(i, { en: { ...s.en, [s.description.trim()]: e.target.value } })}
                      onBlur={() => save().catch(onError)} />
                  </label>
                </details>
              )}
              {warn && <div className="warn">⚠️ ฉากย้อนแสงมักทำให้หน้าตัวละครมืดหรือหายไป ลองเลือกแสงข้างหรือแสงด้านหน้าแทน</div>}
            </div>
            <div className="grid shots">
              {s.candidates.map(c => (
                <Thumb key={c} src={c} on={c === s.chosen} onZoom={setZoom}
                  onPick={() => api('PUT', `/api/projects/${p.id}/shots/${s.id}/pick`, { path: c }).catch(onError)} />
              ))}
              {Array.from({ length: wait }).map((_, k) => <div key={k} className="thumb wide wait">กำลังสร้าง…</div>)}
            </div>
            {s.candidates.length > 0 && (
              <div className="row">
                <button className="ghost" disabled={!!wait} onClick={() => reroll(s)}>สุ่มใหม่</button>
                <button className="ghost" disabled={!!wait} onClick={() => {
                  const t = window.prompt('อยากแก้อะไรในช็อตนี้? (เช่น ให้เธอถือร่มสีแดง, หันหน้าเข้ากล้อง)', s.extra)
                  if (t !== null) reroll(s, t)
                }}>แก้ด้วยคำพูด</button>
                {!s.chosen && <span className="muted">แตะภาพที่ชอบเพื่อเลือก</span>}
              </div>
            )}
          </div>
        )
      })}
      <button className="ghost wide-btn" onClick={() => { const n = [...shots, blank(chars[chars.length - 1].id)]; setShots(n); dirty.current = true }}>＋ เพิ่มช็อต</button>
      <details className="adv"><summary>ปรับละเอียด</summary>
        <EnginePicker meta={meta} value={engine} onChange={setEngine} />
        <label>จำนวนภาพต่อช็อตเมื่อกด “สร้างทุกช็อต”<input type="number" min={1} max={8} value={count} onChange={e => setCount(Number(e.target.value))} /></label>
      </details>
      {zoom && <div className="zoom" onClick={() => setZoom(null)}><img src={img(zoom)} alt="" /></div>}
    </div>
  )
}
