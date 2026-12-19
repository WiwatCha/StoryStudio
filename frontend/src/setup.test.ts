import { test } from 'node:test'
import assert from 'node:assert/strict'
import { packCheck, pct } from './setupView.ts'

const mac = { apple_silicon: true, ram_gb: 32, free_gb: 200 }
const base = { id: 'base', gb: 9.8, models: [{ id: 'zimage', gb: 5.5, convert: 'q4' }, { id: 'face', gb: 0.04 }] }
const video = { id: 'video', gb: 19, models: [{ id: 'ltx', gb: 19 }] }

test('a pack can be installed when the Mac can run it and has room (converted models need room twice)', () => {
  assert.deepEqual(packCheck(base, mac), { ok: true, need_gb: 13, warn: '' })
  assert.deepEqual(packCheck(base, { ...mac, free_gb: 10 }), { ok: false, need_gb: 13, warn: 'พื้นที่ว่างไม่พอ: ต้องราว 13 GB ว่างอยู่ 10 GB' })
  assert.equal(packCheck(base, { ...mac, apple_silicon: false }).warn, 'ต้องใช้ Mac ชิป Apple (M1 ขึ้นไป)')
  assert.deepEqual(packCheck(video, { ...mac, ram_gb: 8 }), { ok: true, need_gb: 21, warn: 'RAM 8 GB น้อยไปสำหรับวิดีโอ (แนะนำ 32 GB) อาจช้ามากหรือไม่สำเร็จ' })
})

test('download progress as a whole percent', () => {
  assert.equal(pct(0, 0), 0); assert.equal(pct(5, 10), 50); assert.equal(pct(10, 10), 100)
})
