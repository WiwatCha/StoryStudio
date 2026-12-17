import { api, type Live } from './api'
import { duration, engineName, finishAt } from './journey'

export default function QueueBar({ live, onError }: { live: Live | null; onError: (e: unknown) => void }) {
  if (!live) return <footer className="queue"><span className="muted">กำลังเชื่อมต่อ…</span></footer>
  const { queue: q, ram } = live
  const cur = q.current
  const [done, total] = cur?.progress ?? [0, 0]
  const pct = total ? Math.round((100 * done) / total) : 0
  const ramPct = Math.round((100 * ram.used_gb) / ram.total_gb)
  const waiting = q.jobs.filter(j => j.status === 'queued')
  const cancel = (id: string) => api('DELETE', `/api/jobs/${id}`).catch(onError)
  const cancelAll = () => window.confirm(`ยกเลิกงานทั้งหมด ${waiting.length + (cur ? 1 : 0)} งาน?`) &&
    api('DELETE', '/api/jobs').catch(onError)
  const lastEnd = [...q.jobs].reverse().find(j => j.status === 'failed' || j.status === 'done')
  const lastFail = lastEnd?.status === 'failed' && (lastEnd.finished ?? 0) > Date.now() / 1000 - 600 ? lastEnd : undefined
  return (
    <footer className="queue">
      <div className="q-now">
        {cur ? <>
          <div className="q-label">⏳ {cur.label ?? engineName(cur.engine)} <small>{engineName(cur.engine)} · {pct}%</small></div>
          <div className="bar"><div style={{ width: `${pct}%` }} /></div>
        </> : <div className="q-label muted" title={lastFail?.error}>{lastFail ? `⚠️ “${lastFail.label ?? lastFail.engine}” ไม่สำเร็จ${lastFail.error ? ': ' + lastFail.error : ''} ลองกดสุ่มใหม่อีกครั้ง` : '✓ ว่าง ไม่มีงานค้าง'}</div>}
      </div>
      {(cur || q.queued > 0) && <div className="q-meta">
        <div>รอคิว {q.queued} งาน · {duration(q.eta_s)} · <b>{finishAt(q.eta_s)}</b></div>
        <small className="muted">ปิดหน้านี้ได้ งานยังทำต่อ</small>
      </div>}
      {waiting.length > 0 && <div className="q-list" aria-label="งานที่รอคิว">
        {waiting.slice(0, 4).map(j => (
          <span key={j.id}>{j.label ?? engineName(j.engine)}
            <button title="ยกเลิกงานนี้" aria-label={'ยกเลิก ' + (j.label ?? '')} onClick={() => cancel(j.id)}>✕</button></span>
        ))}
        {waiting.length > 4 && <span>+{waiting.length - 4} งาน</span>}
      </div>}
      <div className="q-ram" title="หน่วยความจำที่ใช้ทั้งเครื่อง">
        RAM {ram.used_gb}/{ram.total_gb} GB
        <div className={'bar small' + (ramPct > 85 ? ' hot' : '')}><div style={{ width: `${ramPct}%` }} /></div>
      </div>
      {cur && <button className="ghost" onClick={() => cancel(cur.id)}>ยกเลิกงานนี้</button>}
      {cur && waiting.length > 0 && <button className="ghost" onClick={cancelAll}>ยกเลิกทั้งหมด</button>}
    </footer>
  )
}
