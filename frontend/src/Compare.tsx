import { useEffect, useState } from 'react'
import { img, type Character, type Shot } from './api'
import { byFace, faceLevel, splitHistory } from './journey'
import { ShotStatus } from './ShotStatus'

const VIEW_NAMES: Record<string, string> = { threeq: 'หันเฉียง', side: 'ด้านข้าง', full: 'เต็มตัว' }

/** Full screen: one shot image large, the character's reference images beside it.
 * ← → images · ↑ ↓ shots · Enter or 1–9 picks · Esc closes. */
export function Compare({ shots, chars, start, onPick, onClose }: {
  shots: Shot[]; chars: Character[]; start: number; onPick: (s: Shot, path: string) => void; onClose: (shot: number) => void
}) {
  const [si, setSi] = useState(start)
  const [k, setK] = useState(0)
  const s = shots[si]
  const { recent, older } = splitHistory(s.candidates, s.cand_at, s.chosen, 4)
  const list = [...byFace(recent, s.faces), ...older]
  const cur = list[Math.min(k, list.length - 1)]
  const c = chars.find(x => x.id === s.character_id)
  const refs = c ? [[c.hero, 'ภาพหลัก'] as const, ...Object.entries(VIEW_NAMES).map(([v, n]) => [c.views[v], n] as const)].filter(r => r[0]) : []
  useEffect(() => { const i = list.indexOf(s.chosen ?? ''); setK(i < 0 ? 0 : i) }, [si])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose(si)
      else if (e.key === 'ArrowRight') setK(x => Math.min(list.length - 1, x + 1))
      else if (e.key === 'ArrowLeft') setK(x => Math.max(0, x - 1))
      else if (e.key === 'ArrowDown') setSi(x => Math.min(shots.length - 1, x + 1))
      else if (e.key === 'ArrowUp') setSi(x => Math.max(0, x - 1))
      else if (e.key === 'Enter' && cur) onPick(s, cur)
      else if (/^[1-9]$/.test(e.key) && list[Number(e.key) - 1]) { setK(Number(e.key) - 1); onPick(s, list[Number(e.key) - 1]) }
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [si, list, cur, s, shots.length, onPick, onClose])
  const v = cur ? s.faces?.[cur] : undefined
  return (
    <div className="compare" role="dialog" aria-label="ดูเทียบเต็มจอ">
      <div className="compare-top">
        <b>ช็อต {si + 1}/{shots.length}</b><ShotStatus s={s} />
        <span className="muted clip">{s.description}</span>
        <span className="grow" />
        <span className="muted keys">← → เปลี่ยนภาพ · ↑ ↓ เปลี่ยนช็อต · Enter หรือเลข เลือกภาพ · Esc ปิด</span>
        <button className="ghost small" onClick={() => onClose(si)} aria-label="ปิด">✕</button>
      </div>
      <div className="compare-main">
        <div className="compare-shot">
          {cur ? <img src={img(cur)} alt="" /> : <div className="empty-frame">ช็อตนี้ยังไม่มีภาพ</div>}
          {cur && <div className="compare-info">
            {cur === s.chosen ? <span className="badge ok">✓ ภาพที่เลือก</span>
              : <button className="primary small" onClick={() => onPick(s, cur)}>เลือกภาพนี้</button>}
            {v !== undefined && <span className={`face-badge lv-${faceLevel(v)}`}>หน้า {v == null ? 'วัดไม่ได้' : Math.round(v * 100)}</span>}
            <span className="muted">ภาพ {Math.min(k, list.length - 1) + 1}/{list.length}{older.includes(cur) ? ' · จากประวัติ' : ''}</span>
          </div>}
        </div>
        <div className="compare-refs">
          <div className="muted">ต้นแบบ {c?.name}</div>
          {refs.map(([src, n]) => <figure key={src}><img src={img(src!)} alt="" /><figcaption>{n}</figcaption></figure>)}
        </div>
      </div>
      <div className="compare-strip">
        {list.map((x, n) => (
          <button key={x} className={'frame' + (n === k ? ' cur' : '') + (x === s.chosen ? ' picked' : '')} onClick={() => setK(n)}>
            <img src={img(x)} alt="" /><span className="frame-n">{n + 1}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
