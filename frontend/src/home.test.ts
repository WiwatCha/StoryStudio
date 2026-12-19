import { test } from 'node:test'
import assert from 'node:assert/strict'
import { storyCard, guideStage, TEMPLATES, templateFor, shortName } from './home.ts'

const shot = (x: Record<string, unknown> = {}) => ({ candidates: [] as string[], chosen: null as string | null, ...x })

test('story card says where the story is and which page opens it', () => {
  assert.deepEqual(storyCard({ shots: [], draft: null }), { tab: 'story', label: 'ยังไม่มีเรื่อง', done: 0, total: 0 })
  assert.deepEqual(storyCard({ shots: [], draft: [{}, {}] }), { tab: 'story', label: 'ตรวจช็อตที่ AI แบ่ง', done: 0, total: 2 })
  assert.deepEqual(storyCard({ shots: [shot({ chosen: 'a' }), shot()] }), { tab: 'board', label: 'สตอรีบอร์ด 1/2', done: 1, total: 2 })
  assert.deepEqual(storyCard({ shots: [shot({ chosen: 'a', take: 'v' }), shot({ chosen: 'b' })] }), { tab: 'video', label: 'วิดีโอ 1/2', done: 1, total: 2 })
  assert.deepEqual(storyCard({ shots: [shot({ chosen: 'a', take: 'v' })] }), { tab: 'edit', label: 'พร้อมตัดต่อ', done: 1, total: 1 })
  assert.deepEqual(storyCard({ shots: [shot({ chosen: 'a', take: 'v' })], exports: [{}] }), { tab: 'edit', label: 'เสร็จแล้ว', done: 1, total: 1 })
})

test('one-sentence guide: which stage the new story is in', () => {
  assert.equal(guideStage({ shots: [], draft: null }, true, 0), 'plan')
  assert.equal(guideStage({ shots: [], draft: null }, false, 0), 'failed')
  assert.equal(guideStage({ shots: [], draft: [{}] }, false, 0), 'review')
  assert.equal(guideStage({ shots: [shot(), shot()] }, false, 2), 'draw')
  assert.equal(guideStage({ shots: [shot({ candidates: ['a'] }), shot()] }, false, 0), 'draw')
  assert.equal(guideStage({ shots: [shot({ candidates: ['a'] }), shot({ candidates: ['b'], chosen: 'b' })] }, false, 0), 'pick')
  assert.equal(guideStage({ shots: [shot({ candidates: ['a'], chosen: 'a' })] }, false, 0), 'done')
})

test('templates fill in the character and keep their style, shape and length', () => {
  assert.ok(TEMPLATES.length >= 4 && TEMPLATES.every(t => t.idea('X').includes('X') && t.n >= 3 && t.n <= 12))
  const ad = TEMPLATES.find(t => t.id === 'ad15')!
  assert.equal(ad.aspect, '9:16'); assert.equal(TEMPLATES.find(t => t.id === 'anime')!.style, 'anime')
  // a template only offers characters of its own style; the newest locked one first
  const chars = [{ id: 'a', name: 'A', style: 'real', locked: true }, { id: 'b', name: 'B', style: 'anime', locked: true },
    { id: 'c', name: 'C', style: 'real', locked: false }, { id: 'd', name: 'D', style: 'real', locked: true }]
  assert.equal(templateFor(ad, chars)?.id, 'd')
  assert.equal(templateFor(TEMPLATES.find(t => t.id === 'anime')!, chars)?.id, 'b')
  assert.equal(templateFor(TEMPLATES.find(t => t.id === 'anime')!, chars.filter(c => c.style !== 'anime')), undefined)
})

test('a story named from its one sentence', () => {
  assert.equal(shortName('  มายด์ไปทะเลกับเพื่อน  '), 'มายด์ไปทะเลกับเพื่อน')
  assert.equal(shortName('ก'.repeat(40)), 'ก'.repeat(24) + '…')
  assert.equal(shortName('แมวหายไป แล้วเธอออกตามหา ทั่วเมือง'), 'แมวหายไป แล้วเธอออกตามหา…')
})
