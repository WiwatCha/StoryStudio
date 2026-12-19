import type { Setup } from './SetupPage'

const SOFTWARE: [string, string, string, string][] = [
  ['mflux', 'วาดภาพบน Mac (MLX)', 'MIT', 'https://github.com/filipstrand/mflux'],
  ['ltx-2-mlx', 'ทำวิดีโอบน Mac (MLX)', 'MIT', 'https://github.com/dgrauet/ltx-2-mlx'],
  ['mlx-audio', 'ทำเสียงบน Mac (MLX)', 'MIT', 'https://github.com/Blaizzy/mlx-audio'],
  ['MLX', 'ตัวคำนวณของ Apple', 'MIT', 'https://github.com/ml-explore/mlx'],
  ['FFmpeg', 'ตัดต่อและรวมไฟล์วิดีโอ (รุ่นที่มี x264 ใช้ GPL)', 'GPL-2.0+', 'https://ffmpeg.org/legal.html'],
  ['Python', 'ตัวรันโปรแกรม', 'PSF-2.0', 'https://docs.python.org/3/license.html'],
  ['FastAPI · Uvicorn', 'เซิร์ฟเวอร์ในเครื่อง', 'MIT · BSD-3', 'https://github.com/fastapi/fastapi'],
  ['React · Vite', 'หน้าจอแอป', 'MIT', 'https://github.com/facebook/react'],
  ['OpenCV', 'ให้คะแนนความเหมือนของหน้า', 'Apache-2.0', 'https://github.com/opencv/opencv'],
]

/** What every model and every piece of software in the app is licensed under, with links to the full terms. */
export default function LicencesPage({ s, back }: { s: Setup | null; back: () => void }) {
  return (
    <div className="home licences">
      <div className="card hero-card">
        <div className="row"><h2>ใบอนุญาต</h2><span className="grow" /><button className="ghost" onClick={back}>← กลับ</button></div>
        <p className="muted">Story Studio ใช้งานส่วนตัว ไม่ได้ขาย โมเดลทุกตัวดาวน์โหลดจากแหล่งทางการภายใต้เงื่อนไขของเจ้าของ
          ภาพ วิดีโอ และเสียงที่สร้างเป็นเนื้อหาที่สร้างด้วย AI ตอนส่งออกเลือกใส่ป้าย “สร้างด้วย AI” ได้ที่ขั้นตัดต่อ</p>
      </div>
      <div className="card">
        <h3>โมเดล</h3>
        <table className="lic"><tbody>
          {(s?.packs ?? []).flatMap(p => p.models).map(m => (
            <tr key={m.id}><td><b>{m.name}</b><div className="muted small">{m.use}</div></td>
              <td><a href={m.licence_url} target="_blank" rel="noreferrer">{m.licence}</a>
                {m.terms && <div className="muted small">{m.terms}</div>}</td></tr>))}
          {!s?.packs && <tr><td colSpan={2} className="muted">แอปนี้รันจากโค้ดต้นฉบับ ดูรายการโมเดลได้ในแอปที่ติดตั้งจาก .dmg</td></tr>}
        </tbody></table>
      </div>
      <div className="card">
        <h3>ซอฟต์แวร์</h3>
        <table className="lic"><tbody>
          {SOFTWARE.map(([n, use, lic, url]) => (
            <tr key={n}><td><b>{n}</b><div className="muted small">{use}</div></td>
              <td><a href={url} target="_blank" rel="noreferrer">{lic}</a></td></tr>))}
        </tbody></table>
      </div>
    </div>
  )
}
