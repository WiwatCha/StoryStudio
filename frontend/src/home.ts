/** Home page logic: story cards, templates and the one-sentence guide. */
type ShotLike = { candidates: string[]; chosen: string | null; take?: string | null }
type StoryLike = { shots: ShotLike[]; draft?: unknown[] | null; exports?: unknown[] }
type CharLike = { id: string; name: string; style: string; locked: boolean }
export type HomeTab = 'story' | 'board' | 'video' | 'edit'

/** Where a story is, and the page that continues it. */
export function storyCard(p: StoryLike): { tab: HomeTab; label: string; done: number; total: number } {
  const n = p.shots.length
  if (!n) return p.draft?.length ? { tab: 'story', label: 'ตรวจช็อตที่ AI แบ่ง', done: 0, total: p.draft.length }
    : { tab: 'story', label: 'ยังไม่มีเรื่อง', done: 0, total: 0 }
  const picked = p.shots.filter(s => s.chosen).length
  if (picked < n) return { tab: 'board', label: `สตอรีบอร์ด ${picked}/${n}`, done: picked, total: n }
  const takes = p.shots.filter(s => s.take).length
  if (takes < n) return { tab: 'video', label: `วิดีโอ ${takes}/${n}`, done: takes, total: n }
  return { tab: 'edit', label: p.exports?.length ? 'เสร็จแล้ว' : 'พร้อมตัดต่อ', done: n, total: n }
}

export type GuideStage = 'plan' | 'failed' | 'review' | 'draw' | 'pick' | 'done'
/** Stage of a story made from one sentence: AI splits it, the user checks the shots, images are drawn, the user picks. */
export function guideStage(p: StoryLike, planning: boolean, drawing: number): GuideStage {
  if (!p.shots.length) return planning ? 'plan' : p.draft?.length ? 'review' : 'failed'
  if (drawing > 0 || p.shots.some(s => !s.candidates.length)) return 'draw'
  return p.shots.every(s => s.chosen) ? 'done' : 'pick'
}

export type Template = { id: string; icon: string; name: string; blurb: string; style: string; aspect: '16:9' | '9:16'; n: number; idea: (who: string) => string }
export const TEMPLATES: Template[] = [
  { id: 'ad15', icon: '📣', name: 'โฆษณา 15 วิ', blurb: 'แนวตั้งสำหรับมือถือ 4 ช็อต', style: 'real', aspect: '9:16', n: 4,
    idea: w => `${w} เจอปัญหาเล็กๆ ตอนเช้า หยิบสินค้าขึ้นมาใช้ ทุกอย่างง่ายขึ้นจนเธอยิ้ม สุดท้ายชูสินค้าให้กล้องเห็นชัดๆ` },
  { id: 'anime', icon: '🌸', name: 'ฉากอนิเมะสั้น', blurb: 'อนิเมะญี่ปุ่น 6 ช็อต', style: 'anime', aspect: '16:9', n: 6,
    idea: w => `${w} วิ่งไปขึ้นรถไฟตอนเย็น ประตูปิดพอดี เธอหอบอยู่บนชานชาลา ลมพัดใบซากุระผ่านหน้า แล้วเธอหัวเราะกับตัวเอง` },
  { id: 'intro', icon: '👋', name: 'แนะนำตัวละคร', blurb: 'ให้คนรู้จักตัวละคร 5 ช็อต', style: 'real', aspect: '16:9', n: 5,
    idea: w => `${w} หันมาทักทายกล้อง เล่าว่าชอบทำอะไร โชว์ของที่รัก เดินไปในที่ที่ชอบ แล้วโบกมือลา` },
  { id: 'vlog', icon: '📱', name: 'วันหนึ่งของฉัน', blurb: 'vlog แนวตั้ง 6 ช็อต', style: 'real', aspect: '9:16', n: 6,
    idea: w => `${w} ตื่นเช้า ชงกาแฟ ออกไปเดินเล่นในเมือง แวะร้านหนังสือ นั่งดูพระอาทิตย์ตก แล้วกลับบ้านไปเขียนไดอารี่` },
]

/** The character a template uses: the newest locked one in the template's style. */
export function templateFor<C extends CharLike>(t: Template, chars: C[]): C | undefined {
  return chars.filter(c => c.locked && c.style === t.style).pop()
}

/** A story's name from its one sentence: up to 24 letters, cut at a space when there is one. */
export function shortName(text: string): string {
  const s = text.trim()
  if (s.length <= 24) return s
  const cut = s.slice(0, 25).lastIndexOf(' ')
  return (cut >= 8 ? s.slice(0, cut) : s.slice(0, 24)) + '…'
}
