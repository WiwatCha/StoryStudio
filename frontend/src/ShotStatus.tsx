import { shotStatus } from './journey'
import type { Shot } from './api'

/** The same status chip for a shot on every page (colour, icon and Thai label). */
export function ShotStatus({ s, busy = 0 }: { s: Shot; busy?: number }) {
  const st = shotStatus(s, busy)
  return <span className={`shot-status st-${st.key}`}><span aria-hidden="true">{st.icon}</span> {st.label}</span>
}
