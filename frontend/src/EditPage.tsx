import { useEffect, useState } from 'react'
import { activeJobs, api, img, type Edit, type Live, type Meta, type Project } from './api'
import ProjectSide, { NewProject, pickCurrent, useProjects } from './ProjectSide'
import { clipLength, moveItem } from './journey'
import { Timeline } from './Timeline'

type Props = {
  live: Live | null; meta: Meta; onError: (e: unknown) => void; sel: string | null; setSel: (id: string) => void
  goVideo: () => void; goTab: (t: 'board' | 'video' | 'voice') => void
}
const DEFAULT: Edit = { order: [], trims: {}, xfade: 0.3, subs: {}, burn: true, music: null, music_vol: 0.25, keep_audio: true, strip: true, higgs_credit: true, ai_label: false, ai_note: true }

export default function EditPage(props: Props) {
  const { live, meta, onError, sel, setSel } = props
  const [projects, setProjects, loaded] = useProjects(live?.rev, onError)
  const current = pickCurrent(projects, sel)
  return (
    <div className="split">
      <ProjectSide projects={projects} sel={current?.id ?? sel} setSel={setSel} chip={p => ({
        ok: !!p.exports?.length, text: p.exports?.length ? `ส่งออกแล้ว ${p.exports.length} ครั้ง` : 'ยังไม่ส่งออก' })} />
      <section className="main">
        {loaded && !current && <NewProject meta={meta} onError={onError} onCreated={p => { setProjects(l => [...l, p]); setSel(p.id) }} />}
        {current && <Editor key={current.id} p={current} {...props} />}
      </section>
    </div>
  )
}

function Editor({ p, live, onError, goVideo, goTab }: Props & { p: Project }) {
  const usesHiggs = p.shots.some(s => (s.lines ?? []).some(l => l.takes?.find(t => t.path === l.take)?.engine === 'higgs'))
  const [e, setE] = useState<Edit>({ ...DEFAULT, ...p.edit })
  useEffect(() => { setE(x => ({ ...x, music: p.edit?.music ?? null })) }, [p.edit?.music])
  const [drag, setDrag] = useState<number | null>(null)
  const save = (next: Edit) => { setE(next); api('PUT', `/api/projects/${p.id}/edit`, next).catch(onError) }
  const ids = p.shots.map(s => s.id!)
  const order = [...e.order.filter(i => ids.includes(i)), ...ids.filter(i => !e.order.includes(i))]
  const missing = p.shots.findIndex(s => !s.take)
  const exporting = activeJobs(live?.queue, j => j.target?.kind === 'export' && j.target?.project_id === p.id)[0]
  const failed = [...(live?.queue.jobs ?? [])].reverse().find(j => j.target?.kind === 'export' && j.target?.project_id === p.id
    && j.status === 'failed' && (j.finished ?? 0) > Date.now() / 1000 - 900
    && !(p.exports ?? []).some(x => x.created > (j.finished ?? 0)))  // a later export worked

  const toClip = (sid: string) => document.getElementById('clip-' + sid)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  if (!p.shots.length || missing >= 0) return (
    <div>
      <div className="card empty">
        <h2>{p.name}</h2>
        <p>{p.shots.length ? `ช็อต ${missing + 1} ยังไม่มีวิดีโอที่เลือก` : 'เรื่องนี้ยังไม่มีช็อต'} ทำวิดีโอให้ครบทุกช็อตก่อนตัดต่อ ไทม์ไลน์ด้านล่างบอกว่ายังขาดอะไร</p>
        <button className="primary" onClick={goVideo}>← ไปขั้นวิดีโอ</button>
      </div>
      {p.shots.length > 0 && <Timeline p={p} e={e} order={order} onClip={() => goTab('board')} go={goTab} />}
    </div>
  )
  const frames = (sid: string) => { const s = p.shots.find(x => x.id === sid)!; return s.takes?.find(t => t.path === s.take)?.frames ?? 97 }
  const lens = order.map(sid => clipLength(frames(sid), e.trims[sid]))
  const total = lens.reduce((a, b) => a + b, 0) - e.xfade * Math.max(0, order.length - 1)
  const setTrim = (sid: string, k: 0 | 1, v: string) => {
    const cur = e.trims[sid] ?? [0, null]
    const t: [number, number | null] = k === 0 ? [Number(v) || 0, cur[1]] : [cur[0], v === '' ? null : Number(v)]
    setE({ ...e, trims: { ...e.trims, [sid]: t } })
  }
  const exportNow = async () => {
    try { await api('PUT', `/api/projects/${p.id}/edit`, { ...e, order }); await api('POST', `/api/projects/${p.id}/export`) }
    catch (err) { onError(err) }
  }
  const music = async (f: File) => {
    const fd = new FormData(); fd.append('file', f)
    await api('POST', `/api/projects/${p.id}/music`, fd).catch(onError)
  }

  return (
    <div>
      <div className="head">
        <h2>{p.name} <small>ตัดต่อ · ยาว {total.toFixed(1)} วินาที</small></h2>
        <button className="primary" disabled={!!exporting} onClick={exportNow}>{exporting ? 'กำลังส่งออก…' : 'ส่งออก MP4'}</button>
      </div>
      <div className={'next' + (exporting ? ' busy' : '')}>👉 {exporting ? 'กำลังรวมคลิป ใส่ซับและเพลง ไม่ถึง 1 นาที'
        : p.exports?.length ? 'ส่งออกแล้ว ดาวน์โหลดได้ด้านล่าง ปรับแล้วส่งออกใหม่ได้ทุกเมื่อ'
        : 'ลากเรียงคลิป ตัดหัวท้าย ใส่ซับ เลือกเพลง แล้วกด “ส่งออก MP4”'}</div>
      {failed && !exporting && <div className="warn">⚠️ ส่งออกไม่สำเร็จ: {failed.error?.split('\n').filter(Boolean).pop()}</div>}

      <Timeline p={p} e={e} order={order} onClip={toClip} go={goTab} />
      <div className="timeline">
        {order.map((sid, k) => {
          const s = p.shots.find(x => x.id === sid)!
          const n = ids.indexOf(sid) + 1
          const tr = e.trims[sid] ?? [0, null]
          return (
            <div key={sid} id={'clip-' + sid} className={'card clip' + (drag === k ? ' dragging' : '')} draggable
              onDragStart={() => setDrag(k)} onDragOver={ev => ev.preventDefault()}
              onDrop={() => { if (drag !== null) save({ ...e, order: moveItem(order, drag, k) }); setDrag(null) }}>
              <div className="row"><b>{k + 1}. ช็อต {n}</b><span className="muted">{lens[k].toFixed(1)} วิ · ลากเพื่อสลับ</span></div>
              <video src={img(s.take!)} controls playsInline preload="metadata" />
              <div className="row trims">
                <label>เริ่ม <input type="number" step={0.1} min={0} value={tr[0]} onChange={ev => setTrim(sid, 0, ev.target.value)} onBlur={() => save(e)} /></label>
                <label>จบ <input type="number" step={0.1} min={0} value={tr[1] ?? ''} placeholder={(frames(sid) / 24).toFixed(1)}
                  onChange={ev => setTrim(sid, 1, ev.target.value)} onBlur={() => save(e)} /></label>
              </div>
              <input value={e.subs[sid] ?? ''} placeholder="ซับไตเติล (ว่างไว้ = ไม่มี)"
                onChange={ev => setE({ ...e, subs: { ...e.subs, [sid]: ev.target.value } })} onBlur={() => save(e)} />
              {!e.subs[sid] && <button className="link" onClick={() => save({ ...e, subs: { ...e.subs, [sid]: s.description } })}>ใช้คำบรรยายช็อต</button>}
              {!e.subs[sid] && !!s.lines?.some(l => l.take && l.text) && <button className="link" onClick={() =>
                save({ ...e, subs: { ...e.subs, [sid]: s.lines!.filter(l => l.take && l.text).map(l => l.text).join(' ') } })}>ใช้บทพูด</button>}
            </div>
          )
        })}
      </div>

      <div className="card form settings">
        <label>ภาพเชื่อมระหว่างคลิป {e.xfade.toFixed(1)} วินาที
          <input type="range" min={0} max={1} step={0.1} value={e.xfade} onChange={ev => save({ ...e, xfade: Number(ev.target.value) })} /></label>
        <label className="check"><input type="checkbox" checked={e.burn} onChange={ev => save({ ...e, burn: ev.target.checked })} />
          ฝังซับในวิดีโอ (ไม่ติ๊ก = ได้ไฟล์ .srt แยก)</label>
        <label className="check"><input type="checkbox" checked={e.keep_audio} onChange={ev => save({ ...e, keep_audio: ev.target.checked })} />
          ใช้เสียงที่ LTX สร้างมากับคลิป</label>
        <div className="row wrap">
          <span className="label">เพลงประกอบ</span>
          <span className="muted">{e.music ? '🎵 ' + e.music.split('/').pop() : 'ยังไม่มี'}</span>
          <label className="ghost file">เลือกไฟล์เพลง<input type="file" accept="audio/*" hidden onChange={ev => ev.target.files?.[0] && music(ev.target.files[0])} /></label>
          {e.music && <button className="link danger" onClick={() => save({ ...e, music: null })}>เอาออก</button>}
        </div>
        {e.music && <label>ความดังเพลง {Math.round(e.music_vol * 100)}%
          <input type="range" min={0} max={1} step={0.05} value={e.music_vol} onChange={ev => save({ ...e, music_vol: Number(ev.target.value) })} /></label>}
        <label className="check strong"><input type="checkbox" checked={e.strip} onChange={ev => save({ ...e, strip: ev.target.checked })} />
          ล้าง metadata ตอนส่งออก</label>
        <p className="muted hint">ไม่มี prompt ชื่อโมเดล หรือที่อยู่ไฟล์ติดไปกับวิดีโอและภาพนิ่ง (บันทึกที่มาไว้ในเครื่องนี้แทน)</p>
        <label className="check strong"><input type="checkbox" checked={e.ai_label ?? false} onChange={ev => save({ ...e, ai_label: ev.target.checked })} />
          ใส่ป้าย “สร้างด้วย AI” มุมขวาบนของวิดีโอ</label>
        <label className="check"><input type="checkbox" checked={e.ai_note ?? true} onChange={ev => save({ ...e, ai_note: ev.target.checked })} />
          ทำไฟล์ข้อความ “AI.txt” ข้างวิดีโอ ไว้คัดลอกไปใส่คำอธิบายคลิป</label>
        <p className="muted hint">หลายแพลตฟอร์ม (YouTube, TikTok, Facebook) ให้ติดป้ายว่าเป็นเนื้อหาที่สร้างด้วย AI ตอนอัปโหลด และเงื่อนไขของ FLUX กับ VoxCPM ก็ขอให้บอกผู้ชม</p>
        {usesHiggs && <>
          <label className="check strong"><input type="checkbox" checked={e.higgs_credit ?? true}
            onChange={ev => save({ ...e, higgs_credit: ev.target.checked })} />ทำไฟล์เครดิต Higgs ให้ด้วย</label>
          <p className="warn-text hint">มีเสียงพากย์จาก Higgs: ถ้าลงคลิปหารายได้ ต้องใส่ “This audio was created with Boson AI's Higgs Audio”
            ในคำอธิบายคลิปให้เห็นชัด แอปจะเขียนไว้ในไฟล์ “credits.txt” ข้างวิดีโอ และห้ามใช้เสียงนี้ในเกมหรือแอปที่ขายหรือแจก</p>
        </>}
      </div>

      {p.exports?.length ? (
        <div className="card exports">
          <h3>ไฟล์ที่ส่งออก</h3>
          {[...p.exports].reverse().map(x => (
            <div key={x.path} className="row">
              <span>🎬 {x.path.split('/').pop()}</span>
              <span className="muted">{new Date(x.created * 1000).toLocaleString('th-TH')}</span>
              <a className="ghost" href={img(x.path)} download>ดาวน์โหลด</a>
              <button className="ghost" onClick={() => api('POST', `/api/projects/${p.id}/reveal`, { path: x.path }).catch(onError)}>เปิดใน Finder</button>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}
