import { LoadingTrack } from '../components/LoadingStatus'
import { useState, useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { apiPost } from '../api'
import { setToken } from '../auth'
import AuthShell, { AuthError } from '../components/AuthShell'
import { useAuthFeedbackScroll } from '../components/useAuthFeedbackScroll'

function Login() {
  const { t } = useTranslation()
  const [params] = useSearchParams()
  const fromTimeMachine = params.get('from') === 'time-machine'
  const manageDemo = params.get('mode') === 'demo-maintenance'
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [coldStart, setColdStart] = useState(false)
  const feedback = useRef(null)
  const origin = useRef(null)
  const status = loading ? t(coldStart ? 'auth.coldStartHint' : 'auth.signingIn') : ''
  useAuthFeedbackScroll(feedback, status, origin)

  // Render free tier spins down; the first request can take tens of seconds.
  // After a short delay show a hint so the app doesn't look broken.
  useEffect(() => {
    if (!loading) return
    const timer = setTimeout(() => setColdStart(true), 4000)
    return () => clearTimeout(timer)
  }, [loading])

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (loading) return
    const form = e.currentTarget
    const formPath = window.location.pathname
    origin.current = document.activeElement
    setError('')
    if (!username.trim() || !password) {
      setError(t('auth.fillAllFields'))
      return
    }
    setLoading(true)
    setColdStart(false)
    const body = { username: username.trim(), password }
    const data = await apiPost('/auth/login', manageDemo ? { ...body, manage_demo: true } : body, setError)
    if (!form.isConnected || window.location.pathname !== formPath) return
    if (data && data.access_token) {
      setToken(data.access_token)
      window.location.href = fromTimeMachine ? '/time-machine/settings' : '/games'
    } else {
      setLoading(false)
    }
  }

  return (
    <AuthShell
      title={t(manageDemo ? 'auth.demoMaintainerTitle' : 'auth.loginTitle')}
      subtitle={t(manageDemo ? 'auth.demoMaintainerSubtitle' : 'auth.loginSubtitle')}
      footer={(
        <div className="auth-footer">
          {manageDemo ? <Link to={fromTimeMachine ? "/login?from=time-machine" : "/login"}>{t('auth.standardLoginLink')}</Link> : (
            <>{t('auth.noAccount')}{' '}<Link to={fromTimeMachine ? "/register?from=time-machine" : "/register"}>{t('auth.register')}</Link></>
          )}
        </div>
      )}
    >
      <form onSubmit={handleSubmit} className="auth-form">
        <div className="auth-field">
          <label htmlFor="login-username">{t('auth.username')}</label>
          <input id="login-username" value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" />
        </div>
        <div className="auth-field">
          <label htmlFor="login-password">{t('auth.password')}</label>
          <input id="login-password" type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" />
          {error && <AuthError origin={origin}>{error}</AuthError>}
          <div role="status" className="auth-status">
            {loading && <div ref={feedback} className="auth-loading">
              <LoadingTrack />
              <p>{status}</p>
            </div>}
          </div>
        </div>

        <button type="submit" className="tm-button tm-primary auth-submit" disabled={loading}>
          {t(loading ? 'auth.signingIn' : 'auth.login')}
        </button>
      </form>
      {!manageDemo && <div className="auth-demo-note">
        <p><strong>{t('auth.demoAccount')}</strong></p>
        <div className="auth-demo-credentials">
          <span>{t('auth.username')}: demo</span>
          <span>{t('auth.password')}: demo1234</span>
        </div>
      </div>}
    </AuthShell>
  )
}

export default Login
