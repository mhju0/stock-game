import { useRef } from 'react'
import EntryShell from './EntryShell'
import { useAuthFeedbackScroll } from './useAuthFeedbackScroll'
import { Heading } from '../timeMachine/parts'

export function AuthError({ children, origin }) {
  const alert = useRef(null)
  useAuthFeedbackScroll(alert, children, origin)
  return <p ref={alert} className="auth-error" role="alert">{children}</p>
}

export default function AuthShell({ title, subtitle, children, footer }) {
  return <EntryShell>
    <div className="entry-split">
      <Heading title={title} subtitle={subtitle} />
      <div className="entry-card auth-card">
        {children}
        {footer}
      </div>
    </div>
  </EntryShell>
}
