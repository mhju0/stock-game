import { useLanguage } from './labels'
import { useContext, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { UserContext } from '../context/userContext'
import { getDemoMode, isAuthenticated } from '../auth'
import ThemeToggle from '../components/ThemeToggle'
import { guestCredential, transferHistoricalGames } from './api'
import { Heading } from '../components/Heading'
import { LinkButton, Modal, Panel } from './parts'

export function GuestModeSettings() {
  const lang = useLanguage()
  const ko = lang === 'ko'
  const { i18n } = useTranslation()
  const { logout } = useContext(UserContext)
  const queryClient = useQueryClient()
  const account = isAuthenticated() && !getDemoMode()
  const [confirm, setConfirm] = useState(false)
  const claim = useMutation({
    mutationFn: transferHistoricalGames,
    onSuccess: async () => {
      setConfirm(false)
      await queryClient.invalidateQueries({ queryKey: ['time-machine'] })
    },
  })
  return <>
    <Heading title={ko ? '설정' : 'Settings'} />
    <Panel title={ko ? '화면' : 'Appearance'}>
      <div className="tm-actions">
        <ThemeToggle />
        <label>{ko ? '언어' : 'Language'}<select value={lang} onChange={event => {
          localStorage.setItem('lang', event.target.value)
          i18n.changeLanguage(event.target.value)
        }}>
          <option value="ko">한국어</option><option value="en">English</option>
        </select></label>
      </div>
    </Panel>
    <Panel title={ko ? '계정과 게임 저장' : 'Account and saved games'}>
      {account ? <div className="tm-actions">
        {guestCredential() && <button type="button" className="tm-button" onClick={() => setConfirm(true)}>
          {ko ? '게스트 게임 가져오기' : 'Transfer guest games'}
        </button>}
        <button type="button" className="tm-button" onClick={logout}>{ko ? '로그아웃' : 'Sign out'}</button>
      </div> : <div className="tm-actions">
        <LinkButton to="/login?from=time-machine" primary>{ko ? '로그인' : 'Sign in'}</LinkButton>
        <LinkButton to="/register?from=time-machine">{ko ? '계정 만들기' : 'Create an account'}</LinkButton>
      </div>}
      {claim.isSuccess && <p role="status">{ko ? '게스트 게임을 가져왔습니다.' : 'Guest games transferred.'}</p>}
    </Panel>
    {confirm && <Modal close={() => setConfirm(false)} id="tm-claim-title"
      title={ko ? '게스트 게임을 이 계정으로 옮길까요?' : 'Transfer guest games to this account?'}>
      <p>{ko ? '이 브라우저에 연결된 게스트 게임을 현재 계정에서 이어서 플레이할 수 있습니다.'
        : 'The guest games saved in this browser will be available in the signed-in account.'}</p>
      {claim.isError && <p className="tm-error" role="alert">{ko ? '이전에 실패했습니다.' : 'Transfer failed.'}</p>}
      <div className="tm-actions">
        <button type="button" className="tm-button" onClick={() => setConfirm(false)} autoFocus>{ko ? '취소' : 'Cancel'}</button>
        <button type="button" className="tm-button tm-primary" disabled={claim.isPending}
          onClick={() => claim.mutate()}>{ko ? '게임 이전' : 'Transfer games'}</button>
      </div>
    </Modal>}
  </>
}
