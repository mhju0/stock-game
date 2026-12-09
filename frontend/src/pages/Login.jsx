import { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { apiPost } from '../api'
import { setToken } from '../auth'
import AuthShell from '../components/AuthShell'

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
    setError('')
    if (!username.trim() || !password) {
      setError(t('auth.fillAllFields'))
      return
    }
    setLoading(true)
    setColdStart(false)
    const body = { username: username.trim(), password }
    const data = await apiPost('/auth/login', manageDemo ? { ...body, manage_demo: true } : body, setError)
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
        <div>
          <label htmlFor="login-username" className="form-label">{t('auth.username')}</label>
          <input id="login-username" className="input" value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" placeholder={t('auth.username')} autoFocus />
        </div>
        <div>
          <label htmlFor="login-password" className="form-label">{t('auth.password')}</label>
          <input id="login-password" className="input" type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" placeholder={t('auth.password')} />
        </div>

        {error && <p className="auth-error" role="alert">{error}</p>}

        <button type="submit" className="btn btn-primary auth-submit" disabled={loading}>
          {t(loading ? 'auth.signingIn' : 'auth.login')}
        </button>
      </form>
      <div role="status" aria-live="polite">
        {loading && (
          <div className="auth-loading">
            <div className="auth-loading-track" aria-hidden="true"><span /></div>
            <p className="auth-cold-start">{t(coldStart ? 'auth.coldStartHint' : 'auth.signingIn')}</p>
          </div>
        )}
      </div>
      {!manageDemo && <div className="auth-demo-note">
        <span className="status-dot status-dot-active" />
        <div>
          <div>{t('auth.demoAccount')}</div>
          <div style={{ display: 'flex', flexWrap: 'wrap', columnGap: 12, rowGap: 4 }}>
            <span style={{ whiteSpace: 'nowrap' }}>{t('auth.username')}: demo</span>
            <span style={{ whiteSpace: 'nowrap' }}>{t('auth.password')}: demo1234</span>
          </div>
        </div>
      </div>}
    </AuthShell>
  )
}

export default Login
