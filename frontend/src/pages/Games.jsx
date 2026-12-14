import { useContext, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { getDemoMode } from '../auth'
import { UserContext } from '../context/userContext'
import {
  useDeleteSessionMutation,
  useSessionListQuery,
  useUpdateSessionMutation,
} from '../query/queries'
import { formatDateTime, formatMoney } from '../utils/formatters'
import { useDialogMechanics } from '../dialog/useDialogMechanics'
import { gamePath, sessionStatusLabelKey } from '../sessionRoutes'

function gameProgressPercent(session) {
  const start = new Date(session.start_date).getTime()
  const end = new Date(session.end_date).getTime()
  const checkpoint = session.status === 'active'
    ? Date.now()
    : session.status === 'expired'
      ? end
      : new Date(
        session.completed_at || session.updated_at || session.last_updated_at || session.end_date
      ).getTime()
  if (![start, end, checkpoint].every(Number.isFinite) || end <= start) return 0

  return Math.round(Math.min(1, Math.max(0, (checkpoint - start) / (end - start))) * 100)
}

function PageState({ title, body, actionLabel, onAction, loading = false, children }) {
  return (
    <div className="card page-state-card">
      <h1 className="page-state-title">
        {title}
      </h1>
      {body && (
        <p className="page-state-body">
          {body}
        </p>
      )}
      {children}
      {actionLabel && (
        <button type="button" className="btn btn-primary" onClick={onAction} disabled={loading}>
          {loading ? '...' : actionLabel}
        </button>
      )}
    </div>
  )
}

function ModalShell({ title, description, closeLabel, onClose, dismissible = true, children, maxWidth = 560 }) {
  const dialog = useDialogMechanics({
    onDismiss: onClose,
    dismissible,
    hasDescription: Boolean(description),
  })

  return (
    <div
      className="modal-overlay"
      {...dialog.backdropProps}
    >
      <div
        className="modal-content game-modal"
        style={{ maxWidth }}
        {...dialog.surfaceProps}
      >
        <div className="game-modal-header">
          <div>
            <h2 className="game-modal-title" {...dialog.titleProps}>{title}</h2>
            {description && (
              <p className="game-modal-subtitle" {...dialog.descriptionProps}>{description}</p>
            )}
          </div>
          <button
            type="button"
            className="modal-close-btn"
            onClick={dialog.dismiss}
            aria-label={closeLabel}
          >
            ×
          </button>
        </div>
        {children}
      </div>
    </div>
  )
}

function GameSessionCard({ session, locale, onOpen, onManage, t }) {
  const isPlayable = session.status === 'active'
  const progress = gameProgressPercent(session)

  return (
    <article className="card game-session-card">
      <div className="game-card-topline">
        <div className="game-card-title-group">
          <h3 className="game-card-title">
            {session.title || t('games.cardTitle')}
          </h3>
          <div className="game-card-date">
            {t('games.startedAt', { date: formatDateTime(session.start_date, locale, false) })}
          </div>
        </div>
        <div className="game-card-controls">
          <span className={`game-status-pill ${isPlayable ? 'game-status-pill-active' : ''}`}>
            {t(sessionStatusLabelKey(session))}
          </span>
          <button
            type="button"
            className="game-manage-btn"
            onClick={onManage}
            aria-label={t('games.manageGameAria', { title: session.title || t('games.cardTitle') })}
          >
            <span className="game-manage-text">{t('games.manageGame')}</span>
            <span aria-hidden="true" className="game-manage-dots">•••</span>
          </button>
        </div>
      </div>

      <div className="metric-grid game-card-metrics">
        <div className="game-card-value">
          <div className="metric-label">{t(isPlayable ? 'games.currentValue' : session.valuation_source === 'cash_only_session_balance' ? 'game.cashOnlyValue' : 'game.endingValue')}</div>
          <div className="game-card-metric-value">
            {Number.isFinite(session.current_value_krw) ? formatMoney(session.current_value_krw, 'KRW') : t('common.unavailable')}
          </div>
          {!isPlayable && session.valuation_as_of && <time className="game-card-muted" dateTime={session.valuation_as_of}>{new Date(session.valuation_as_of).toLocaleString(locale)}</time>}
          {!isPlayable && session.valuation_uses_live_fx && <p className="game-card-muted">{t('game.liveFxFallback')}</p>}
        </div>
        <div>
          <div className="metric-label">{t('games.return')}</div>
          <div className={`game-card-metric-value ${Number.isFinite(session.current_return_pct) ? session.current_return_pct >= 0 ? 'positive' : 'negative' : ''}`}>
            {Number.isFinite(session.current_return_pct) ? `${session.current_return_pct >= 0 ? '+' : ''}${session.current_return_pct}%` : t('common.unavailable')}
          </div>
        </div>
        <div>
          <div className="metric-label">{t('games.duration')}</div>
          <div className="game-card-metric-value">{t('games.days', { count: session.duration_days })}</div>
        </div>
        <div>
          <div className="metric-label">{t('games.lastUpdated')}</div>
          <div className="game-card-muted">
            {formatDateTime(session.last_updated_at, locale)}
          </div>
        </div>
      </div>

      <div className="game-progress-row">
        <div className="game-progress-copy">
          <span>{t('games.progressLabel')}</span>
          <strong>{t('games.progressComplete', { percent: progress })}</strong>
        </div>
        <div
          className="game-progress-track"
          role="progressbar"
          aria-label={t('games.progressLabel')}
          aria-valuemin="0"
          aria-valuemax="100"
          aria-valuenow={progress}
        >
          <span style={{ transform: `scaleX(${progress / 100})` }} />
        </div>
      </div>

      <button type="button" className={`btn game-open-btn${isPlayable ? ' btn-primary' : ''}`} onClick={onOpen}>
        <span>{isPlayable ? t('games.continue') : t('games.view')}</span>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M5 12h14M13 6l6 6-6 6" />
        </svg>
      </button>
    </article>
  )
}

function DetailItem({ label, children }) {
  return (
    <div className="game-detail-item">
      <div className="metric-label">{label}</div>
      <div className="game-detail-value">{children}</div>
    </div>
  )
}

function ArchiveGameModal({ session, t, onClose, onArchive, onArchived }) {
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const archive = async () => {
    if (submitting) return
    setSubmitting(true)
    setError('')
    try {
      const data = await onArchive(session.id, { status: 'archived' })
      if (data?.session) onArchived(data.session)
    } catch (requestError) {
      setError(requestError.message || t('common.error'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <ModalShell
      title={t('games.archiveConfirmTitle')}
      description={t('games.archiveConfirmBody', { title: session.title || t('games.cardTitle') })}
      closeLabel={t('common.close')}
      onClose={onClose}
      dismissible={!submitting}
      maxWidth={480}
    >
      <div className="delete-confirmation">
        {error && <div className="form-error form-error-block">{error}</div>}
        <div className="game-modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </button>
          <button type="button" className="btn btn-primary" onClick={archive} disabled={submitting}>
            {submitting ? t('common.loading') : t('games.archiveGame')}
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

function GameManagementModal({ session, locale, t, onClose, onSave, onUpdated, onRequestDelete, onRequestArchive }) {
  const [title, setTitle] = useState(session.title || '')
  const [submitting, setSubmitting] = useState('')
  const [error, setError] = useState('')
  const titleTooLong = title.trim().length > 80
  const titleUnchanged = title.trim() === (session.title || '').trim()

  const updateSession = async (payload, action) => {
    setSubmitting(action)
    setError('')
    try {
      const data = await onSave(session.id, payload)
      if (data?.session) onUpdated(data.session)
    } catch (requestError) {
      setError(requestError.message || t('common.error'))
    } finally {
      setSubmitting('')
    }
  }

  return (
    <ModalShell
      title={t('games.settingsTitle')}
      description={t('games.settingsSubtitle')}
      closeLabel={t('common.close')}
      onClose={onClose}
      dismissible={!submitting}
      maxWidth={620}
    >
      <div className="game-management">
        <div className="game-management-hero">
          <div>
            <div className="game-card-title">{session.title || t('games.cardTitle')}</div>
            <div className="game-card-date">{t(sessionStatusLabelKey(session))}</div>
          </div>
          <span className={`game-status-pill ${session.status === 'active' ? 'game-status-pill-active' : ''}`}>
            {t(sessionStatusLabelKey(session))}
          </span>
        </div>

        <div className="game-detail-grid">
          <DetailItem label={t('games.startDate')}>
            {formatDateTime(session.start_date, locale)}
          </DetailItem>
          <DetailItem label={t('games.endDate')}>
            {formatDateTime(session.end_date, locale)}
          </DetailItem>
          <DetailItem label={t('games.startingCash')}>
            {formatMoney(session.starting_balance_krw, 'KRW')}
          </DetailItem>
          <DetailItem label={t('games.currentValue')}>
            {Number.isFinite(session.current_value_krw) ? formatMoney(session.current_value_krw, 'KRW') : t('common.unavailable')}
          </DetailItem>
        </div>

        <label className="game-rename-field">
          <span className="setup-label">{t('games.gameName')}</span>
          <input
            className="input"
            data-autofocus="true"
            value={title}
            maxLength={80}
            onChange={(event) => setTitle(event.target.value)}
            placeholder={t('games.gameNamePlaceholder')}
            disabled={Boolean(submitting)}
          />
          {titleTooLong && <span className="form-error">{t('games.titleTooLong')}</span>}
        </label>

        {error && <div className="form-error form-error-block">{error}</div>}

        <div className="game-settings-actions">
          <button
            type="button"
            className="btn"
            onClick={() => updateSession({ title: title.trim() || null }, 'rename')}
            disabled={Boolean(submitting) || titleTooLong || titleUnchanged}
          >
            {submitting === 'rename' ? t('common.loading') : t('games.saveName')}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => onRequestArchive(session)}
            disabled={Boolean(submitting) || session.status === 'archived'}
          >
            {t('games.archiveGame')}
          </button>
        </div>

        <div className="danger-zone">
          <div>
            <div className="danger-zone-title">{t('games.deletePermanent')}</div>
            <p className="danger-zone-copy">{t('games.deleteHint')}</p>
          </div>
          <button
            type="button"
            className="btn btn-danger"
            onClick={() => onRequestDelete(session)}
            disabled={Boolean(submitting)}
          >
            {t('games.deleteGame')}
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

function DeleteGameModal({ session, t, onClose, onDelete, onDeleted }) {
  const [confirmation, setConfirmation] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const requiredPhrase = t('games.deleteConfirmPhrase')
  const canDelete = confirmation.trim() === requiredPhrase

  const deleteSession = async () => {
    if (!canDelete || submitting) return
    setSubmitting(true)
    setError('')
    try {
      const data = await onDelete(session.id)
      if (data?.status === 'success') onDeleted()
    } catch (requestError) {
      setError(requestError.message || t('common.error'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <ModalShell
      title={t('games.deleteConfirmTitle')}
      description={t('games.deleteConfirmBody', { title: session.title || t('games.cardTitle') })}
      closeLabel={t('common.close')}
      onClose={onClose}
      dismissible={!submitting}
      maxWidth={520}
    >
      <div className="delete-confirmation">
        <p className="delete-confirmation-scope">
          {t('games.deleteConfirmScope')}
        </p>
        <label>
          <span className="setup-label">{t('games.deleteConfirmPhraseLabel', { phrase: requiredPhrase })}</span>
          <input
            className="input"
            data-autofocus="true"
            value={confirmation}
            onChange={(event) => setConfirmation(event.target.value)}
            placeholder={t('games.deleteConfirmPlaceholder')}
            disabled={submitting}
          />
        </label>
        {error && <div className="form-error form-error-block">{error}</div>}
        <div className="game-modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </button>
          <button
            type="button"
            className="btn btn-danger"
            onClick={deleteSession}
            disabled={!canDelete || submitting}
          >
            {submitting ? t('common.loading') : t('games.deleteGame')}
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

function Games() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const { currentUserId } = useContext(UserContext)
  const sessionsQuery = useSessionListQuery(currentUserId, { includeAll: true })
  const updateSessionMutation = useUpdateSessionMutation(currentUserId)
  const deleteSessionMutation = useDeleteSessionMutation(currentUserId)
  const sessions = useMemo(
    () => Array.isArray(sessionsQuery.data?.sessions) ? sessionsQuery.data.sessions : [],
    [sessionsQuery.data?.sessions],
  )
  const loading = sessionsQuery.isLoading || (
    sessionsQuery.isFetching && !sessionsQuery.data
  )

  const readOnly = getDemoMode() === 'read-only'
  const demoReported = useRef(false)
  useEffect(() => {
    if (readOnly && sessions.length && !demoReported.current) {
      demoReported.current = true
      window.dispatchEvent(new CustomEvent('product-action', { detail: 'demo_loaded' }))
    }
  }, [readOnly, sessions.length])

  const [managingSession, setManagingSession] = useState(null)
  const [deletingSession, setDeletingSession] = useState(null)
  const [archivingSession, setArchivingSession] = useState(null)
  const [coldStart, setColdStart] = useState(false)
  const coldStartTimerRef = useRef(null)

  const locale = i18n.language === 'ko' ? 'ko-KR' : 'en-US'

  // Render free tier spins down; a returning visitor's first request here can
  // take tens of seconds. After a short delay show the same hint Login uses
  // so this (the app's real entry point) doesn't look broken either.
  useEffect(() => {
    if (loading) {
      coldStartTimerRef.current = setTimeout(() => setColdStart(true), 4000)
    } else {
      clearTimeout(coldStartTimerRef.current)
      setColdStart(false)
    }
    return () => clearTimeout(coldStartTimerRef.current)
  }, [loading])

  const activeSessions = useMemo(
    () => sessions.filter((session) => session.status === 'active'),
    [sessions]
  )
  const otherSessions = useMemo(
    () => sessions.filter((session) => session.status !== 'active'),
    [sessions]
  )

  const handleUpdated = () => {
    setManagingSession(null)
  }

  const handleDeleted = () => {
    setDeletingSession(null)
    setManagingSession(null)
    navigate('/games', { replace: true })
  }

  if (loading) {
    return <PageState title={t('games.loading')} body={coldStart ? t('auth.coldStartHint') : ''} />
  }

  if (sessionsQuery.isError) {
    return (
      <PageState
        title={t('games.errorTitle')}
        body={sessionsQuery.error?.message || t('common.loadError')}
        actionLabel={t('games.retry')}
        onAction={() => sessionsQuery.refetch()}
      />
    )
  }

  return (
    <div>
      <div className="page-header games-page-header">
        <div className="page-header-copy">
          <h1 className="page-title">
            {t('games.title')}
          </h1>
          <p className="page-subtitle">
            {t(readOnly ? 'auth.demoReadOnlyTitle' : 'games.selectBody')}
          </p>
        </div>
        {!readOnly && <Link to="/time-machine/new" className="btn btn-primary games-create-btn">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M12 5v14M5 12h14" />
          </svg>
          <span>{t('games.create')}</span>
        </Link>}
      </div>

      {sessions.length === 0 && (
        <PageState
          title={t('games.emptyTitle')}
          body={readOnly ? undefined : t('games.emptyBody')}
          actionLabel={readOnly ? undefined : t('games.create')}
          onAction={() => navigate('/time-machine/new')}
        />
      )}

      {activeSessions.length > 0 && (
        <section className="games-section" aria-labelledby="active-games-title">
          <div className="section-heading">
            <h2 id="active-games-title" className="summary-title">{t('games.activeTitle')}</h2>
            <span>{activeSessions.length}</span>
          </div>
          <div className="games-grid">
            {activeSessions.map((session) => (
              <GameSessionCard
                key={session.id}
                session={session}
                locale={locale}
                onOpen={() => navigate(gamePath(session.id))}
                onManage={() => setManagingSession(session)}
                t={t}
              />
            ))}
          </div>
        </section>
      )}

      {otherSessions.length > 0 && (
        <section className="games-section" aria-labelledby="past-games-title">
          <div className="section-heading">
            <h2 id="past-games-title" className="summary-title">{t('games.pastTitle')}</h2>
            <span>{otherSessions.length}</span>
          </div>
          <div className="games-grid">
            {otherSessions.map((session) => (
              <GameSessionCard
                key={session.id}
                session={session}
                locale={locale}
                onOpen={() => navigate(gamePath(session.id))}
                onManage={() => setManagingSession(session)}
                t={t}
              />
            ))}
          </div>
        </section>
      )}

      {managingSession && (
        <GameManagementModal
          session={managingSession}
          locale={locale}
          t={t}
          onClose={() => setManagingSession(null)}
          onSave={(sessionId, updates) => updateSessionMutation.mutateAsync({ sessionId, updates })}
          onUpdated={handleUpdated}
          onRequestDelete={(session) => {
            setManagingSession(null)
            setDeletingSession(session)
          }}
          onRequestArchive={(session) => {
            setManagingSession(null)
            setArchivingSession(session)
          }}
        />
      )}

      {deletingSession && (
        <DeleteGameModal
          session={deletingSession}
          t={t}
          onClose={() => setDeletingSession(null)}
          onDelete={(sessionId) => deleteSessionMutation.mutateAsync(sessionId)}
          onDeleted={handleDeleted}
        />
      )}

      {archivingSession && (
        <ArchiveGameModal
          session={archivingSession}
          t={t}
          onClose={() => setArchivingSession(null)}
          onArchive={(sessionId, updates) => updateSessionMutation.mutateAsync({ sessionId, updates })}
          onArchived={(updatedSession) => {
            setArchivingSession(null)
            handleUpdated(updatedSession)
          }}
        />
      )}
    </div>
  )
}

export default Games
