import { LoadingLabel } from '../components/LoadingStatus'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { apiPost } from '../api'
import { setToken } from '../auth'
import { isStrongPassword } from '../utils/passwordPolicy'
import AuthShell, { AuthError } from '../components/AuthShell'

function Register() {
  const { t } = useTranslation()
  const [params] = useSearchParams()
  const fromTimeMachine = params.get('from') === 'time-machine'
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const origin = useRef(null)

  const handleSubmit = async (e) => {
    e.preventDefault()
    const form = e.currentTarget
    const formPath = window.location.pathname
    origin.current = document.activeElement
    setError('')
    if (!username.trim() || !password || !confirmPassword) {
      setError(t('auth.fillAllFields'))
      return
    }
    if (password !== confirmPassword) {
      setError(t('auth.passwordMismatch'))
      return
    }
    if (!isStrongPassword(password)) {
      setError(t('auth.passwordRequirements'))
      return
    }
    setLoading(true)
    const data = await apiPost('/auth/register', { username: username.trim(), password }, setError)
    if (!form.isConnected || window.location.pathname !== formPath) return
    setLoading(false)
    if (data && data.access_token) {
      setToken(data.access_token)
      window.location.href = fromTimeMachine ? '/time-machine/settings' : '/games'
    }
  }

  return (
    <AuthShell
      title={t('auth.registerTitle')}
      subtitle={t('auth.registerSubtitle')}
      footer={(
        <div className="auth-footer">
          {t('auth.hasAccount')}{' '}
          <Link to={fromTimeMachine ? "/login?from=time-machine" : "/login"}>{t('auth.login')}</Link>
        </div>
      )}
    >
      <form onSubmit={handleSubmit} className="auth-form">
        <div className="auth-field">
          <label htmlFor="register-username">{t('auth.username')}</label>
          <input id="register-username" value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" />
        </div>
        <div className="auth-field">
          <label htmlFor="register-password">{t('auth.password')}</label>
          <input id="register-password" type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="new-password" aria-describedby="register-password-hint" />
          <p id="register-password-hint" className="form-helper">{t('auth.passwordRequirements')}</p>
        </div>
        <div className="auth-field">
          <label htmlFor="register-confirm-password">{t('auth.confirmPassword')}</label>
          <input id="register-confirm-password" type="password" value={confirmPassword} onChange={e => setConfirmPassword(e.target.value)} autoComplete="new-password" />
          {error && <AuthError origin={origin}>{error}</AuthError>}
        </div>

        <button type="submit" className="tm-button tm-primary auth-submit" disabled={loading}>
          {loading ? <LoadingLabel /> : t('auth.register')}
        </button>
      </form>
    </AuthShell>
  )
}

export default Register
