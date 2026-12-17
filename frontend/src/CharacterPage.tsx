import { useEffect, useState } from 'react'
import { activeJobs, api, img, pendingFor, useEngine, waitText, type Character, type Live, type Meta } from './api'
import { EnginePicker } from './EnginePicker'
import { charNextStep, charStatus } from './journey'

const THAI = /[\u0e00-\u0e7f]/
const VIEW_ORDER = ['threeq', 'side', 'full', 'back']

export default function CharacterPage({ live, meta, onError, goBoard }: { live: Live | null; meta: Meta; onError: (e: unknown) => void; goBoard: () => void }) {
  const [list, setList] = useState<Character[]>([])
  const [sel, setSel] = useState<string | 'new' | null>(null)
  const rev = live?.rev

  useEffect(() => {
    api<Character[]>('GET', '/api/characters').then(l => {
      setList(l)
      setSel(s => s ?? (l.length ? l[l.length - 1].id : 'new'))
    }).catch(onError)
  }, [rev, onError])

  const current = list.find(c => c.id === sel)
  return (
    <div className="split">
      <aside className="side">
        {list.map(c => {
          const st = charStatus(c, pendingFor(live?.queue, j => j.target?.character_id === c.id))
          return (
            <button key={c.id} className={'item' + (c.id === sel ? ' on' : '')} onClick={() => setSel(c.id)}>
              {c.hero ? <img src={img(c.hero)} alt="" /> : <span className="ph">👤</span>}
              <span className="item-text">{c.name}<span className={'chip ' + st.key}>{st.label}</span></span>
            </button>
          )
        })}
        <button className={'item add' + (sel === 'new' ? ' on' : '')} onClick={() => setSel('new')}>＋ ตัวละครใหม่</button>
      </aside>
      <section className="main">
        {sel === 'new' && !list.length && <Welcome />}
        {sel === 'new' && <NewCharacter meta={meta} onError={onError} onCreated={c => { setList(l => [...l, c]); setSel(c.id) }} />}
        {current && <CharacterDetail c={current} live={live} meta={meta} onError={onError} goBoard={goBoard} />}
      </section>
    </div>
  )
}

function Welcome() {
  return (
    <div className="card welcome">
      <h2>ยินดีต้อนรับสู่ Story Studio 👋</h2>
      <p>ทำวิดีโอเล่าเรื่องที่ตัวละครหน้าตาเหมือนเดิมทุกช็อต ใน 6 ขั้น</p>
      <ol>
        <li><b>ตัวละคร</b> บรรยายหน้าตาหรือใส่รูป แล้วเลือกหน้าและชุดต้นแบบ 4 มุม</li>
        <li><b>เรื่องและสตอรีบอร์ด</b> เล่าเรื่องเป็นภาษาไทย AI แบ่งช็อตให้ แอปวาดแต่ละช็อตโดยคุมหน้าตัวละครให้เหมือนเดิม</li>
        <li><b>วิดีโอ เสียงพากย์ และตัดต่อ</b> ทำภาพนิ่งให้ขยับ ใส่เสียงพูดหลายภาษา เรียงคลิป ใส่ซับและเพลง แล้วส่งออกเป็น MP4</li>
      </ol>
      <p className="muted">เริ่มจากสร้างตัวละครตัวแรกด้านล่าง ทุกอย่างทำงานในเครื่องนี้ ไม่ส่งขึ้นอินเทอร์เน็ต</p>
    </div>
  )
}

function NewCharacter({ meta, onCreated, onError }: { meta: Meta; onCreated: (c: Character) => void; onError: (e: unknown) => void }) {
  const [name, setName] = useState('')
  const [style, setStyle] = useState('real')
  const [desc, setDesc] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const ok = name.trim() && (desc.trim() || files.length)

  const create = async () => {
    setBusy(true)
    try {
      let c = await api<Character>('POST', '/api/characters', { name, style, description: desc })
      if (files.length) {
        const fd = new FormData()
        files.forEach(f => fd.append('files', f))
        c = await api<Character>('POST', `/api/characters/${c.id}/refs`, fd)
      } else {
        await api('POST', `/api/characters/${c.id}/hero`, { count: 4 })
      }
      onCreated(c)
    } catch (e) { onError(e) } finally { setBusy(false) }
  }

  return (
    <div className="card form">
      <h2>สร้างตัวละครใหม่</h2>
      <label>ชื่อ<input value={name} onChange={e => setName(e.target.value)} placeholder="เช่น นารา" /></label>
      <div className="label">สไตล์</div>
      <div className="seg">
        {Object.entries(meta.styles).map(([k, v]) => (
          <button key={k} className={style === k ? 'on' : ''} onClick={() => setStyle(k)}>{v}</button>
        ))}
      </div>
      <label>บรรยายหน้าตาและการแต่งตัว
        <textarea rows={4} value={desc} onChange={e => setDesc(e.target.value)}
          placeholder="เช่น หญิงสาวอายุ 20 ต้นๆ หน้ากลม มีกระบนจมูก ผมน้ำตาลเข้มมัดจุกสองข้าง ใส่คาร์ดิแกนสีครีมทับเสื้อยืดขาว" />
      </label>
      <label className="drop"
        onDragOver={e => e.preventDefault()}
        onDrop={e => { e.preventDefault(); setFiles(Array.from(e.dataTransfer.files).slice(0, 3)) }}>
        {files.length ? `รูปอ้างอิง ${files.length} รูป: ${files.map(f => f.name).join(', ')}` : 'หรือ ลากรูปตัวละครมาวางที่นี่ (1-3 รูป)'}
        <input type="file" accept="image/*" multiple hidden onChange={e => setFiles(Array.from(e.target.files ?? []).slice(0, 3))} />
      </label>
      <button className="primary" disabled={!ok || busy} onClick={create}>
        {files.length ? 'สร้างตัวละครจากรูป' : 'สร้างหน้าตัวละคร'}
      </button>
    </div>
  )
}

function CharacterDetail({ c, live, meta, onError, goBoard }: { c: Character; live: Live | null; meta: Meta; onError: (e: unknown) => void; goBoard: () => void }) {
  const [count, setCount] = useState(4)
  const [seed, setSeed] = useState('')
  const [engine, setEngine] = useEngine(meta)
  const look = (c.identity || c.description || c.name).trim()
  const [english, setEnglish] = useState(c.en?.[look] ?? '')
  useEffect(() => { setEnglish(c.en?.[look] ?? '') }, [c.id, c.en?.[look]])
  const [zoom, setZoom] = useState<string | null>(null)
  const pending = (kind: string, view?: string) => pendingFor(live?.queue, j =>
    j.target?.character_id === c.id && j.target?.kind === kind && (!view || j.target?.view === view))
  const heroPending = pending('hero'), sheetPending = pending('view')
  const hasSheet = VIEW_ORDER.every(v => c.views[v])
  const [sending, setSending] = useState(false)
  const call = (m: string, u: string, b?: unknown) => {
    setSending(true)
    return api(m, u, b).catch(onError).finally(() => setTimeout(() => setSending(false), 1500))
  }
  const s = seed ? Number(seed) : undefined

  let main: { label: string; run: () => void; disabled?: boolean } | null = { label: 'ไปเขียนเรื่อง →', run: goBoard }
  if (!c.locked) {
    if (!c.hero && c.hero_candidates.length && !heroPending) main = { label: 'แตะเลือกหน้าที่ชอบด้านล่าง', disabled: true, run: () => {} }
    else if (!c.hero) main = { label: heroPending ? 'กำลังสร้างหน้าตัวละคร…' : 'สร้างหน้าตัวละคร', disabled: !!heroPending || !c.description, run: () => call('POST', `/api/characters/${c.id}/hero`, { count, seed: s }) }
    else if (!hasSheet) main = { label: sheetPending ? 'กำลังสร้างชุดต้นแบบ…' : 'สร้างชุดต้นแบบ', disabled: !!sheetPending, run: () => call('POST', `/api/characters/${c.id}/sheet`, { seed: s, engine }) }
    else main = { label: 'ล็อกตัวละคร', disabled: !!sheetPending, run: () => call('POST', `/api/characters/${c.id}/lock`) }
  }

  return (
    <div>
      <div className="head">
        <h2>{c.name} <small>{meta.styles[c.style]}</small> {c.locked && <span className="badge ok">🔒 ล็อกแล้ว พร้อมใช้ในเรื่อง</span>}</h2>
        {main && <button className="primary" disabled={main.disabled || sending} onClick={main.run}>{main.label}</button>}
      </div>
      {c.description && <p className="muted">{c.description}</p>}
      <div className={'next' + (heroPending || sheetPending ? ' busy' : '')}>👉 {charNextStep(c, heroPending, sheetPending)}</div>

      <h3>1. หน้าตัวละคร {!c.locked && c.hero_candidates.length > 1 && <small>แตะเพื่อเลือกภาพที่ชอบ</small>}</h3>
      <div className="grid">
        {c.hero_candidates.map(p => (
          <Thumb key={p} src={p} on={p === c.hero} onZoom={setZoom}
            onPick={c.locked ? undefined : () => call('PUT', `/api/characters/${c.id}/hero`, { path: p })} />
        ))}
        {activeJobs(live?.queue, j => j.target?.character_id === c.id && j.target?.kind === 'hero')
          .map(j => <div key={j.id} className="thumb wait">{waitText(j)}</div>)}
        {!c.locked && c.description && c.hero_candidates.length > 0 && !heroPending &&
          <button className="ghost" onClick={() => call('POST', `/api/characters/${c.id}/hero`, { count, seed: s })}>สุ่มหน้าเพิ่ม</button>}
      </div>

      {c.hero && <>
        <h3>2. ชุดต้นแบบ</h3>
        <div className="grid sheet">
          {VIEW_ORDER.map(v => (
            <div key={v} className="view">
              {c.views[v] ? <Thumb src={c.views[v]} onZoom={setZoom} /> : <div className="thumb wait">{(() => { const j = activeJobs(live?.queue, x => x.target?.character_id === c.id && x.target?.view === v)[0]; return j ? waitText(j) : 'ยังไม่มี' })()}</div>}
              <div className="row"><span>{meta.views[v]}</span>
                {!c.locked && c.views[v] && !pending('view', v) &&
                  <button className="link" onClick={() => call('POST', `/api/characters/${c.id}/views/${v}/reroll`, { engine })}>สุ่มใหม่</button>}
              </div>
            </div>
          ))}
        </div>
      </>}

      {(!c.locked || THAI.test(look)) && <details className="adv"><summary>ปรับละเอียด</summary>
        {!c.locked && <>
          <label>จำนวนหน้าตัวละครที่สุ่ม<input type="number" min={1} max={8} value={count} onChange={e => setCount(Number(e.target.value))} /></label>
          <EnginePicker meta={meta} value={engine} onChange={setEngine} />
          <label>เลขสุ่ม (seed) — เว้นว่างไว้ได้<input value={seed} onChange={e => setSeed(e.target.value.replace(/\D/g, ''))} /></label>
        </>}
        {THAI.test(look) && <label>คำบรรยายตัวละครภาษาอังกฤษที่ส่งให้โมเดล (แอปแปลให้ตอนสร้างภาพ แก้เองได้ ใช้กับภาพใหม่เท่านั้น)
          <textarea rows={3} value={english} placeholder="ยังไม่ได้แปล แอปจะแปลให้ตอนสร้างภาพ"
            onChange={e => setEnglish(e.target.value)}
            onBlur={() => { if (english !== (c.en?.[look] ?? '')) call('PUT', `/api/characters/${c.id}/english`, { english }) }} />
        </label>}
      </details>}
      {zoom && <div className="zoom" onClick={() => setZoom(null)}><img src={img(zoom)} alt="" /></div>}
    </div>
  )
}

export function Thumb({ src, on, onPick, onZoom }: { src: string; on?: boolean; onPick?: () => void; onZoom: (s: string) => void }) {
  return (
    <div className={'thumb' + (on ? ' on' : '') + (onPick ? ' pick' : '')} onClick={onPick}>
      <img src={img(src)} alt="" />
      {on && <span className="check">✓</span>}
      <button className="mag" onClick={e => { e.stopPropagation(); onZoom(src) }}>🔍</button>
    </div>
  )
}
