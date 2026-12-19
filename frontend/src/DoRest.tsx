import { restLine } from './journey'

/** The same "do everything that is left" button on the storyboard, video and voice pages. */
export function DoRest({ n, unit, secs, queuedS, disabled, onClick }: {
  n: number; unit: string; secs: number; queuedS: number; disabled?: boolean; onClick: () => void
}) {
  return (
    <button className="primary do-rest" disabled={disabled || !n} onClick={onClick}
      title="ส่งงานที่เหลือทั้งหมดเข้าคิว ปิดหน้านี้ได้ งานยังทำต่อ และแจ้งเตือนเมื่อเสร็จ (ถ้าเปิด 🔔)">
      ทำที่เหลือทั้งหมด<small>{restLine(n, unit, secs, queuedS)}</small>
    </button>
  )
}
