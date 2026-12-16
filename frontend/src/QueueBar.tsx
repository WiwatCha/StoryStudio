import { api, type Live } from './api'

const ENGINE: Record<string, string> = { zimage: 'Z-Image', flux2: 'FLUX.2', ltx: 'LTX วิดีโอ' }
const mins = (s: number) => s < 60 ? `${Math.max(1, Math.round(s))} วินาที` : `${Math.round(s / 60)} นาที`

export default function QueueBar({ live, onError }: { live: Live | null; onError: (e: unknown) => void }) {
  if (!live) return <footer className="queue"><span className="muted">กำลังเชื่อมต่อ…</span></footer>
  const { queue: q, ram } = live
  const cur = q.current
  const [done, total] = cur?.progress ?? [0, 0]
  const pct = total ? Math.round((100 * done) / total) : 0
  const ramPct = Math.round((100 * ram.used_gb) / ram.total_gb)
  const lastFail = [...q.jobs].reverse().find(j => j.status === 'failed' && (j.finished ?? 0) > Date.now() / 1000 - 600)
  return (
    <footer className="queue">
      <div className="q-now">
        {cur ? <>
          <div className="q-label">⏳ {cur.label ?? ENGINE[cur.engine]} <small>{ENGINE[cur.engine]}</small></div>
          <div className="bar"><div style={{ width: `${pct}%` }} /></div>
        </> : <div className="q-label muted" title={lastFail?.error}>{lastFail ? `⚠️ “${lastFail.label ?? lastFail.engine}” ไม่สำเร็จ ลองกดสุ่มใหม่อีกครั้ง` : '✓ ว่าง ไม่มีงานค้าง'}</div>}
      </div>
      {(cur || q.queued > 0) && <div className="q-meta">รอคิว {q.queued} งาน · เหลือประมาณ {mins(q.eta_s)}</div>}
      <div className="q-ram" title="หน่วยความจำที่ใช้ทั้งเครื่อง">
        RAM {ram.used_gb}/{ram.total_gb} GB
        <div className={'bar small' + (ramPct > 85 ? ' hot' : '')}><div style={{ width: `${ramPct}%` }} /></div>
      </div>
      {cur && <button className="ghost" onClick={() => api('DELETE', `/api/jobs/${cur.id}`).catch(onError)}>ยกเลิก</button>}
    </footer>
  )
}
