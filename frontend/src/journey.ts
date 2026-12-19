// Pure helpers for guiding the user through the flow (tested in journey.test.ts).

type CharLike = { hero: string | null; hero_candidates: string[]; views: Record<string, string>; locked: boolean; description: string }
type StoryLike = { shots: { chosen: string | null; take?: string | null }[]; exports?: unknown[] }

const VIEWS = ['threeq', 'side', 'full', 'back']
const DEFAULT_SECONDS: Record<string, number> = { zimage: 130, flux2: 120, flux3: 420, ltx: 190, extend: 150, plan: 40, export: 30, tts: 25 }
const ENGINES: Record<string, string> = { zimage: 'Z-Image', flux2: 'FLUX.2', flux3: 'FLUX 3', ltx: 'LTX วิดีโอ', extend: 'LTX ต่อความยาว', plan: 'AI วางช็อต', export: 'ส่งออก', tts: 'เสียงพากย์' }

export const engineName = (e: string) => ENGINES[e] ?? e

export function charStatus(c: CharLike, pending: number) {
  if (c.locked) return { key: 'ready', label: 'พร้อมใช้' }
  if (pending) return { key: 'working', label: 'กำลังสร้าง' }
  return { key: 'draft', label: 'ร่าง' }
}

/** One sentence telling the user what to do right now on the character page. */
export function charNextStep(c: CharLike, heroPending: number, sheetPending: number): string {
  if (c.locked) return 'ตัวละครนี้พร้อมแล้ว ไปที่ขั้น 2 เรื่อง เพื่อเล่าเรื่องและวางช็อตได้เลย'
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

/** Furthest step reached: 1 character, 2 story, 3 storyboard, 4 video, 5 edit, 6 exported. */
export function journeyStep(chars: CharLike[], stories: StoryLike[], open?: string): number {
  if (!chars.some(c => c.locked)) return 1
  const best = (s: StoryLike) => !s.shots.length ? 2 : !s.shots.every(x => x.chosen) ? 3
    : !s.shots.every(x => x.take) ? 4 : s.exports?.length ? 7
    : s.shots.some(x => (x as { lines?: { take?: string | null }[] }).lines?.some(l => l.take)) ? 6 : 5
  const here = stories.filter(s => (s as { id?: string }).id === open)  // the story on screen, else the furthest one
  return Math.max(2, ...(here.length ? here : stories).map(best))
}

/** Seconds for `clips` LTX clips; a draft clip (49 frames, smaller) takes about half of a final one. */
export function videoEstimate(clips: number, quality: string, avg: Record<string, number> | undefined) {
  const final = avg?.ltx || DEFAULT_SECONDS.ltx
  return Math.round(clips * (quality === 'final' ? final : final * 0.5))
}

/** Seconds a take lasts in the edit, frames at 24 fps, after an optional [in, out] trim. */
export function clipLength(frames: number, trim: [number, number | null] | null | undefined) {
  const full = frames / 24
  if (!trim) return full
  return Math.max(0, Math.min(trim[1] ?? full, full) - (trim[0] || 0))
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

/** Where a voice line ends in its shot, and by how many seconds it runs past the clip. */
export function lineFit(offset: number, seconds: number, clip: number) {
  const end = Math.round((offset + seconds) * 100) / 100
  return { end, over: Math.max(0, Math.round((end - clip) * 100) / 100) }
}

type LineLike = { id?: string; text: string; offset: number; [k: string]: unknown }
/** New server copy of a shot's lines, keeping what the user is still typing: a line whose local text or start
 * differs from the last server copy keeps the local values; a line added locally takes the id the server gave it. */
export function mergeLines<T extends LineLike>(local: T[], server: T[], prev: T[]): T[] {
  const before = new Map(prev.map(x => [x.id, x]))
  const fresh = local.filter(x => !x.id)
  return server.map(sv => {
    const lo = local.find(x => x.id && x.id === sv.id)
    if (lo) {
      const was = before.get(sv.id)
      const dirty = was && (lo.text !== was.text || lo.offset !== was.offset)
      return dirty ? { ...sv, text: lo.text, offset: lo.offset } : sv
    }
    if (!before.has(sv.id) && fresh.length) {
      const lo2 = fresh.shift()!
      return { ...sv, text: lo2.text || sv.text, offset: lo2.offset }
    }
    return sv
  })
}

/** Face-likeness badge (same thresholds as the server's face_level). */
export function faceLevel(v: number | null | undefined): 'good' | 'check' | 'off' | 'none' {
  return v == null ? 'none' : v >= 0.6 ? 'good' : v >= 0.3 ? 'check' : 'off'
}
/** Storyboard images, most alike first; images without a score keep their order at the end. */
export function byFace(cands: string[], faces?: Record<string, number | null>): string[] {
  if (!faces) return cands
  const v = (c: string) => faces[c] ?? -1
  return cands.map((c, i) => [c, i] as const).sort((a, b) => v(b[0]) - v(a[0]) || a[1] - b[1]).map(x => x[0])
}

/** One status per shot, shown the same way on the storyboard, video and voice pages. */
export const SHOT_STATUS = {
  empty: { icon: '○', label: 'ยังไม่มีภาพ' },
  working: { icon: '⏳', label: 'กำลังสร้าง' },
  choose: { icon: '👆', label: 'รอเลือก' },
  picked: { icon: '✓', label: 'เลือกแล้ว' },
  check: { icon: '⚠', label: 'ควรตรวจหน้า' },
} as const
export type ShotStatusKey = keyof typeof SHOT_STATUS
type ShotLike = { candidates: string[]; chosen: string | null; faces?: Record<string, number | null> }

/** `busy`: images still queued or being made for this shot. A picked image whose face is off or not measurable
 * (in a project that scores faces) asks for a check; the 0.3 line is the scorer's own "off" threshold. */
export function shotStatus(s: ShotLike, busy: number): { key: ShotStatusKey; icon: string; label: string } {
  const key: ShotStatusKey = busy ? 'working' : !s.candidates.length ? 'empty' : !s.chosen ? 'choose'
    : s.faces && s.chosen in s.faces && ['off', 'none'].includes(faceLevel(s.faces[s.chosen])) ? 'check' : 'picked'
  return { key, ...SHOT_STATUS[key] }
}

/** Next index when moving an item one place with the keyboard, kept inside the list. */
export function stepIndex(i: number, d: number, n: number): number {
  return Math.max(0, Math.min(n - 1, i + d))
}

/** Sub-line of a "do the rest" button: how many, how long, and when it ends after the work already queued. */
export function restLine(n: number, unit: string, secs: number, queuedS: number, now = new Date()): string {
  if (!n) return ''
  return `${n} ${unit} · ${duration(secs)} · ${finishAt(secs + queuedS, now)}`
}

/** Image history of a shot: the `recent` newest images (plus the picked one) on top, every older image kept below.
 * Images saved before arrival times were recorded count as oldest. Both lists keep the saved order. */
export function splitHistory(cands: string[], at: Record<string, number> | undefined, chosen: string | null, recent: number) {
  if (!at || cands.length <= recent) return { recent: [...cands], older: [] as string[] }
  const newest = new Set([...cands].map((c, i) => [c, at[c] ?? 0, i] as const)
    .sort((a, b) => b[1] - a[1] || b[2] - a[2]).slice(0, recent).map(x => x[0]))
  if (chosen) newest.add(chosen)
  return { recent: cands.filter(c => newest.has(c)), older: cands.filter(c => !newest.has(c)) }
}

type TlLine = { text: string; offset: number; take?: string | null; takes?: { path: string; seconds: number }[] }
type TlShot = { id?: string; chosen: string | null; take?: string | null; takes?: { path: string; frames: number }[]; duration?: number; lines?: TlLine[] }
/** The combined editing timeline: each shot in play order with its start and length in seconds (clips overlap by
 * the crossfade), its picked image and video, and its voice lines placed in time. A shot without a video yet
 * takes its planned length; a line without a voice yet has no length. */
export function timelineLayout(shots: TlShot[], order: string[], trims: Record<string, [number, number | null]>, xfade: number) {
  let at = 0
  const clips = order.map((sid, k) => {
    const s = shots.find(x => x.id === sid)!
    const tk = s.takes?.find(t => t.path === s.take)
    const head = tk ? trims[sid]?.[0] || 0 : 0
    const len = tk ? clipLength(tk.frames, trims[sid]) : s.duration ?? 4
    const start = k ? at - xfade : 0
    at = start + len
    const lines = (s.lines ?? []).filter(l => l.text).map(l => {
      const v = l.takes?.find(t => t.path === l.take)
      const ls = Math.max(0, l.offset - head)
      return { text: l.text, start: start + ls, len: v ? v.seconds : 0, over: !!v && ls + v.seconds > len, voiced: !!v }
    })
    return { sid, n: shots.indexOf(s) + 1, start, len, image: s.chosen, video: tk ? s.take! : null, lines }
  })
  return { clips, total: at }
}
