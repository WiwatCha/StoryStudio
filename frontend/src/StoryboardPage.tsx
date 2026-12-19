import { useEffect, useRef, useState } from 'react'
import { api, BACKLIGHT, img, pendingFor, useEngine, waitText, type Character, type Live, type Meta, type Project, type Shot } from './api'
import { EnginePicker } from './EnginePicker'
import { Thumb } from './CharacterPage'
import ProjectSide, { NewProject, pickCurrent, useProjects } from './ProjectSide'
import { byFace, duration, faceLevel, keyPick, moveItem, shotEstimate, splitHistory, stepIndex } from './journey'
import { DoRest } from './DoRest'
import { Compare } from './Compare'

/** Images of a shot in panel order: the newest round (and the picked one) best face first, then older rounds. */
const ordered = (s: Shot) => { const h = splitHistory(s.candidates, s.cand_at, s.chosen, 4); return { list: [...byFace(h.recent, s.faces), ...h.older], older: h.older } }
const clock = (t?: number) => t ? new Date(t * 1000).toLocaleString('th-TH', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'ก่อนหน้านี้'
import { ShotStatus } from './ShotStatus'

const blank = (cid: string): Shot => ({ character_id: cid, size: 'medium', description: '', lighting: 'soft_day', extra: '', candidates: [], chosen: null, warning: false })

const THAI = /[\u0e00-\u0e7f]/

const FACE_TEXT = { good: 'หน้าเหมือน', check: 'หน้า', off: 'หน้าเพี้ยน', none: 'วัดหน้าไม่ได้' }
function FaceBadge({ v, best }: { v: number | null; best?: boolean }) {
  const l = faceLevel(v)
  return <span className={`face-badge lv-${l}`} title={l === 'none' ? 'ไม่เห็นหน้าชัด (หันหลัง หน้าเล็ก หรือมืด)' : `คะแนนความเหมือน ${Math.round((v ?? 0) * 100)} จาก 100 (เทียบกับภาพหลักของตัวละคร)`}>
    {best ? '★ ' : ''}{FACE_TEXT[l]}{v != null ? ` ${Math.round(v * 100)}` : ''}</span>
}
export default function StoryboardPage({ live, meta, onError, goChars, goVideo, sel, setSel }: {
  live: Live | null; meta: Meta; onError: (e: unknown) => void; goChars: () => void; goVideo: () => void
  sel: string | null; setSel: (id: string) => void
}) {
  const [projects, setProjects, loaded] = useProjects(live?.rev, onError)
  const [chars, setChars] = useState<Character[]>([])
  const rev = live?.rev
  useEffect(() => { api<Character[]>('GET', '/api/characters').then(setChars).catch(onError) }, [rev, onError])

  const current = pickCurrent(projects, sel)
  return (
    <div className="split">
      <ProjectSide projects={projects} sel={current?.id ?? sel} setSel={setSel} chip={p => {
        const picked = p.shots.filter(s => s.chosen).length
        return { ok: p.shots.length > 0 && picked === p.shots.length, text: p.shots.length ? `${picked}/${p.shots.length} ช็อต` : 'ยังไม่มีช็อต' }
      }} />
      <section className="main">
        {loaded && !current && <NewProject meta={meta} onError={onError} onCreated={p => { setProjects(l => [...l, p]); setSel(p.id) }} />}
        {current && <Board key={current.id} p={current} chars={chars.filter(c => c.locked)} live={live} meta={meta} onError={onError} goChars={goChars} goVideo={goVideo} />}
      </section>
    </div>
  )
}

function Board({ p, chars, live, meta, onError, goChars, goVideo }: { p: Project; chars: Character[]; live: Live | null; meta: Meta; onError: (e: unknown) => void; goChars: () => void; goVideo: () => void }) {
  const [shots, setShots] = useState<Shot[]>(p.shots)
  const [engine, setEngine] = useEngine(meta)
  // FLUX 3 takes ~5 min an image: 2 per shot by default, remembered in this browser
  const [count, setCountRaw] = useState(() => Number(localStorage.getItem('shotCount')) || 2)
  const setCount = (n: number) => { setCountRaw(n); localStorage.setItem('shotCount', String(n)) }
  const [asking, setAsking] = useState<{ id: string; text: string } | null>(null)
  const [zoom, setZoom] = useState<string | null>(null)
  const [compare, setCompare] = useState<number | null>(null)  // full-screen compare, from this shot
  const dirty = useRef(false)
  const [sending, setSending] = useState(false)
  const [open, setOpen] = useState<number | null>(null)  // shot shown in the side panel; number keys pick in it
  const [dragFrom, setDragFrom] = useState<number | null>(null)
  const [dropAt, setDropAt] = useState<number | null>(null)

  // number keys 1-9 pick an image in the shot the pointer was last on (not while typing)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (compare !== null || e.metaKey || e.ctrlKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(t.tagName)) return
      const s = open !== null ? shots[open] : undefined
      const k = s ? keyPick(e.key, s.candidates.length) : null
      if (s && k !== null) api('PUT', `/api/projects/${p.id}/shots/${s.id}/pick`, { path: ordered(s).list[k] }).catch(onError)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [shots, open, compare, p.id, onError])

  // score faces of images made before the scorer existed (once per project; the server skips anime)
  const scored = useRef<string | null>(null)
  useEffect(() => {
    if (p.style !== 'real' || scored.current === p.id) return
    if (p.shots.some(s => s.candidates.some(c => !(c in (s.faces ?? {}))))) {
      scored.current = p.id
      api('POST', `/api/projects/${p.id}/faces`).catch(e => console.warn('face scores', e))
    }
  }, [p])

  // take server updates (new candidates, picks) unless the user has unsaved typing
  const withServerResults = (local: Shot[], server: Shot[]) =>
    local.map(x => { const sv = server.find(y => y.id && y.id === x.id); return sv ? { ...x, candidates: sv.candidates, faces: sv.faces, chosen: sv.chosen, warning: sv.warning, en: { ...sv.en, ...x.en } } : x })
  useEffect(() => { setShots(cur => dirty.current ? withServerResults(cur, p.shots) : p.shots) }, [p])

  const save = async (list = shots) => {
    const saved = await api<Project>('PUT', `/api/projects/${p.id}/shots`, list)
    dirty.current = false
    // keep anything typed while the request was in flight; take ids and results from the server
    setShots(cur => cur.length === saved.shots.length
      ? cur.map((x, i) => ({ ...x, id: saved.shots[i].id, candidates: saved.shots[i].candidates, faces: saved.shots[i].faces, chosen: saved.shots[i].chosen, warning: saved.shots[i].warning, en: saved.shots[i].en }))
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
  const move = (from: number, to: number) => {
    if (from === to) return
    const n = moveItem(shots, from, to); setShots(n); save(n).catch(onError)
    if (open !== null) setOpen(open === from ? to : open > from && open <= to ? open - 1 : open < from && open >= to ? open + 1 : open)
  }
  const est = shotEstimate(todo, count, live?.queue.avg, engine || 'flux3')
  const allPicked = shots.length > 0 && shots.every(s => s.chosen)

  return (
    <div>
      <div className="head">
        <h2>{p.name} <small>{meta.styles[p.style]}</small></h2>
        {shots.some(s => s.candidates.length) && <button className="ghost" onClick={() => setCompare(open ?? Math.max(0, shots.findIndex(s => s.candidates.length)))}>⛶ ดูเทียบเต็มจอ</button>}
        {anyPending > 0 ? <span className="badge">กำลังสร้าง {anyPending} ภาพ</span>
          : todo > 0 ? <DoRest n={todo} unit="ช็อต" secs={est} queuedS={live?.queue.eta_s ?? 0} disabled={!ready || sending} onClick={generateAll} />
          : !shots.length && <button className="primary" disabled>เพิ่มช็อตก่อน</button>}
        {!todo && !anyPending && shots.length > 0 && (allPicked
          ? <button className="primary" onClick={goVideo}>ไปทำวิดีโอ →</button>
          : <span className="badge">ทุกช็อตมีภาพแล้ว</span>)}
      </div>
      <div className="next">👉 {!shots.length ? 'กด “＋ เพิ่มช็อต” แล้วเขียนว่าเกิดอะไรขึ้นในช็อตเป็นภาษาไทยธรรมดา'
        : !ready ? 'แตะการ์ดช็อตแล้วเขียนคำบรรยายให้ครบทุกช็อต จากนั้นกดสร้างภาพ'
        : anyPending ? 'กำลังวาด ภาพจะขึ้นทีละภาพ ปิดหน้านี้ได้ งานยังทำต่อ'
        : todo ? `กด “ทำที่เหลือทั้งหมด”: ${todo} ช็อต × ${count} ภาพ ใช้เวลา${duration(est)} ปิดหน้านี้ได้ เสร็จแล้วจะแจ้งเตือน`
        : allPicked ? 'ภาพนิ่งครบทุกช็อตแล้ว 🎉 ไปขั้น 4 ทำให้แต่ละช็อตเคลื่อนไหว'
        : 'แตะการ์ดช็อตเพื่อเปิดแผงด้านข้าง แล้วเลือกภาพที่ชอบ'}</div>
      <div className={'board-wrap' + (open !== null ? ' with-panel' : '')}>
        <div className="board" aria-label="กระดานสตอรีบอร์ด (ลากการ์ด หรือกด Alt+ลูกศร เพื่อสลับลำดับ)">
          {shots.map((s, i) => {
            const pic = s.chosen ?? byFace(s.candidates, s.faces)[0]
            const busy = s.id ? pending(s.id) : 0
            return (
              <button key={s.id ?? 'n' + i} className={'shot-card' + (open === i ? ' on' : '') + (dropAt === i && dragFrom !== i ? ' drop-at' : '') + (dragFrom === i ? ' dragging' : '')}
                onClick={() => setOpen(open === i ? null : i)} title="แตะเพื่อแก้ไข · ลากเพื่อสลับลำดับ"
                aria-pressed={open === i}
                onKeyDown={e => {
                  if (!e.altKey) return
                  const d = e.key === 'ArrowUp' || e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowDown' || e.key === 'ArrowRight' ? 1 : 0
                  if (!d) return
                  e.preventDefault(); move(i, stepIndex(i, d, shots.length))
                }}
                draggable={!!s.id} onDragStart={e => { setDragFrom(i); e.dataTransfer.effectAllowed = 'move' }}
                onDragOver={e => { e.preventDefault(); setDropAt(i) }} onDragLeave={() => setDropAt(null)}
                onDrop={e => { e.preventDefault(); if (dragFrom !== null) move(dragFrom, i); setDragFrom(null); setDropAt(null) }}
                onDragEnd={() => { setDragFrom(null); setDropAt(null) }}>
                <span className="card-pic">
                  {pic ? <img src={img(pic)} alt="" draggable={false} /> : <span className="empty-frame">{busy ? '⏳' : 'ยังไม่มีภาพ'}</span>}
                  <span className="frame-n">{i + 1}</span>
                  {s.candidates.length > 1 && <span className="card-count">{s.candidates.length} ภาพ</span>}
                </span>
                <span className="card-body">
                  <ShotStatus s={s} busy={busy} />
                  <span className="card-desc">{s.description || <i className="muted">ยังไม่ได้เขียนคำบรรยาย</i>}</span>
                  <span className="muted card-meta">{meta.sizes[s.size]} · {meta.lighting[s.lighting]}</span>
                </span>
              </button>
            )
          })}
          <button className="shot-card add" onClick={() => { const n = [...shots, blank(chars[chars.length - 1].id)]; setShots(n); dirty.current = true; setOpen(n.length - 1) }}>
            <span>＋ เพิ่มช็อต</span>
          </button>
        </div>
        {open !== null && shots[open] && (() => {
          const i = open, s = shots[open]
          const warn = BACKLIGHT.test(s.description + ' ' + s.extra)
          const wait = s.id ? pending(s.id) : 0
          return (
          <aside key={s.id ?? 'n' + i} className="card shot panel" aria-label={`แก้ไขช็อต ${i + 1}`}>
            <div className="panel-head">
              <b>ช็อต {i + 1}</b><ShotStatus s={s} busy={wait} />
              <span className="grow" />
              <button className="ghost small" disabled={i === 0} onClick={() => move(i, i - 1)} title="ย้ายไปก่อนหน้า">◀</button>
              <button className="ghost small" disabled={i === shots.length - 1} onClick={() => move(i, i + 1)} title="ย้ายไปถัดไป">▶</button>
              <button className="ghost small" onClick={() => setOpen(null)} aria-label="ปิดแผง">✕</button>
            </div>
            <div className="shot-form">
              <div className="row">
                <select value={s.character_id} onChange={e => edit(i, { character_id: e.target.value })} onBlur={() => save().catch(onError)}>
                  {chars.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
                <div className="seg small">
                  {Object.entries(meta.sizes).map(([k, v]) => (
                    <button key={k} className={s.size === k ? 'on' : ''} onClick={() => { const n = shots.map((x, j) => j === i ? { ...x, size: k } : x); setShots(n); save(n).catch(onError) }}>{v}</button>
                  ))}
                </div>
              </div>
              <textarea rows={3} value={s.description} placeholder="เกิดอะไรขึ้นในช็อตนี้ เช่น เธอนั่งริมหน้าต่างร้านกาแฟ ยิ้มให้สมุดสเก็ตช์"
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
              {s.faces && s.candidates.length > 0 && s.candidates.every(c => faceLevel(s.faces?.[c]) === 'off') && (
                <div className="warn">⚠️ ทุกภาพของช็อตนี้หน้าไม่ค่อยเหมือนตัวละคร ลองกด “สุ่มใหม่” หรือเปลี่ยนเป็นภาพใกล้ขึ้น หน้าตรงขึ้น</div>
              )}
              {warn && <div className="warn">⚠️ ฉากย้อนแสงมักทำให้หน้าตัวละครมืดหรือหายไป ลองเลือกแสงข้างหรือแสงด้านหน้าแทน</div>}
            </div>
            <div className="grid shots">
              {ordered(s).list.filter(c => !ordered(s).older.includes(c)).map((c, n) => (
                <div key={c} className="face-wrap">
                  <Thumb src={c} on={c === s.chosen} onZoom={setZoom} onPick={() => pick(s, c)} />
                  {s.faces && c in s.faces && <FaceBadge v={s.faces[c]}
                    best={n === 0 && s.faces[c] != null && Object.values(s.faces).filter(x => x != null).length > 1} />}
                </div>
              ))}
              {s.id && jobsOf(s.id).map(j => (
                <div key={j.id} className="thumb wide wait">{waitText(j)}</div>
              ))}
            </div>
            {ordered(s).older.length > 0 && (
              <details className="history">
                <summary>ภาพรอบก่อน {ordered(s).older.length} ภาพ (ยังเลือกได้)</summary>
                <div className="grid shots">
                  {ordered(s).older.map(c => (
                    <div key={c} className="face-wrap">
                      <Thumb src={c} on={c === s.chosen} onZoom={setZoom} onPick={() => pick(s, c)} />
                      <span className="hist-at">{clock(s.cand_at?.[c])}</span>
                      {s.faces && c in s.faces && <FaceBadge v={s.faces[c]} />}
                    </div>
                  ))}
                </div>
              </details>
            )}
            {s.candidates.length > 0 && (
              <div className="row">
                <button className="ghost" disabled={!!wait} onClick={() => reroll(s)}>สุ่มใหม่</button>
                <button className="ghost" disabled={!!wait} onClick={() => setAsking({ id: s.id!, text: s.extra })}>แก้ด้วยคำพูด</button>
                <button className="ghost" onClick={() => setCompare(i)}>⛶ เทียบกับต้นแบบ</button>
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
            <div className="row panel-foot">
              <button className="link danger" onClick={() => {
                if (s.candidates.length && !window.confirm(`ลบช็อต ${i + 1} และภาพของช็อตนี้ออกจากเรื่อง?`)) return
                const n = shots.filter((_, j) => j !== i); setShots(n); setOpen(null); save(n).catch(onError)
              }}>ลบช็อต</button>
            </div>
          </aside>
          )
        })()}
      </div>
      <details className="adv"><summary>ปรับละเอียด</summary>
        <EnginePicker meta={meta} value={engine} onChange={setEngine} />
        <label>จำนวนภาพต่อช็อตเมื่อกด “สร้างภาพ”<input type="number" min={1} max={8} value={count} onChange={e => setCount(Number(e.target.value))} /></label>
      </details>
      {compare !== null && shots.length > 0 && <Compare shots={shots} chars={chars} start={Math.min(compare, shots.length - 1)}
        onPick={pick} onClose={si => { setCompare(null); setOpen(si) }} />}
      {zoom && <div className="zoom" onClick={() => setZoom(null)}><img src={img(zoom)} alt="" /></div>}
    </div>
  )
}
