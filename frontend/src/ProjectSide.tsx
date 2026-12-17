import { useEffect, useState } from 'react'
import { api, img, type Meta, type Project } from './api'

/** Story list shared by the story, storyboard, video and edit steps (the selection is kept in App). */
export default function ProjectSide({ projects, sel, setSel, chip }: {
  projects: Project[]; sel: string | null; setSel: (id: string) => void; chip: (p: Project) => { ok: boolean; text: string }
}) {
  return (
    <aside className="side">
      {projects.map(p => {
        const cover = p.shots.find(s => s.chosen)?.chosen
        const c = chip(p)
        return (
          <button key={p.id} className={'item' + (p.id === sel ? ' on' : '')} onClick={() => setSel(p.id)}>
            {cover ? <img src={img(cover)} alt="" /> : <span className="ph">🎬</span>}
            <span className="item-text">{p.name}<span className={'chip ' + (c.ok ? 'ready' : 'draft')}>{c.text}</span></span>
          </button>
        )
      })}
      <button className={'item add' + (sel === 'new' ? ' on' : '')} onClick={() => setSel('new')}>＋ เรื่องใหม่</button>
    </aside>
  )
}

export function NewProject({ meta, onCreated, onError }: { meta: Meta; onCreated: (p: Project) => void; onError: (e: unknown) => void }) {
  const [name, setName] = useState('')
  const [style, setStyle] = useState('real')
  const [aspect, setAspect] = useState('16:9')
  return (
    <div className="card form">
      <h2>เรื่องใหม่</h2>
      <label>ชื่อเรื่อง<input value={name} onChange={e => setName(e.target.value)} placeholder="เช่น วันหนึ่งในคาเฟ่" /></label>
      <div className="label">สไตล์ทั้งเรื่อง</div>
      <div className="seg">
        {Object.entries(meta.styles).map(([k, v]) => <button key={k} className={style === k ? 'on' : ''} onClick={() => setStyle(k)}>{v}</button>)}
      </div>
      <div className="label">สัดส่วนภาพ</div>
      <div className="seg">
        <button className={aspect === '16:9' ? 'on' : ''} onClick={() => setAspect('16:9')}>แนวนอน 16:9</button>
        <button className={aspect === '9:16' ? 'on' : ''} onClick={() => setAspect('9:16')}>แนวตั้ง 9:16 (มือถือ)</button>
      </div>
      <button className="primary" disabled={!name.trim()}
        onClick={() => api<Project>('POST', '/api/projects', { name, style, aspect }).then(onCreated).catch(onError)}>สร้างเรื่อง</button>
    </div>
  )
}

/** Projects + characters, refetched whenever the server data changes. */
export function useProjects(rev: number | undefined, onError: (e: unknown) => void) {
  const [projects, setProjects] = useState<Project[] | null>(null)
  useEffect(() => { api<Project[]>('GET', '/api/projects').then(setProjects).catch(onError) }, [rev, onError])
  return [projects ?? [], setProjects as (f: (l: Project[]) => Project[]) => void, projects !== null] as const
}

/** The story shown: the chosen one, else the newest (or none while "new" is chosen). */
export const pickCurrent = (projects: Project[], sel: string | null) =>
  sel === 'new' ? undefined : projects.find(p => p.id === sel) ?? projects[projects.length - 1]
