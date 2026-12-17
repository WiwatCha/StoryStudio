import type { Meta } from './api'

export function EnginePicker({ meta, value, onChange }: { meta: Meta; value: string; onChange: (e: string) => void }) {
  return <label>โมเดลสร้างภาพ (ชุดต้นแบบและช็อต)
    <select value={value} onChange={ev => onChange(ev.target.value)}>
      {Object.entries(meta.edit_engines).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
    </select></label>
}
