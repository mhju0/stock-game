import { useLayoutEffect } from 'react'

export function useAuthFeedbackScroll(ref, message, origin) {
  useLayoutEffect(() => {
    const feedback = ref.current
    const focused = document.activeElement
    if (!feedback || !message) return
    if (!focused || focused === document.body) {
      feedback.scrollIntoView({ block: 'nearest' })
    } else if (focused === origin.current) {
      const viewport = window.visualViewport
      const top = viewport?.offsetTop ?? 0
      const bottom = top + (viewport?.height ?? window.innerHeight)
      const needed = feedback.getBoundingClientRect().bottom - bottom + 8
      const available = focused.getBoundingClientRect().top - top - 8
      const offset = Math.min(needed, available)
      if (offset > 0) window.scrollBy({ top: offset, behavior: 'instant' })
    }
  }, [ref, message, origin])
}
