import { img, type Edit, type Project } from './api'
import { timelineLayout } from './journey'

type Go = (tab: 'board' | 'video' | 'voice') => void

/** One timeline for the whole story: image, video, voice, subtitle and music rows on the same time scale.
 * A gap in a row says what is still missing; clicking it opens the step that makes it. */
export function Timeline({ p, e, order, onClip, go }: { p: Project; e: Edit; order: string[]; onClip: (sid: string) => void; go: Go }) {
  const t = timelineLayout(p.shots, order, e.trims, e.xfade)
  const total = Math.max(t.total, 0.1)
  const pos = (start: number, len: number) => ({ left: `${(100 * start) / total}%`, width: `${Math.max(0.4, (100 * len) / total)}%` })
  const ticks = Array.from({ length: Math.floor(total) + 1 }, (_, i) => i).filter(i => total < 30 || i % 5 === 0)
  const missing = { image: t.clips.filter(c => !c.image).length, video: t.clips.filter(c => !c.video).length,
    voice: t.clips.reduce((a, c) => a + c.lines.filter(l => !l.voiced).length, 0), over: t.clips.reduce((a, c) => a + c.lines.filter(l => l.over).length, 0) }
  return (
    <div className="card tl">
      <div className="row tl-head">
        <b>ไทม์ไลน์รวม</b><span className="muted">ยาว {t.total.toFixed(1)} วิ · {t.clips.length} ช็อต</span>
        <span className="grow" />
        {missing.image > 0 && <button className="tl-miss" onClick={() => go('board')}>ขาดภาพ {missing.image} ช็อต →</button>}
        {missing.video > 0 && <button className="tl-miss" onClick={() => go('video')}>ขาดวิดีโอ {missing.video} ช็อต →</button>}
        {missing.voice > 0 && <button className="tl-miss" onClick={() => go('voice')}>ขาดเสียง {missing.voice} บรรทัด →</button>}
        {missing.over > 0 && <button className="tl-miss bad" onClick={() => go('voice')}>เสียงยาวเกินคลิป {missing.over} บรรทัด →</button>}
        {!missing.image && !missing.video && !missing.voice && !missing.over && <span className="chip ready">ครบทุกแถว</span>}
      </div>
      <div className="tl-grid">
        <span className="tl-label" />
        <div className="tl-ruler">{ticks.map(i => <span key={i} style={{ left: `${(100 * i) / total}%` }}>{i}</span>)}</div>

        <span className="tl-label">🖼 ภาพ</span>
        <div className="tl-track">{t.clips.map(c => (
          <button key={c.sid} className={'tl-clip img' + (c.image ? '' : ' empty')} style={pos(c.start, c.len)}
            title={`ช็อต ${c.n}`} onClick={() => c.image ? onClip(c.sid) : go('board')}>
            {c.image ? <img src={img(c.image)} alt="" /> : null}<span className="tl-n">{c.n}</span>
          </button>))}</div>

        <span className="tl-label">🎬 วิดีโอ</span>
        <div className="tl-track">{t.clips.map(c => (
          <button key={c.sid} className={'tl-clip vid' + (c.video ? '' : ' empty')} style={pos(c.start, c.len)}
            title={c.video ? `ช็อต ${c.n} · ${c.len.toFixed(1)} วิ` : `ช็อต ${c.n} ยังไม่มีวิดีโอ`} onClick={() => c.video ? onClip(c.sid) : go('video')}>
            {c.video ? `${c.len.toFixed(1)} วิ` : 'ยังไม่มี'}
          </button>))}</div>

        <span className="tl-label">🎙 เสียง</span>
        <div className="tl-track">{t.clips.flatMap(c => c.lines.map((l, i) => (
          <button key={c.sid + i} className={'tl-clip voice' + (l.voiced ? '' : ' empty') + (l.over ? ' over' : '')}
            style={pos(l.start, l.voiced ? l.len : Math.min(1.5, c.len))} title={l.text} onClick={() => go('voice')}>{l.text}</button>
        )))}</div>

        <span className="tl-label">💬 ซับ</span>
        <div className="tl-track">{t.clips.filter(c => e.subs[c.sid]).map(c => (
          <button key={c.sid} className="tl-clip sub" style={pos(c.start, c.len)} title={e.subs[c.sid]} onClick={() => onClip(c.sid)}>{e.subs[c.sid]}</button>
        ))}</div>

        <span className="tl-label">🎵 เพลง</span>
        <div className="tl-track">{e.music
          ? <span className="tl-clip music" style={pos(0, t.total)}>{e.music.split('/').pop()} · {Math.round(e.music_vol * 100)}%</span>
          : <span className="muted tl-none">ยังไม่มีเพลง (เลือกได้ด้านล่าง)</span>}</div>
      </div>
    </div>
  )
}
