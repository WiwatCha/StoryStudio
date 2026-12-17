// Run: node --test frontend/src/   (Node runs TypeScript directly; nothing to install)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { charStatus, charNextStep, duration, finishAt, engineName, journeyStep, shotEstimate, moveItem, keyPick } from './journey.ts'

const ch = (o: object) => ({ hero: null, hero_candidates: [], views: {}, locked: false, description: 'd', ...o })
const fullViews = { threeq: 'a', side: 'b', full: 'c', back: 'd' }

test('character status for the list', () => {
  assert.deepEqual(charStatus(ch({ locked: true }), 0), { key: 'ready', label: 'พร้อมใช้' })
  assert.deepEqual(charStatus(ch({}), 2), { key: 'working', label: 'กำลังสร้าง' })
  assert.deepEqual(charStatus(ch({}), 0), { key: 'draft', label: 'ร่าง' })
})

test('character next step says what to do now', () => {
  assert.match(charNextStep(ch({}), 0, 0), /สร้างหน้าตัวละคร/)
  assert.match(charNextStep(ch({}), 4, 0), /รอ/)
  assert.match(charNextStep(ch({ hero_candidates: ['x', 'y'] }), 0, 0), /เลือก/)
  assert.match(charNextStep(ch({ hero: 'x', hero_candidates: ['x'] }), 0, 0), /ชุดต้นแบบ/)
  assert.match(charNextStep(ch({ hero: 'x', views: fullViews }), 0, 0), /ล็อก/)
  assert.match(charNextStep(ch({ locked: true }), 0, 0), /สตอรีบอร์ด/)
})

test('durations read naturally in Thai', () => {
  assert.equal(duration(40), 'ไม่ถึง 1 นาที')
  assert.equal(duration(330), 'ราว 6 นาที')
  assert.equal(duration(4200), 'ราว 1 ชม. 10 นาที')
})

test('finish time is a clock time', () => {
  const now = new Date(2026, 11, 17, 14, 10)
  assert.equal(finishAt(25 * 60, now), 'เสร็จราว 14:35')
  assert.equal(finishAt(0, now), '')
})

test('engine names include FLUX 3', () => {
  assert.equal(engineName('flux3'), 'FLUX 3')
  assert.equal(engineName('flux2'), 'FLUX.2')
  assert.equal(engineName('zzz'), 'zzz')
})

test('shot estimate uses the measured average per image', () => {
  assert.equal(shotEstimate(3, 2, { flux3: 330 }, 'flux3'), 1980)
  assert.equal(shotEstimate(1, 1, {}, 'flux3'), 420)  // no measurement yet: default
})

test('journey step: where the user is in the whole flow', () => {
  assert.equal(journeyStep([], []), 1)
  assert.equal(journeyStep([ch({ locked: true })], []), 2)
  const story = { shots: [{ chosen: 'a' }, { chosen: null }] }
  assert.equal(journeyStep([ch({ locked: true })], [story]), 2)
  assert.equal(journeyStep([ch({ locked: true })], [{ shots: [{ chosen: 'a' }] }]), 3)
})

test('moveItem moves one shot and keeps the rest in order', () => {
  assert.deepEqual(moveItem(['a', 'b', 'c', 'd'], 0, 2), ['b', 'c', 'a', 'd'])
  assert.deepEqual(moveItem(['a', 'b', 'c', 'd'], 3, 0), ['d', 'a', 'b', 'c'])
  assert.deepEqual(moveItem(['a', 'b'], 1, 1), ['a', 'b'])
  assert.deepEqual(moveItem(['a', 'b'], 0, 9), ['b', 'a'])
})

test('keyPick maps number keys to a candidate, ignoring other keys', () => {
  assert.equal(keyPick('1', 3), 0)
  assert.equal(keyPick('3', 3), 2)
  assert.equal(keyPick('4', 3), null)
  assert.equal(keyPick('0', 3), null)
  assert.equal(keyPick('a', 3), null)
})
