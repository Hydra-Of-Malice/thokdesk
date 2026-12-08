import { gsap } from 'gsap'
import type { ScrollTrigger as ScrollTriggerType } from 'gsap/ScrollTrigger'

export type ScrollTriggerClass = typeof ScrollTriggerType

let loading: Promise<ScrollTriggerClass> | null = null

/**
 * ScrollTrigger is only needed once the visitor scrolls, so it loads after the hero has
 * painted instead of with the landing chunk. Cached: every caller gets the same instance.
 */
export function loadScrollTrigger(): Promise<ScrollTriggerClass> {
  loading ??= import('gsap/ScrollTrigger').then(({ ScrollTrigger }) => {
    gsap.registerPlugin(ScrollTrigger)
    return ScrollTrigger
  })
  return loading
}

/** Run `fn` once the browser is idle after first paint (with a timeout so it always runs). */
export function afterFirstPaint(fn: () => void): () => void {
  let cancelled = false
  const run = () => {
    if (!cancelled) fn()
  }
  if (typeof window.requestIdleCallback === 'function') {
    const id = window.requestIdleCallback(run, { timeout: 1200 })
    return () => {
      cancelled = true
      window.cancelIdleCallback(id)
    }
  }
  const id = window.setTimeout(run, 200)
  return () => {
    cancelled = true
    window.clearTimeout(id)
  }
}
