import { useEffect, useState } from 'react'
import { DoRest } from './DoRest'
import { ShotStatus } from './ShotStatus'
import { activeJobs, api, img, waitText, type Live, type Meta, type Project, type Shot } from './api'
import ProjectSide, { NewProject, pickCurrent, useProjects } from './ProjectSide'
import { duration, videoEstimate } from './journey'

type Props = {
  live: Live | null; meta: Meta; onError: (e: unknown) => void; sel: string | null; setSel: (id: string) => void
  goBoard: () => void; goEdit: () => void
}

export default function VideoPage(props: Props) {
  const { live, meta, onError, sel, setSel } = props
  const [projects, setProjects, loaded] = useProjects(live?.rev, onError)
  const current = pickCurrent(projects, sel)
  return (
    <div className="split">
      <ProjectSide projects={projects} sel={current?.id ?? sel} setSel={setSel} chip={p => {
        const done = p.shots.filter(s => s.take).length
        return { ok: p.shots.length > 0 && done === p.shots.length, text: p.shots.length ? `วิดีโอ ${done}/${p.shots.length}` : 'ยังไม่มีช็อต' }
      }} />
      <section className="main">
        {loaded && !current && <NewProject meta={meta} onError={onError} onCreated={p => { setProjects(l => [...l, p]); setSel(p.id) }} />}
        {current && <Videos key={current.id} p={current} {...props} />}
      </section>
    </div>
  )
}

function Videos({ p, live, meta, onError, goBoard, goEdit }: Props & { p: Project }) {
  const [quality, setQ] = useState(() => localStorage.getItem('videoQuality') || 'draft')
  useEffect(() => { localStorage.setItem('videoQuality', quality) }, [quality])
  const [levels, setLevels] = useState<Record<string, string>>({})
  const [ends, setEnds] = useState<Record<string, string>>({})
  const [sending, setSending] = useState(false)
  const jobsOf = (sid?: string) => activeJobs(live?.queue, j => j.target?.project_id === p.id && j.target?.kind === 'take' && j.target?.shot_id === sid)
  const shots = p.shots
  if (!shots.length || !shots.every(s => s.chosen)) return (
    <div className="card empty">
      <h2>{p.name}</h2>
      <p>{shots.length ? `เลือกภาพให้ครบทุกช็อตก่อน (เลือกแล้ว ${shots.filter(s => s.chosen).length}/${shots.length})` : 'เรื่องนี้ยังไม่มีช็อต'} วิดีโอแต่ละช็อตเริ่มจากภาพที่เลือกไว้</p>
      <button className="primary" onClick={goBoard}>← ไปสตอรีบอร์ด</button>
    </div>
  )
  const todo = shots.filter(s => !s.takes?.length && !jobsOf(s.id).length)
  const busy = activeJobs(live?.queue, j => j.target?.project_id === p.id && j.target?.kind === 'take').length
  const allDone = shots.every(s => s.take)
  const q = meta.qualities?.[quality]
  const make = (s: Shot) => api('POST', `/api/projects/${p.id}/shots/${s.id}/video`,
    { quality, level: levels[s.id!] ?? 'normal', end_shot: ends[s.id!] || undefined })
  const makeAll = async () => {
    setSending(true)
    try { for (const s of todo) await make(s) } catch (e) { onError(e) } finally { setTimeout(() => setSending(false), 1500) }
  }

  return (
    <div>
      <div className="head">
        <h2>{p.name} <small>วิดีโอ · {p.aspect ?? '16:9'}</small></h2>
        {todo.length > 0
          ? <DoRest n={todo.length} unit="คลิป" secs={videoEstimate(todo.length, quality, live?.queue.avg)} queuedS={live?.queue.eta_s ?? 0} disabled={sending} onClick={makeAll} />
          : allDone && !busy ? <button className="primary" onClick={goEdit}>ไปใส่เสียงพากย์ →</button>
          : <span className="badge">{busy ? `กำลังสร้าง ${busy} คลิป` : 'เลือกวิดีโอให้ครบทุกช็อต'}</span>}
      </div>
      <div className={'next' + (busy ? ' busy' : '')}>👉 {busy ? 'กำลังทำวิดีโอ คลิปจะขึ้นทีละคลิป ปิดหน้านี้ได้ งานยังทำต่อ'
        : todo.length ? `กด “ทำที่เหลือทั้งหมด”: ${todo.length} คลิปแบบ${q?.label ?? ''} ใช้เวลา${duration(videoEstimate(todo.length, quality, live?.queue.avg))} เสร็จแล้วจะแจ้งเตือน`
        : allDone ? 'ทุกช็อตมีวิดีโอแล้ว ดูแล้วเลือกคลิปที่ชอบ แล้วไปขั้น 5 เสียงพากย์ (ข้ามไปตัดต่อได้)'
        : 'แตะคลิปที่ชอบในแต่ละช็อต'}</div>
      <div className="row toolbar">
        <span className="label">คุณภาพ</span>
        <div className="seg small">
          {Object.entries(meta.qualities ?? {}).map(([k, v]) => (
            <button key={k} className={quality === k ? 'on' : ''} onClick={() => setQ(k)}>
              {v.label} <small>{v.size[0]}×{v.size[1]}</small></button>
          ))}
        </div>
        <span className="muted">ความยาวคลิปตามที่วางไว้ในเรื่อง (ร่างยาวสุด 4 วิ) ร่างเร็วกว่าราวครึ่งหนึ่ง ใช้ลองท่าทางก่อน</span>
      </div>
      {shots.map((s, i) => <ShotVideo key={s.id} p={p} s={s} i={i} meta={meta} onError={onError} jobs={jobsOf(s.id)}
        level={levels[s.id!] ?? 'normal'} setLevel={v => setLevels(l => ({ ...l, [s.id!]: v }))}
        end={ends[s.id!] ?? ''} setEnd={v => setEnds(l => ({ ...l, [s.id!]: v }))} make={() => make(s).catch(onError)} />)}
    </div>
  )
}

function ShotVideo({ p, s, i, meta, onError, jobs, level, setLevel, end, setEnd, make }: {
  p: Project; s: Shot; i: number; meta: Meta; onError: (e: unknown) => void; jobs: ReturnType<typeof activeJobs>
  level: string; setLevel: (v: string) => void; end: string; setEnd: (v: string) => void; make: () => void
}) {
  const [motion, setMotion] = useState(s.motion ?? '')
  const saveMotion = (camera = s.camera ?? 'static') =>
    api('PUT', `/api/projects/${p.id}/shots/${s.id}/motion`, { motion, camera }).catch(onError)
  const vertical = p.aspect === '9:16'
  return (
    <div className={'card shot video' + (vertical ? ' vertical' : '')}>
      <div className="video-head">
        <img className="key" src={img(s.chosen!)} alt="" />
        <div className="video-form">
          <div className="row">
            <b>ช็อต {i + 1}</b><ShotStatus s={s} /><span className="muted clip">{s.description}</span>
          </div>
          <label>อะไรเคลื่อนไหวบ้าง (ไทยหรืออังกฤษก็ได้)
            <textarea rows={2} value={motion} onChange={e => setMotion(e.target.value)} onBlur={() => saveMotion()}
              placeholder="เช่น เธอค่อยๆ หันมามองกล้องแล้วยิ้ม ผมปลิวเล็กน้อย" /></label>
          <div className="row wrap">
            <select value={s.camera ?? 'static'} onChange={e => saveMotion(e.target.value)} title="การเคลื่อนกล้อง">
              {Object.entries(meta.cameras ?? {}).map(([k, v]) => <option key={k} value={k}>🎥 {v}</option>)}
            </select>
            <div className="seg small" title="ความแรงของการเคลื่อนไหว">
              {Object.entries(meta.levels ?? {}).map(([k, v]) => <button key={k} className={level === k ? 'on' : ''} onClick={() => setLevel(k)}>{v}</button>)}
            </div>
            <select value={end} onChange={e => setEnd(e.target.value)} title="ให้คลิปจบที่ภาพของอีกช็อต">
              <option value="">จบแบบอิสระ</option>
              {p.shots.filter(x => x.id !== s.id && x.chosen).map(x => <option key={x.id} value={x.id}>จบที่ภาพช็อต {p.shots.indexOf(x) + 1}</option>)}
            </select>
            <button className="ghost" disabled={jobs.length > 0} onClick={make}>{s.takes?.length ? 'สุ่มใหม่' : 'สร้างวิดีโอ'}</button>
          </div>
        </div>
      </div>
      {(s.takes?.length || jobs.length) ? (
        <div className="grid takes">
          {s.takes?.map(t => (
            <div key={t.path} className={'take' + (t.path === s.take ? ' on' : '')}>
              <video src={img(t.path)} controls loop playsInline preload="metadata" />
              <div className="row">
                <button className={t.path === s.take ? 'badge ok' : 'ghost'} onClick={() =>
                  api('PUT', `/api/projects/${p.id}/shots/${s.id}/take`, { path: t.path }).catch(onError)}>
                  {t.path === s.take ? '✓ ใช้คลิปนี้' : 'ใช้คลิปนี้'}</button>
                <span className="muted">{meta.qualities?.[t.quality]?.label} · {(t.frames / 24).toFixed(1)} วิ{t.extended ? ' · ต่อแล้ว' : ''}</span>
                <button className="link" disabled={jobs.length > 0} title="ต่อคลิปนี้ให้ยาวขึ้นราว 2 วินาที"
                  onClick={() => api('POST', `/api/projects/${p.id}/shots/${s.id}/extend`, { path: t.path }).catch(onError)}>ยาวขึ้น +2 วิ</button>
              </div>
            </div>
          ))}
          {jobs.map(j => <div key={j.id} className="take wait"><span>{waitText(j)}</span></div>)}
        </div>
      ) : null}
    </div>
  )
}
