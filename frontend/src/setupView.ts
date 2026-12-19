/** First-run setup screen logic. */
type MacInfo = { apple_silicon: boolean; ram_gb: number; free_gb: number }
type PackLike = { id: string; gb: number; models: { id: string; gb: number; convert?: string }[] }

/** Whether a pack can be installed: Apple chip, room on disk (a model converted after download needs its
 * size again for the download), and a warning when RAM is low for video. */
export function packCheck(p: PackLike, mac: MacInfo): { ok: boolean; need_gb: number; warn: string } {
  const need = Math.ceil(p.models.reduce((a, m) => a + m.gb * (m.convert ? 2 : 1), 0) * 1.1)
  if (!mac.apple_silicon) return { ok: false, need_gb: need, warn: 'ต้องใช้ Mac ชิป Apple (M1 ขึ้นไป)' }
  if (mac.free_gb < need) return { ok: false, need_gb: need, warn: `พื้นที่ว่างไม่พอ: ต้องราว ${need} GB ว่างอยู่ ${mac.free_gb} GB` }
  const warn = p.id === 'video' && mac.ram_gb < 16 ? `RAM ${mac.ram_gb} GB น้อยไปสำหรับวิดีโอ (แนะนำ 32 GB) อาจช้ามากหรือไม่สำเร็จ` : ''
  return { ok: true, need_gb: need, warn }
}

export const pct = (done: number, total: number) => total ? Math.round((100 * done) / total) : 0
