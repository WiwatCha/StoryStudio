import { useEffect, useRef, useState } from 'react'
import { api, BACKLIGHT, img, pendingFor, useEngine, waitText, type Character, type Live, type Meta, type Project, type Shot } from './api'
import { EnginePicker } from './EnginePicker'
import { Thumb } from './CharacterPage'
import { duration, keyPick, moveItem, shotEstimate } from './journey'

const blank = (cid: string): Shot => ({ character_id: cid, size: 'medium', description: '', lighting: 'soft_day', extra: '', candidates: [], chosen: null, warning: false })

const THAI = /[\u0e00-\u0e7f]/

export default function StoryboardPage({ live, meta, onError, goChars }: { live: Live | null; meta: Meta; onError: (e: unknown) => void; goChars: () => void }) {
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
        {projects.map(p => {
          const cover = p.shots.find(s => s.chosen)?.chosen
          const picked = p.shots.filter(s => s.chosen).length
          return (
            <button key={p.id} className={'item' + (p.id === sel ? ' on' : '')} onClick={() => setSel(p.id)}>
              {cover ? <img src={img(cover)} alt="" /> : <span className="ph">🎬</span>}
              <span className="item-text">{p.name}
                <span className={'chip ' + (p.shots.length && picked === p.shots.length ? 'ready' : 'draft')}>
                  {p.shots.length ? `${picked}/${p.shots.length} ช็อต` : 'ยังไม่มีช็อต'}</span></span>
            </button>
          )
        })}
        <button className={'item add' + (sel === 'new' ? ' on' : '')} onClick={() => setSel('new')}>＋ เรื่องใหม่</button>
      </aside>
      <section className="main">
        {sel === 'new' && <NewProject meta={meta} onError={onError} onCreated={p => { setProjects(l => [...l, p]); setSel(p.id) }} />}
        {current && <Board key={current.id} p={current} chars={chars.filter(c => c.locked)} live={live} meta={meta} onError={onError} goChars={goChars} />}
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

function Board({ p, chars, live, meta, onError, goChars }: { p: Project; chars: Character[]; live: Live | null; meta: Meta; onError: (e: unknown) => void; goChars: () => void }) {
  const [shots, setShots] = useState<Shot[]>(p.shots)
  const [engine, setEngine] = useEngine(meta)
  // FLUX 3 takes ~5 min an image: 2 per shot by default, remembered in this browser
  const [count, setCountRaw] = useState(() => Number(localStorage.getItem('shotCount')) || 2)
  const setCount = (n: number) => { setCountRaw(n); localStorage.setItem('shotCount', String(n)) }
  const [asking, setAsking] = useState<{ id: string; text: string } | null>(null)
  const [zoom, setZoom] = useState<string | null>(null)
  const dirty = useRef(false)
  const [sending, setSending] = useState(false)
  const [active, setActive] = useState<string | null>(null)  // shot that number keys pick in
  const [dragFrom, setDragFrom] = useState<number | null>(null)
  const [dropAt, setDropAt] = useState<number | null>(null)

  // number keys 1-9 pick an image in the shot the pointer was last on (not while typing)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (e.metaKey || e.ctrlKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(t.tagName)) return
      const s = shots.find(x => x.id === active)
      const k = s ? keyPick(e.key, s.candidates.length) : null
      if (s && k !== null) api('PUT', `/api/projects/${p.id}/shots/${s.id}/pick`, { path: s.candidates[k] }).catch(onError)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [shots, active, p.id, onError])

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
  const jobsOf = (sid: string) => (live?.queue.jobs ?? []).filter(j =>
    (j.status === 'queued' || j.status === 'running') && j.target?.project_id === p.id && j.target?.shot_id === sid)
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

  if (!chars.length) return (
    <div className="card empty">
      <h2>{p.name}</h2>
      <p>เรื่องนี้ยังไม่มีตัวละครให้ใช้ ต้องมีตัวละครที่ “ล็อก” แล้วอย่างน้อย 1 ตัวก่อน</p>
      <button className="primary" onClick={goChars}>← ไปสร้างตัวละคร</button>
    </div>
  )
  const pick = (s: Shot, c: string) => api('PUT', `/api/projects/${p.id}/shots/${s.id}/pick`, { path: c }).catch(onError)
  const reorder = (from: number, to: number) => {
    if (from === to) return
    const n = moveItem(shots, from, to); setShots(n); save(n).catch(onError)
  }
  const est = shotEstimate(todo, count, live?.queue.avg, engine || 'flux3')
  const allPicked = shots.length > 0 && shots.every(s => s.chosen)
  const scrollTo = (sid?: string) => sid && document.getElementById('shot-' + sid)?.scrollIntoView({ behavior: 'smooth', block: 'center' })

  return (
    <div>
      <div className="head">
        <h2>{p.name} <small>{meta.styles[p.style]}</small></h2>
        {(todo > 0 || anyPending > 0 || !shots.length) && <button className="primary" disabled={!ready || !todo || sending || !!anyPending} onClick={generateAll}>
          {anyPending ? `กำลังสร้าง… (${anyPending} ภาพ)` : !shots.length ? 'เพิ่มช็อตก่อน' : todo ? `สร้างภาพ ${todo} ช็อต` : 'ทุกช็อตมีภาพแล้ว'}
        </button>}
        {!todo && !anyPending && shots.length > 0 && <span className={'badge ' + (allPicked ? 'ok' : '')}>{allPicked ? '✓ ภาพนิ่งครบ' : 'ทุกช็อตมีภาพแล้ว'}</span>}
      </div>
      <div className="next">👉 {!shots.length ? 'กด “＋ เพิ่มช็อต” แล้วเขียนว่าเกิดอะไรขึ้นในช็อตเป็นภาษาไทยธรรมดา'
        : !ready ? 'เขียนคำบรรยายให้ครบทุกช็อต แล้วกดสร้างภาพ'
        : anyPending ? 'กำลังวาด ภาพจะขึ้นทีละภาพ ปิดหน้านี้ได้ งานยังทำต่อ'
        : todo ? `กดสร้างภาพ: ${todo} ช็อต × ${count} ภาพ ใช้เวลา${duration(est)}`
        : allPicked ? 'ภาพนิ่งครบทุกช็อตแล้ว 🎉 ขั้นต่อไปคือทำวิดีโอ (เร็วๆ นี้)'
        : 'แตะเลือกภาพที่ชอบในแต่ละช็อต (ภาพที่เลือกจะขึ้นในแถบด้านบน)'}</div>
      {shots.length > 0 && (
        <div className="strip" aria-label="ภาพรวมเรื่อง">
          {shots.map((s, i) => {
            const pic = s.chosen ?? s.candidates[0]
            const busy = s.id ? pending(s.id) : 0
            return (
              <button key={s.id ?? 'n' + i} className={'frame' + (s.chosen ? ' picked' : '') + (dropAt === i && dragFrom !== i ? ' drop' : '')}
                onClick={() => scrollTo(s.id)} title={s.description + ' (ลากเพื่อสลับลำดับ)'}
                draggable={!!s.id} onDragStart={e => { setDragFrom(i); e.dataTransfer.effectAllowed = 'move' }}
                onDragOver={e => { e.preventDefault(); setDropAt(i) }} onDragLeave={() => setDropAt(null)}
                onDrop={e => { e.preventDefault(); if (dragFrom !== null) reorder(dragFrom, i); setDragFrom(null); setDropAt(null) }}
                onDragEnd={() => { setDragFrom(null); setDropAt(null) }}>
                {pic ? <img src={img(pic)} alt="" /> : <span className="empty-frame">{busy ? '⏳' : 'ยังไม่มีภาพ'}</span>}
                <span className="frame-n">{i + 1}</span>
              </button>
            )
          })}
        </div>
      )}
      {shots.map((s, i) => {
        const warn = BACKLIGHT.test(s.description + ' ' + s.extra)
        const wait = s.id ? pending(s.id) : 0
        return (
          <div key={s.id ?? 'n' + i} id={s.id ? 'shot-' + s.id : undefined} className={'card shot' + (active && active === s.id ? ' active' : '')}
            onMouseEnter={() => s.id && setActive(s.id)} onFocus={() => s.id && setActive(s.id)}>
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
                <button className="link danger" onClick={() => {
                  if (s.candidates.length && !window.confirm(`ลบช็อต ${i + 1} และภาพของช็อตนี้ออกจากเรื่อง?`)) return
                  const n = shots.filter((_, j) => j !== i); setShots(n); save(n).catch(onError)
                }}>ลบช็อต</button>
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
                  onPick={() => pick(s, c)} />
              ))}
              {s.id && jobsOf(s.id).map(j => (
                <div key={j.id} className="thumb wide wait">{waitText(j)}</div>
              ))}
            </div>
            {s.candidates.length > 0 && (
              <div className="row">
                <button className="ghost" disabled={!!wait} onClick={() => reroll(s)}>สุ่มใหม่</button>
                <button className="ghost" disabled={!!wait} onClick={() => setAsking({ id: s.id!, text: s.extra })}>แก้ด้วยคำพูด</button>
                <span className="muted keys">{s.chosen ? '' : 'แตะภาพที่ชอบเพื่อเลือก · '}กดเลข 1–{Math.min(9, s.candidates.length)} เพื่อเลือกได้</span>
              </div>
            )}
            {asking && asking.id === s.id && (
              <form className="ask" onSubmit={e => { e.preventDefault(); reroll(s, asking.text); setAsking(null) }}>
                <input autoFocus value={asking.text} onChange={e => setAsking({ id: asking.id, text: e.target.value })}
                  placeholder="อยากแก้อะไร เช่น ให้เธอถือร่มสีแดง, หันหน้าเข้ากล้อง" />
                <button className="primary small" type="submit">วาดใหม่ 2 ภาพ</button>
                <button className="ghost" type="button" onClick={() => setAsking(null)}>ยกเลิก</button>
              </form>
            )}
          </div>
        )
      })}
      <button className="ghost wide-btn" onClick={() => { const n = [...shots, blank(chars[chars.length - 1].id)]; setShots(n); dirty.current = true }}>＋ เพิ่มช็อต</button>
      <details className="adv"><summary>ปรับละเอียด</summary>
        <EnginePicker meta={meta} value={engine} onChange={setEngine} />
        <label>จำนวนภาพต่อช็อตเมื่อกด “สร้างภาพ”<input type="number" min={1} max={8} value={count} onChange={e => setCount(Number(e.target.value))} /></label>
      </details>
      {zoom && <div className="zoom" onClick={() => setZoom(null)}><img src={img(zoom)} alt="" /></div>}
    </div>
  )
}
