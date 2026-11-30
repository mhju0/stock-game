import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DEMO_WRITE_BLOCKED } from '../api'
import { getDemoMode, removeToken } from '../auth'

function DemoWriteDialog({ onClose }) {
  const { t } = useTranslation()
  const dialog = useRef(null)

  useLayoutEffect(() => {
    if (!dialog.current.open) dialog.current.showModal()
  }, [])

  function register() {
    removeToken()
    window.location.assign('/register')
  }

  return (
    <dialog
      ref={dialog}
      className="modal-content demo-write-dialog"
      aria-labelledby="demo-write-title"
      aria-describedby="demo-write-description"
      onClose={onClose}
      onKeyDown={(event) => event.stopPropagation()}
    >
      <h2 id="demo-write-title" className="game-modal-title">{t('auth.demoReadOnlyTitle')}</h2>
      <p id="demo-write-description" className="game-modal-subtitle">{t('auth.demoReadOnlyBody')}</p>
      <div className="demo-write-actions">
        <button className="btn" type="button" autoFocus onClick={() => dialog.current.close()}>
          {t('auth.keepExploring')}
        </button>
        <button className="btn btn-primary" type="button" onClick={register}>
          {t('auth.createOwnAccount')}
        </button>
      </div>
    </dialog>
  )
}

export default function DemoAccess() {
  const { t } = useTranslation()
  const [blocked, setBlocked] = useState(false)
  const mode = getDemoMode()

  useEffect(() => {
    const show = () => setBlocked(true)
    window.addEventListener(DEMO_WRITE_BLOCKED, show)
    return () => window.removeEventListener(DEMO_WRITE_BLOCKED, show)
  }, [])

  return (
    <>
      {mode && <p className="demo-access-note">{t(mode === 'maintainer' ? 'auth.demoMaintainerTitle' : 'auth.demoReadOnlyTitle')}</p>}
      {blocked && <DemoWriteDialog onClose={() => setBlocked(false)} />}
    </>
  )
}
