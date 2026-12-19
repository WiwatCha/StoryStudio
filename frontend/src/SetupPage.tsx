import { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import { packCheck, pct } from './setupView'

type Model = { id: string; name: string; use: string; gb: number; licence: string; licence_url: string; terms?: string; gated?: boolean; convert?: string; installed: boolean; repo?: string; found?: string | null; in_place?: string | null }
type Pack = { id: string; name: string; about: string; required: boolean; gb: number; installed: boolean; models: Model[]; engine: string }
type Engine = { id: string; name: string; version: string; installed: boolean; in_place?: string | null; found?: string | null }
export type Setup = { packaged: boolean; ready: boolean; packs?: Pack[]; engines?: Engine[]; free_gb?: number; ram_gb?: number; apple_silicon?: boolean
  data_dir?: string | null; data_backup?: string | null; installing?: string | null; model?: string | null; done?: number; total?: number; error?: string | null; need_login?: boolean; has_token?: boolean }

export function useSetup() {
  const [s, setS] = useState<Setup | null>(null)
  const load = useCallback(() => api<Setup>('GET', '/api/setup').then(setS).catch(() => setS({ packaged: false, ready: true })), [])
  useEffect(() => { load() }, [load])
  useEffect(() => { if (s?.installing) { const t = setTimeout(load, 1000); return () => clearTimeout(t) } }, [s, load])
  return [s, load] as const
}

/** First run of the installed app: pick model packs, read each licence, download with progress. */
export default function SetupPage({ s, reload, onError, done }: { s: Setup; reload: () => void; onError: (e: unknown) => void; done: () => void }) {
  const [accepted, setAccepted] = useState<Record<string, boolean>>({})
  const [token, setToken] = useState('')
  const mac = { apple_silicon: !!s.apple_silicon, ram_gb: s.ram_gb ?? 0, free_gb: s.free_gb ?? 0 }
  const install = (p: Pack) => api('POST', '/api/setup/install', { pack: p.id, accept: p.models.map(m => m.id) }).then(reload).catch(onError)
  const use = (mid: string, path?: string) => api('POST', '/api/setup/use', { model: mid, path }).then(reload).catch(onError)
  const [folder, setFolder] = useState<Record<string, string>>({})
  const saveToken = () => api('POST', '/api/setup/token', { token }).then(() => { setToken(''); reload() }).catch(onError)
  return (
    <div className="home setup">
      <div className="card hero-card">
        <h2>ตั้งค่าครั้งแรก</h2>
        <p className="muted">Story Studio วาดภาพ ทำวิดีโอ และเสียง ด้วยโมเดลที่รันในเครื่องนี้ทั้งหมด ไม่ส่งงานของคุณขึ้นเน็ต
          โมเดลไม่ได้มากับตัวแอป ต้องดาวน์โหลดจากแหล่งทางการครั้งเดียว เลือกชุดที่ต้องการ อ่านเงื่อนไขของแต่ละโมเดลแล้วกดติดตั้ง</p>
        <div className="row wrap mac-info">
          <span className={'chip ' + (s.apple_silicon ? 'ready' : 'draft')}>{s.apple_silicon ? '✓ Mac ชิป Apple' : '✕ ไม่ใช่ Mac ชิป Apple'}</span>
          <span className="chip">RAM {s.ram_gb} GB</span><span className="chip">ว่าง {s.free_gb} GB</span>
        </div>
        {s.data_backup && <p className="small">📚 ใช้เรื่องและตัวละครชุดเดิมที่ <code>{s.data_dir}</code> สำรองไว้ก่อนแล้วที่ <code>{s.data_backup}</code>
          <br /><span className="muted">อย่าเปิด start.command พร้อมกับแอปนี้ ถ้าเปิดซ้อน ตัวที่เปิดทีหลังจะแจ้งเตือนแล้วปิดตัวเอง</span></p>}
        {s.ready && <button className="primary" onClick={done}>เริ่มใช้ Story Studio →</button>}
      </div>
      {s.error && <div className="warn">⚠️ {s.error}</div>}
      <div className="pack-grid">
        {s.packs?.map(p => {
          const c = packCheck({ ...p, models: p.models.filter(m => !m.installed && !m.found) }, mac)
          const busy = s.installing === p.id
          const toGet = p.models.filter(m => !m.installed && !m.found)  // only these need a download
          const eng = s.engines?.find(e => e.id === p.engine)
          const useAll = [...(eng && !eng.installed && eng.found ? [eng.id] : []), ...p.models.filter(m => !m.installed && m.found).map(m => m.id)]
          const gated = toGet.some(m => m.gated)
          return (
            <div key={p.id} className={'card pack' + (p.installed ? ' done' : '')}>
              <div className="row"><b>{p.name}</b>{p.required && <span className="chip">จำเป็น</span>}
                <span className="grow" /><span className="muted">{p.gb} GB</span></div>
              <p className="muted">{p.about}</p>
              {eng && <div className="engine-line">{eng.installed ? '✓' : '○'} {eng.name} {eng.version}
                {eng.in_place && <span className="chip ready found">ใช้จากที่เดิม</span>}
                {!eng.installed && eng.found && <span className="chip ready found">พบในเครื่องแล้ว</span>}
                {!eng.installed && !eng.found && <span className="muted small"> · สร้างใหม่ตอนติดตั้ง (ราว 1 GB)</span>}</div>}
              <ul className="models">{p.models.map(m => (
                <li key={m.id}>
                  {m.installed ? '✓' : '○'} <b>{m.name}</b> <span className="muted">· {m.use} · {m.gb} GB</span>
                  {m.in_place && <span className="chip ready found">ใช้จากที่เดิม</span>}
                  {!m.installed && m.found && <span className="found-row"><span className="chip ready found">พบในเครื่องแล้ว</span>
                    <button className="link" onClick={() => use(m.id)}>ใช้ที่มีอยู่ (ไม่ต้องโหลด)</button>
                    <span className="muted small path">{m.found}</span></span>}
                  {!m.installed && !m.found && <details className="pick-folder"><summary>มีโมเดลนี้อยู่ที่อื่นแล้ว?</summary>
                    <span className="row"><input value={folder[m.id] ?? ''} onChange={e => setFolder(f => ({ ...f, [m.id]: e.target.value }))}
                      placeholder="วางที่อยู่โฟลเดอร์ เช่น ~/Downloads/FLUX2-Klein-4B" />
                      <button className="ghost" disabled={!folder[m.id]} onClick={() => use(m.id, folder[m.id])}>ตรวจและใช้</button></span></details>}
                  <br />
                  <a href={m.licence_url} target="_blank" rel="noreferrer">{m.licence}</a>{m.terms && <span className="terms"> · {m.terms}</span>}
                </li>))}</ul>
              {!p.installed && useAll.length > 0 && !busy &&
                <button className="primary use-all" onClick={() => useAll.reduce(
                  (q, id) => q.then(() => api('POST', '/api/setup/use', { model: id })), Promise.resolve() as Promise<unknown>).then(reload).catch(onError)}>
                  ใช้ของที่พบในเครื่อง {useAll.length} อย่าง (ไม่ต้องดาวน์โหลด)</button>}
              {p.installed ? <span className="chip ready">ติดตั้งแล้ว</span> : busy ? (
                <div className="dl">
                  <div className="muted">กำลังโหลด {p.models.find(m => m.id === s.model)?.name ?? ''} · {pct(s.done ?? 0, s.total ?? 0)}%
                    {' '}({((s.done ?? 0) / 2 ** 30).toFixed(1)} / {((s.total ?? 0) / 2 ** 30).toFixed(1)} GB)</div>
                  <div className="bar"><i style={{ width: `${pct(s.done ?? 0, s.total ?? 0)}%` }} /></div>
                  <div className="muted small">ปิดแอปได้ เปิดใหม่แล้วกดติดตั้งอีกครั้ง จะโหลดต่อจากที่ค้าง</div>
                </div>
              ) : (toGet.length > 0 || (eng && !eng.installed && !eng.found)) && <>
                {gated && <div className="login">
                  <p className="small">โมเดลนี้ต้อง ① เข้าสู่ระบบ Hugging Face ② กดยอมรับเงื่อนไขในหน้าโมเดล
                    ③ สร้าง token (สิทธิ์ read) แล้ววางที่นี่ เก็บไว้ใน Keychain ของ Mac เท่านั้น</p>
                  {s.has_token ? <span className="chip ready">มี token แล้ว</span> : <div className="row">
                    <input type="password" value={token} onChange={e => setToken(e.target.value)} placeholder="hf_…" autoComplete="off" />
                    <button className="ghost" disabled={!token.startsWith('hf_')} onClick={saveToken}>บันทึก token</button></div>}
                </div>}
                <label className="check"><input type="checkbox" checked={!!accepted[p.id]} onChange={e => setAccepted(a => ({ ...a, [p.id]: e.target.checked }))} />
                  ฉันอ่านและยอมรับเงื่อนไขการใช้ของโมเดลในชุดนี้</label>
                {c.warn && <div className={c.ok ? 'warn-text small' : 'warn'}>{c.warn}</div>}
                <button className="primary" disabled={!accepted[p.id] || !c.ok || !!s.installing || (gated && !s.has_token)} onClick={() => install(p)}>
                  ดาวน์โหลด {[...(eng && !eng.installed && !eng.found ? [eng.name] : []), ...toGet.map(m => m.name)].join(', ')} (ต้องใช้พื้นที่ราว {c.need_gb + (eng && !eng.installed && !eng.found ? 1 : 0)} GB)</button>
              </>}
            </div>
          )
        })}
      </div>
    </div>
  )
}
