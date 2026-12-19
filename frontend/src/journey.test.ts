// Run: node --test frontend/src/   (Node runs TypeScript directly; nothing to install)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { charStatus, charNextStep, duration, finishAt, engineName, journeyStep, shotEstimate, moveItem, keyPick, videoEstimate, clipLength, lineFit, mergeLines, faceLevel, byFace, shotStatus, SHOT_STATUS, stepIndex, restLine, splitHistory, timelineLayout } from './journey.ts'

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
  assert.match(charNextStep(ch({ locked: true }), 0, 0), /เรื่อง/)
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
  const L = [ch({ locked: true })]
  assert.equal(journeyStep([], []), 1)
  assert.equal(journeyStep(L, []), 2)  // write the story
  assert.equal(journeyStep(L, [{ shots: [{ chosen: 'a' }, { chosen: null }] }]), 3)  // storyboard
  assert.equal(journeyStep(L, [{ shots: [{ chosen: 'a', take: null }] }]), 4)  // video
  assert.equal(journeyStep(L, [{ shots: [{ chosen: 'a', take: 'v.mp4' }] }]), 5)  // voice-over (can be skipped)
  assert.equal(journeyStep(L, [{ shots: [{ chosen: 'a', take: 'v.mp4', lines: [{ take: 'l.wav' }] }] }]), 6)  // edit
  assert.equal(journeyStep(L, [{ shots: [{ chosen: 'a', take: 'v.mp4' }], exports: [{ path: 'x' }] }]), 7)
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

test('videoEstimate scales LTX time by clip length', () => {
  assert.equal(videoEstimate(2, 'final', { ltx: 200 }), 400)
  assert.equal(videoEstimate(1, 'draft', undefined), 95)
})

test('clipLength reads frames at 24 fps and applies a trim', () => {
  assert.equal(clipLength(97, null), 97 / 24)
  assert.equal(clipLength(97, [1, 3]), 2)
  assert.equal(clipLength(49, [0.5, null]), 49 / 24 - 0.5)
})

test('step bar follows the open story when there is one', () => {
  const L = [{ locked: true }]
  const done = { id: 'a', shots: [{ chosen: 'x', take: 'y' }], exports: [{}] }
  const fresh = { id: 'b', shots: [] }
  assert.equal(journeyStep(L, [done, fresh], 'b'), 2)
  assert.equal(journeyStep(L, [done, fresh], 'zz'), 7)
})

test('voice line fits its clip', () => {
  assert.deepEqual(lineFit(0.3, 2.0, 4.0), { end: 2.3, over: 0 })
  assert.deepEqual(lineFit(1.0, 3.5, 4.0), { end: 4.5, over: 0.5 })
})

test('mergeLines keeps text being typed when the server copy changes', () => {
  const prev = [{ id: 'a', text: 'old', offset: 0.3 }, { id: 'b', text: 'x', offset: 0.3 }]
  const local = [{ id: 'a', text: 'typing…', offset: 0.3 }, { id: 'b', text: 'x', offset: 0.3 }, { text: 'new line', offset: 0.3 }]
  const server = [{ id: 'a', text: 'old', offset: 0.3, take: 't.wav' }, { id: 'b', text: 'x', offset: 0.3, take: 'u.wav' },
    { id: 'c', text: '', offset: 0.3 }]
  const m = mergeLines(local, server, prev)
  assert.deepEqual(m.map(x => [x.id, x.text]), [['a', 'typing…'], ['b', 'x'], ['c', 'new line']])
  assert.equal(m[1].take, 'u.wav')
})

test('face scores: level badge and best-first order, unscored last', () => {
  assert.deepEqual([0.7, 0.5, 0.29, null, undefined].map(faceLevel), ['good', 'check', 'off', 'none', 'none'])
  assert.deepEqual(byFace(['a', 'b', 'c', 'd'], { a: 0.4, b: 0.8, c: null }), ['b', 'a', 'c', 'd'])
  assert.deepEqual(byFace(['a', 'b'], undefined), ['a', 'b'])
})

test('shot status: one label per shot for every page', () => {
  const s = (o: object) => ({ candidates: [], chosen: null, ...o })
  assert.equal(shotStatus(s({}), 0).key, 'empty')
  assert.equal(shotStatus(s({}), 1).key, 'working')
  assert.equal(shotStatus(s({ candidates: ['a'], chosen: 'a' }), 2).key, 'working')  // more on the way
  assert.equal(shotStatus(s({ candidates: ['a', 'b'] }), 0).key, 'choose')
  assert.equal(shotStatus(s({ candidates: ['a'], chosen: 'a', faces: { a: 0.8 } }), 0).key, 'picked')
  assert.equal(shotStatus(s({ candidates: ['a'], chosen: 'a' }), 0).key, 'picked')  // anime: no scores
  assert.equal(shotStatus(s({ candidates: ['a'], chosen: 'a', faces: { a: 0.2 } }), 0).key, 'check')
  assert.equal(shotStatus(s({ candidates: ['a'], chosen: 'a', faces: { a: null } }), 0).key, 'check')
  assert.equal(shotStatus(s({ candidates: ['a'], chosen: 'a', faces: { a: 0.45 } }), 0).key, 'picked')
  assert.deepEqual(['empty', 'working', 'choose', 'picked', 'check'].map(k => SHOT_STATUS[k as keyof typeof SHOT_STATUS].label),
    ['ยังไม่มีภาพ', 'กำลังสร้าง', 'รอเลือก', 'เลือกแล้ว', 'ควรตรวจหน้า'])
})

test('reorder by keyboard keeps the list inside its ends', () => {
  assert.equal(stepIndex(0, -1, 3), 0)
  assert.equal(stepIndex(0, 1, 3), 1)
  assert.equal(stepIndex(2, 1, 3), 2)
})

test('"do the rest" line: count, time and finish clock after what is already queued', () => {
  const now = new Date(2026, 11, 19, 8, 0)
  assert.equal(restLine(6, 'ช็อต', 600, 0, now), '6 ช็อต · ราว 10 นาที · เสร็จราว 08:10')
  assert.equal(restLine(2, 'คลิป', 300, 1200, now), '2 คลิป · ราว 5 นาที · เสร็จราว 08:25')
  assert.equal(restLine(0, 'ช็อต', 0, 0, now), '')
})

test('image history: newest round on top, the picked image always there, older ones kept below', () => {
  const at = { a: 1, b: 2, c: 3, d: 4, e: 5, f: 6 }
  assert.deepEqual(splitHistory(['a', 'b', 'c', 'd', 'e', 'f'], at, null, 4), { recent: ['c', 'd', 'e', 'f'], older: ['a', 'b'] })
  assert.deepEqual(splitHistory(['a', 'b', 'c', 'd', 'e', 'f'], at, 'a', 4), { recent: ['a', 'c', 'd', 'e', 'f'], older: ['b'] })
  // images from before times were recorded count as oldest, in their saved order
  assert.deepEqual(splitHistory(['x', 'y', 'e', 'f'], { e: 5, f: 6 }, null, 2), { recent: ['e', 'f'], older: ['x', 'y'] })
  assert.deepEqual(splitHistory(['a', 'b'], undefined, null, 4), { recent: ['a', 'b'], older: [] })
})

test('combined timeline: one row of shots with image, video and voice placed in time', () => {
  const shots = [
    { id: 'a', chosen: 'a.png', take: 'a.mp4', takes: [{ path: 'a.mp4', frames: 96 }], duration: 4,
      lines: [{ text: 'สวัสดี', offset: 1, take: 'l1.wav', takes: [{ path: 'l1.wav', seconds: 2 }] }] },
    { id: 'b', chosen: null, take: null, duration: 3, lines: [{ text: 'ยังไม่มีเสียง', offset: 0, take: null }] },
    { id: 'c', chosen: 'c.png', take: 'c.mp4', takes: [{ path: 'c.mp4', frames: 48 }],
      lines: [{ text: 'ยาวเกิน', offset: 1, take: 'l3.wav', takes: [{ path: 'l3.wav', seconds: 2 }] }] },
  ]
  const t = timelineLayout(shots, ['c', 'a', 'b'], { a: [1, null] }, 0.5)
  assert.deepEqual(t.clips.map(c => [c.sid, c.n, c.start, c.len, c.image, c.video]),
    [['c', 3, 0, 2, 'c.png', 'c.mp4'], ['a', 1, 1.5, 3, 'a.png', 'a.mp4'], ['b', 2, 4, 3, null, null]])
  assert.equal(t.total, 7)
  // a voice line starts where it sits in its clip (after the trimmed head) and is flagged when it runs past the clip
  assert.deepEqual(t.clips[0].lines, [{ text: 'ยาวเกิน', start: 1, len: 2, over: true, voiced: true }])
  assert.deepEqual(t.clips[1].lines, [{ text: 'สวัสดี', start: 1.5, len: 2, over: false, voiced: true }])
  assert.deepEqual(t.clips[2].lines, [{ text: 'ยังไม่มีเสียง', start: 4, len: 0, over: false, voiced: false }])
})
