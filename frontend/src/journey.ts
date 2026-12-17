// Pure helpers for guiding the user through the flow (tested in journey.test.ts).

type CharLike = { hero: string | null; hero_candidates: string[]; views: Record<string, string>; locked: boolean; description: string }
type StoryLike = { shots: { chosen: string | null }[] }

const VIEWS = ['threeq', 'side', 'full', 'back']
const DEFAULT_SECONDS: Record<string, number> = { zimage: 130, flux2: 120, flux3: 420, ltx: 190 }
const ENGINES: Record<string, string> = { zimage: 'Z-Image', flux2: 'FLUX.2', flux3: 'FLUX 3', ltx: 'LTX วิดีโอ' }

export const engineName = (e: string) => ENGINES[e] ?? e

export function charStatus(c: CharLike, pending: number) {
  if (c.locked) return { key: 'ready', label: 'พร้อมใช้' }
  if (pending) return { key: 'working', label: 'กำลังสร้าง' }
  return { key: 'draft', label: 'ร่าง' }
}

/** One sentence telling the user what to do right now on the character page. */
export function charNextStep(c: CharLike, heroPending: number, sheetPending: number): string {
  if (c.locked) return 'ตัวละครนี้พร้อมแล้ว ไปที่ขั้น 2 สตอรีบอร์ด เพื่อวางช็อตของเรื่องได้เลย'
  if (heroPending) return 'กำลังวาดหน้าตัวละคร รอสักครู่ ภาพจะขึ้นทีละภาพ (ปิดหน้านี้ได้ งานยังทำต่อ)'
  if (!c.hero && c.hero_candidates.length) return 'แตะเลือกหน้าที่ชอบที่สุด 1 ภาพ'
  if (!c.hero) return 'กดปุ่ม “สร้างหน้าตัวละคร” เพื่อให้แอปวาดหน้าจากคำบรรยาย'
  if (sheetPending) return 'กำลังวาดชุดต้นแบบ 4 มุม รอสักครู่ (ปิดหน้านี้ได้ งานยังทำต่อ)'
  if (!VIEWS.every(v => c.views[v])) return 'กด “สร้างชุดต้นแบบ” แอปจะวาดตัวละครนี้ 4 มุม ไว้ใช้อ้างอิงทุกช็อต'
  return 'ดูว่า 4 มุมเป็นคนเดียวกันไหม มุมไหนไม่ตรงกด “สุ่มใหม่” แล้วกด “ล็อกตัวละคร” เพื่อนำไปใช้ในเรื่อง'
}

export function duration(s: number): string {
  if (s < 60) return 'ไม่ถึง 1 นาที'
  const m = Math.round(s / 60)
  return m < 60 ? `ราว ${m} นาที` : `ราว ${Math.floor(m / 60)} ชม.${m % 60 ? ` ${m % 60} นาที` : ''}`
}

export function finishAt(etaS: number, now = new Date()): string {
  if (etaS <= 0) return ''
  const t = new Date(now.getTime() + etaS * 1000)
  return `เสร็จราว ${String(t.getHours()).padStart(2, '0')}:${String(t.getMinutes()).padStart(2, '0')}`
}

/** Seconds to make `shots` shots with `perShot` images each, from the measured average per image. */
export function shotEstimate(shots: number, perShot: number, avg: Record<string, number> | undefined, engine: string) {
  return shots * perShot * (avg?.[engine] || DEFAULT_SECONDS[engine] || 300)
}

/** 1 = make a character, 2 = storyboard, 3 = stills done (video comes next). */
export function journeyStep(chars: CharLike[], stories: StoryLike[]): number {
  if (!chars.some(c => c.locked)) return 1
  if (stories.some(s => s.shots.length > 0 && s.shots.every(x => x.chosen))) return 3
  return 2
}

/** The list with one item moved from one place to another (drag to reorder shots). */
export function moveItem<T>(list: T[], from: number, to: number): T[] {
  const out = [...list]
  const [x] = out.splice(from, 1)
  out.splice(Math.max(0, Math.min(to, out.length)), 0, x)
  return out
}

/** Number key 1..9 -> index of the image to pick, or null. */
export function keyPick(key: string, count: number): number | null {
  const n = /^[1-9]$/.test(key) ? Number(key) : 0
  return n >= 1 && n <= count ? n - 1 : null
}
