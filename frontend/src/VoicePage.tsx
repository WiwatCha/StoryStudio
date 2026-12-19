import { useEffect, useState } from 'react'
import { DoRest } from './DoRest'
import { ShotStatus } from './ShotStatus'
import { activeJobs, api, img, waitText, type Character, type Line, type Live, type Meta, type Project, type Shot } from './api'
import ProjectSide, { NewProject, pickCurrent, useProjects } from './ProjectSide'
import { duration, lineFit, mergeLines, moveItem } from './journey'

type Props = {
  live: Live | null; meta: Meta; onError: (e: unknown) => void; sel: string | null; setSel: (id: string) => void
  goVideo: () => void; goEdit: () => void
}

const EMOTION_TH: Record<string, string> = {
  affection: 'อ่อนโยน รักใคร่', amusement: 'ขำ สนุก', anger: 'โกรธ', arousal: 'ตื่นเต้นเร้าใจ', awe: 'ทึ่ง ตะลึง',
  bitterness: 'ขมขื่น', confusion: 'งุนงง', contemplation: 'ครุ่นคิด', contentment: 'พอใจ สบายใจ',
  determination: 'มุ่งมั่น', disgust: 'รังเกียจ', elation: 'ดีใจสุดๆ', enthusiasm: 'กระตือรือร้น', fear: 'กลัว',
  helplessness: 'สิ้นหวัง', longing: 'โหยหา คิดถึง', pride: 'ภูมิใจ', relief: 'โล่งใจ', sadness: 'เศร้า',
  shame: 'อับอาย', surprise: 'ประหลาดใจ',
}
const ENGINE_NAME: Record<string, string> = { voxcpm: 'VoxCPM2', higgs: 'Higgs' }

function EnginePick({ p, meta, onError }: { p: Project; meta: Meta; onError: (e: unknown) => void }) {
  const cur = p.voice_engine ?? 'voxcpm'
  const higgsOk = meta.tts_engines?.higgs?.installed
  const set = (engine: string) => api('PUT', `/api/projects/${p.id}/voice_engine`, { engine }).catch(onError)
  return (
    <div className="row toolbar engine-pick">
      <span className="label">โมเดลเสียง</span>
      <div className="seg small">
        <button className={cur === 'voxcpm' ? 'on' : ''} onClick={() => set('voxcpm')}>VoxCPM2 (แนะนำ)</button>
        <button className={cur === 'higgs' ? 'on' : ''} disabled={!higgsOk} onClick={() => set('higgs')}
          title={higgsOk ? undefined : 'ยังไม่ได้ติดตั้ง'}>Higgs (ใส่อารมณ์){higgsOk ? '' : ' · ยังไม่ได้ติดตั้ง'}</button>
      </div>
      <details className="explain">
        <summary>ⓘ ต่างกันยังไง</summary>
        <div className="explain-body">
          <p><b>VoxCPM2 (แนะนำ)</b>: เร็ว ใช้ RAM ราว 7 GB ออกแบบเสียงจากคำบรรยายได้ และโคลนจากคลิปได้
            ใช้เชิงพาณิชย์ได้เต็มที่ (Apache 2.0) ใส่ในเกมหรือแอปที่ขายได้</p>
          <p><b>Higgs</b>: เลือกอารมณ์ได้ 21 แบบ (โกรธ เศร้า ตื่นเต้น ฯลฯ) แต่ช้ากว่าเล็กน้อย ใช้ RAM ราว 11 GB
            ออกแบบเสียงเองไม่ได้ จึงโคลนจากคลิปของตัวละคร หรือจาก “ตัวอย่างเสียง” ที่ VoxCPM2 ทำไว้</p>
          <p className="muted">ไลเซนส์ Higgs: ทำคลิปลงช่องของตัวเองและหารายได้ได้ ถ้าใส่เครดิต “Boson AI's Higgs Audio”
            ไว้ในคำอธิบายคลิปให้เห็นชัด (แอปทำไฟล์ข้อความเครดิตให้ตอนส่งออก) แต่ห้ามใช้เสียงจาก Higgs
            ในเกม แอป หรือสินค้าที่ขายหรือแจก ถ้าจะใช้แบบนั้นให้เลือก VoxCPM2</p>
        </div>
      </details>
    </div>
  )
}

const clipSeconds = (s: Shot) => {
  const t = s.takes?.find(x => x.path === s.take)
  return t ? t.frames / 24 : s.duration ?? 4
}

export default function VoicePage(props: Props) {
  const { live, meta, onError, sel, setSel } = props
  const [projects, setProjects, loaded] = useProjects(live?.rev, onError)
  const current = pickCurrent(projects, sel)
  return (
    <div className="split">
      <ProjectSide projects={projects} sel={current?.id ?? sel} setSel={setSel} chip={p => {
        const ls = p.shots.flatMap(s => s.lines ?? [])
        return { ok: ls.length > 0 && ls.every(l => l.take), text: ls.length ? `เสียง ${ls.filter(l => l.take).length}/${ls.length}` : 'ยังไม่มีบท' }
      }} />
      <section className="main">
        {loaded && !current && <NewProject meta={meta} onError={onError} onCreated={p => { setProjects(l => [...l, p]); setSel(p.id) }} />}
        {current && <Voices key={current.id} p={current} {...props} />}
      </section>
    </div>
  )
}

function Voices({ p, live, meta, onError, goVideo, goEdit }: Props & { p: Project }) {
  const [chars, setChars] = useState<Character[]>([])
  useEffect(() => { api<Character[]>('GET', '/api/characters').then(setChars).catch(onError) }, [live?.rev, onError])
  const ttsJobs = activeJobs(live?.queue, j => j.engine === 'tts')
  const lineJobs = (lid?: string) => ttsJobs.filter(j => j.target?.line_id === lid)
  if (!p.shots.length || !p.shots.every(s => s.take)) return (
    <div className="card empty">
      <h2>{p.name}</h2>
      <p>ทำวิดีโอให้ครบทุกช็อตก่อน แล้วค่อยใส่เสียงพากย์ (ขั้นนี้ข้ามได้ ถ้าไม่ต้องการเสียงพูด)</p>
      <button className="primary" onClick={goVideo}>← ไปวิดีโอ</button>
    </div>
  )
  const used = [...new Set(p.shots.map(s => s.character_id))].map(id => chars.find(c => c.id === id)).filter(Boolean) as Character[]
  const lines = p.shots.flatMap(s => s.lines ?? [])
  const todo = lines.filter(l => l.text && !l.take && !lineJobs(l.id).length)
  const busy = activeJobs(live?.queue, j => j.target?.project_id === p.id && j.target?.kind === 'line').length
  const over = p.shots.some(s => (s.lines ?? []).some(l => {
    const t = l.takes?.find(x => x.path === l.take)
    return t && lineFit(l.offset, t.seconds, clipSeconds(s)).over > 0
  }))
  return (
    <div>
      <div className="head">
        <h2>{p.name} <small>เสียงพากย์</small></h2>
        {todo.length > 0
          ? <DoRest n={todo.length} unit="บรรทัด" secs={todo.length * (live?.queue.avg?.tts || 25)} queuedS={live?.queue.eta_s ?? 0}
              onClick={() => api('POST', `/api/projects/${p.id}/voice`).catch(onError)} />
          : <button className="primary" disabled={busy > 0} onClick={goEdit}>ไปตัดต่อ →</button>}
      </div>
      <div className={'next' + (busy ? ' busy' : '')}>👉 {busy ? `กำลังสร้างเสียง ${busy} บรรทัด ราว${duration(busy * (live?.queue.avg?.tts || 25))}`
        : !lines.length ? 'ตั้งเสียงผู้บรรยายและตัวละคร แล้วพิมพ์บทพูดในแต่ละช็อต (ไม่ใส่ก็ได้ ข้ามไปตัดต่อได้เลย)'
        : todo.length ? `กด “ทำที่เหลือทั้งหมด”: ${todo.length} บรรทัดที่ยังไม่มีเสียง`
        : over ? 'บางบรรทัดยาวกว่าคลิป: ย่อบท เลื่อนจุดเริ่ม หรือไปขั้นวิดีโอกด “ยาวขึ้น”'
        : 'ฟังแล้วเลือกเสียงที่ชอบ แล้วไปขั้น 6 ตัดต่อ'}</div>

      <EnginePick p={p} meta={meta} onError={onError} />
      <div className="voices">
        <NarratorCard p={p} meta={meta} onError={onError} busy={ttsJobs.some(j => j.target?.kind === 'voice_preview' && j.target?.project_id === p.id)} />
        {used.map(c => <CharVoice key={c.id} c={c} meta={meta} onError={onError}
          busy={ttsJobs.some(j => j.target?.kind === 'voice_preview' && j.target?.character_id === c.id)} />)}
      </div>

      {p.shots.map((s, i) => <ShotLines key={s.id} p={p} s={s} i={i} meta={meta} chars={used} onError={onError} jobsOf={lineJobs} />)}
    </div>
  )
}

function VoiceDesign({ value, presets, onSave }: { value: string; presets: Record<string, string>; onSave: (v: string) => void }) {
  const [text, setText] = useState(value)
  useEffect(() => setText(value), [value])
  return (
    <>
      <div className="chips">
        {Object.entries(presets).map(([k, v]) => <button key={k} className={'chip' + (v === value ? ' on' : '')} onClick={() => onSave(v)}>{k}</button>)}
      </div>
      <label>คำบรรยายเสียง (ภาษาอังกฤษได้ผลดีที่สุด)
        <textarea rows={2} value={text} onChange={e => setText(e.target.value)} onBlur={() => text !== value && onSave(text)} /></label>
    </>
  )
}

function NarratorCard({ p, meta, onError, busy }: { p: Project; meta: Meta; onError: (e: unknown) => void; busy: boolean }) {
  const n = { instruct: Object.values(meta.voice_presets ?? {})[0] ?? '', ...p.narrator }  // older stories have none saved
  return (
    <div className="card voice-card">
      <div className="row"><b>🎙️ ผู้บรรยาย</b><span className="muted">เสียงเล่าเรื่องของเรื่องนี้</span></div>
      <VoiceDesign value={n.instruct} presets={meta.voice_presets ?? {}}
        onSave={v => api('PUT', `/api/projects/${p.id}/narrator`, { instruct: v }).catch(onError)} />
      <Preview path={n.preview} busy={busy} make={() => api('POST', `/api/projects/${p.id}/narrator/preview`, { lang: 'th' }).catch(onError)} />
    </div>
  )
}

function CharVoice({ c, meta, onError, busy }: { c: Character; meta: Meta; onError: (e: unknown) => void; busy: boolean }) {
  const v = c.voice ?? {}
  const mode = v.mode ?? 'design'
  const upload = (f: File) => {
    const fd = new FormData(); fd.append('file', f)
    api('POST', `/api/characters/${c.id}/voice/ref`, fd).catch(onError)
  }
  return (
    <div className="card voice-card">
      <div className="row">
        {c.hero && <img className="avatar" src={img(c.hero)} alt="" />}<b>{c.name}</b>
        <div className="seg small">
          <button className={mode === 'design' ? 'on' : ''} onClick={() => api('PUT', `/api/characters/${c.id}/voice`, { mode: 'design' }).catch(onError)}>ออกแบบเสียง</button>
          <button className={mode === 'clone' ? 'on' : ''} onClick={() => api('PUT', `/api/characters/${c.id}/voice`, { mode: 'clone' }).catch(onError)}>โคลนจากคลิป</button>
        </div>
      </div>
      {mode === 'design'
        ? <VoiceDesign value={v.instruct ?? ''} presets={meta.voice_presets ?? {}}
            onSave={x => api('PUT', `/api/characters/${c.id}/voice`, { mode: 'design', instruct: x }).catch(onError)} />
        : <div className="row wrap">
            {v.ref ? <><span className="muted">คลิปต้นแบบ</span><audio controls preload="none" src={img(v.ref)} /></> : <span className="muted">ยังไม่มีคลิปต้นแบบ</span>}
            <label className="ghost file">{v.ref ? 'เปลี่ยนคลิป' : 'เลือกคลิปเสียง'}<input type="file" accept="audio/*" hidden
              onChange={e => e.target.files?.[0] && upload(e.target.files[0])} /></label>
            <span className="muted">คลิปเสียงพูดชัดๆ ของตัวละคร ยาว 10–30 วินาที ไม่มีเพลงหรือเสียงอื่นปน ใช้เฉพาะเสียงที่คุณมีสิทธิ์ใช้</span>
          </div>}
      <Preview path={v.preview} busy={busy} disabled={mode === 'clone' && !v.ref}
        make={() => api('POST', `/api/characters/${c.id}/voice/preview`, { lang: 'th' }).catch(onError)} />
    </div>
  )
}

function Preview({ path, busy, make, disabled }: { path?: string | null; busy: boolean; make: () => void; disabled?: boolean }) {
  return (
    <div className="row">
      {path && !busy && <><span className="muted">ตัวอย่าง</span><audio controls preload="none" src={img(path)} /></>}
      <button className="ghost" disabled={busy || disabled} onClick={make}>{busy ? 'กำลังสร้างตัวอย่าง…' : path ? 'สร้างตัวอย่างใหม่' : 'ฟังตัวอย่าง'}</button>
    </div>
  )
}

function ShotLines({ p, s, i, meta, chars, onError, jobsOf }: {
  p: Project; s: Shot; i: number; meta: Meta; chars: Character[]; onError: (e: unknown) => void
  jobsOf: (lid?: string) => ReturnType<typeof activeJobs>
}) {
  const [lines, setLines] = useState<Line[]>(s.lines ?? [])
  const [server, setServer] = useState<Line[]>(s.lines ?? [])
  const key = JSON.stringify(s.lines ?? [])
  useEffect(() => {  // keep text that is still being typed when a take lands or a new line gets its id
    setLines(local => mergeLines(local, s.lines ?? [], server))
    setServer(s.lines ?? [])
  }, [key])  // eslint-disable-line react-hooks/exhaustive-deps
  const save = (ls: Line[]) => {
    setLines(ls)
    api('PUT', `/api/projects/${p.id}/shots/${s.id}/lines`, ls.map(({ takes: _t, take: _k, ...x }) => x)).catch(onError)
  }
  const edit = (k: number, patch: Partial<Line>) => setLines(ls => ls.map((x, j) => j === k ? { ...x, ...patch } : x))
  const clip = clipSeconds(s)
  const speaker = (id: string) => id === 'narrator' ? 'ผู้บรรยาย' : chars.find(c => c.id === id)?.name ?? '?'
  const add = () => save([...lines, { speaker: lines.at(-1)?.speaker ?? 'narrator', lang: lines.at(-1)?.lang ?? 'th', text: '', offset: 0.3 }])
  return (
    <div className="card shot voice-shot">
      <div className="video-head">
        {s.take && <video className="key" src={img(s.take)} controls playsInline preload="metadata" />}
        <div className="video-form">
          <div className="row"><b>ช็อต {i + 1}</b><ShotStatus s={s} /><span className="muted clip">{s.description}</span><span className="badge">คลิปยาว {clip.toFixed(1)} วิ</span></div>
          {lines.map((ln, k) => {
            const take = ln.takes?.find(t => t.path === ln.take)
            const fit = take ? lineFit(ln.offset, take.seconds, clip) : null
            const jobs = jobsOf(ln.id)
            return (
              <div key={ln.id ?? k} className="line">
                <div className="row wrap">
                  <select value={ln.speaker} onChange={e => save(lines.map((x, j) => j === k ? { ...x, speaker: e.target.value } : x))}>
                    <option value="narrator">🎙️ ผู้บรรยาย</option>
                    {chars.map(c => <option key={c.id} value={c.id}>🗣️ {c.name}</option>)}
                  </select>
                  <select value={ln.engine ?? ''} title="โมเดลเสียงของบรรทัดนี้"
                    onChange={e => save(lines.map((x, j) => j === k ? { ...x, engine: e.target.value || null,
                      emotion: (e.target.value || p.voice_engine || 'voxcpm') === 'higgs' ? x.emotion : null } : x))}>
                    <option value="">ตามเรื่อง ({ENGINE_NAME[p.voice_engine ?? 'voxcpm']})</option>
                    <option value="voxcpm">VoxCPM2</option>
                    <option value="higgs" disabled={!meta.tts_engines?.higgs?.installed}>Higgs</option>
                  </select>
                  {(ln.engine || p.voice_engine || 'voxcpm') === 'higgs' && (
                    <select value={ln.emotion ?? ''} title="อารมณ์ (Higgs)"
                      onChange={e => save(lines.map((x, j) => j === k ? { ...x, emotion: e.target.value || null } : x))}>
                      <option value="">อารมณ์: ปกติ</option>
                      {(meta.higgs_emotions ?? []).map(m => <option key={m} value={m}>{EMOTION_TH[m] ?? m}</option>)}
                    </select>
                  )}
                  <label className="inline">เริ่มที่ <input className="num" type="number" step={0.1} min={0} value={ln.offset}
                    onChange={e => edit(k, { offset: Number(e.target.value) })} onBlur={() => save(lines)} /> วิ</label>
                  <span className="card-tools">
                    <button aria-label="เลื่อนขึ้น" title="เลื่อนขึ้น" disabled={k === 0} onClick={() => save(moveItem(lines, k, k - 1))}>↑</button>
                    <button aria-label="เลื่อนลง" title="เลื่อนลง" disabled={k === lines.length - 1} onClick={() => save(moveItem(lines, k, k + 1))}>↓</button>
                    <button className="danger" onClick={() => save(lines.filter((_, j) => j !== k))}>ลบ</button>
                  </span>
                </div>
                <textarea rows={2} value={ln.text} placeholder={`บทของ${speaker(ln.speaker)} พิมพ์ภาษาไทย อังกฤษ ญี่ปุ่น หรือจีน (โมเดลดูภาษาจากข้อความเอง)`}
                  onChange={e => edit(k, { text: e.target.value })} onBlur={() => save(lines)} />
                <div className="row wrap">
                  <button className="ghost" disabled={!ln.id || !ln.text || jobs.length > 0} onClick={() =>
                    api('POST', `/api/projects/${p.id}/shots/${s.id}/lines/${ln.id}/voice`, { count: 1 }).catch(onError)}>
                    {ln.takes?.length ? 'สุ่มเสียงใหม่' : 'สร้างเสียง'}</button>
                  {jobs.map(j => <span key={j.id} className="muted">⏳ {waitText(j)}</span>)}
                  {fit && (fit.over > 0
                    ? <span className="warn-text">⚠️ เสียงจบที่ {fit.end} วิ ยาวเกินคลิป {fit.over} วิ: ย่อบท เลื่อนจุดเริ่ม หรือทำคลิปให้ยาวขึ้นในขั้นวิดีโอ</span>
                    : <span className="muted">เสียง {take!.seconds} วิ · จบที่ {fit.end}/{clip.toFixed(1)} วิ</span>)}
                </div>
                {!!ln.takes?.length && (
                  <div className="row wrap takes-audio">
                    {ln.takes.map((t, n) => (
                      <div key={t.path} className={'atake' + (t.path === ln.take ? ' on' : '')}>
                        <audio controls preload="none" src={img(t.path)} />
                        <button className={t.path === ln.take ? 'badge ok' : 'ghost'} onClick={() =>
                          api('PUT', `/api/projects/${p.id}/shots/${s.id}/lines/${ln.id}/take`, { path: t.path }).catch(onError)}>
                          {t.path === ln.take ? `✓ ใช้เสียง ${n + 1}` : `ใช้เสียง ${n + 1}`}</button>
                        <span className="muted">{ENGINE_NAME[t.engine ?? 'voxcpm']}{t.emotion ? ' · ' + (EMOTION_TH[t.emotion] ?? t.emotion) : ''}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )
          })}
          <button className="link" onClick={add}>＋ เพิ่มบทพูด</button>
        </div>
      </div>
    </div>
  )
}
