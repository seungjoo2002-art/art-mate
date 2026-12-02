import { useState } from 'react'
import { useConfirm } from '../../app/providers/ConfirmContext'
import { Bot, GraduationCap, LogOut, Mic, Paintbrush, TrendingUp } from 'lucide-react'
import { useAuth } from '../../app/providers/AuthContext'
import TopBar from '../../components/layout/TopBar'
import DatasetConsentCard from '../../features/dataset/DatasetConsentCard'
import { getAiConsent, revokeAiConsent } from '../../features/feedback/aiApi'
import { getConsent, revokeConsent } from '../../features/feedback/api'
import NotificationSettings from '../../features/notifications/components/NotificationSettings'
import { useAsync } from '../../hooks/useAsync'
import { toErrorMessage } from '../../utils/errorMessages'
import { Group, Row } from './MyRows'
import styles from './MyPage.module.css'

/** 마이페이지 > 설정: 녹음·AI 동의, 학습 데이터 동의, 알림, 로그아웃 */
export default function MySettingsPage() {
  const { signOut } = useAuth()
  return (
    <>
      <TopBar title="설정" belowHeader />
      <main className={styles.settings}>
        <Group title="녹음·AI 기능 동의">
          <ConsentRow
            icon={Mic}
            title="피드백 녹음"
            load={getConsent}
            revoke={revokeConsent}
            confirmMessage="새로 녹음하거나 녹음 파일을 올릴 수 없고, 대기 중인 글자 변환은 취소돼요. 이미 저장한 녹음은 남아요."
          />
          <ConsentRow
            icon={Bot}
            title="AI 피드백 정리"
            load={loadAiSummaryConsent}
            revoke={revokeAiSummaryConsent}
            confirmMessage={AI_REVOKE_MESSAGE}
          />
          <ConsentRow
            icon={TrendingUp}
            title="AI 성장 코칭"
            load={loadGrowthConsent}
            revoke={revokeGrowthConsent}
            confirmMessage={AI_REVOKE_MESSAGE}
          />
          <ConsentRow
            icon={Paintbrush}
            title="AI 수정본 (작품 이미지)"
            load={loadVisualConsent}
            revoke={revokeVisualConsent}
            confirmMessage={AI_REVOKE_MESSAGE}
          />
          <ConsentRow
            icon={GraduationCap}
            title="실기 모의고사 합격작 비교"
            load={loadMockConsent}
            revoke={revokeMockConsent}
            confirmMessage={AI_REVOKE_MESSAGE}
          />
        </Group>

        <section className={styles.group}>
          <h2 className={styles.groupTitle}>AI 첨삭 학습 데이터 (선택)</h2>
          <DatasetConsentCard />
        </section>

        <section className={styles.group}>
          <h2 className={styles.groupTitle}>알림</h2>
          <NotificationSettings />
        </section>

        <Group>
          <Row icon={LogOut} label="로그아웃" danger onClick={signOut} />
        </Group>
      </main>
    </>
  )
}

// 동의별 조회·철회 (모듈 상수라 렌더마다 새로 만들어지지 않음 → useAsync가 다시 부르지 않음)
const loadAiSummaryConsent = () => getAiConsent('FEEDBACK_SUMMARY')
const revokeAiSummaryConsent = () => revokeAiConsent('FEEDBACK_SUMMARY')
const loadGrowthConsent = () => getAiConsent('GROWTH_COACHING')
const revokeGrowthConsent = () => revokeAiConsent('GROWTH_COACHING')
const loadVisualConsent = () => getAiConsent('VISUAL_CRITIQUE')
const revokeVisualConsent = () => revokeAiConsent('VISUAL_CRITIQUE')
const loadMockConsent = () => getAiConsent('MOCK_EXAM_COMPARISON')
const revokeMockConsent = () => revokeAiConsent('MOCK_EXAM_COMPARISON')
const AI_REVOKE_MESSAGE = '진행 중인 AI 작업은 취소되고, 이미 만든 결과는 남아요.'

// v1.6.3 AI 동의 기록 표시 (동의 일시·연령 구간·동의서 버전·상태)
const BAND_LABEL = { UNDER_14: '만 14세 미만', TEEN: '만 14~18세', ADULT: '만 19세 이상' }
const LIMITED = {
  TEEN_NOT_ENABLED: '이용 제한',
  UNDER_14_BLOCKED: '이용 제한',
  GUARDIAN_PENDING: '보호자 확인 대기',
  PROVIDER_AGE_RESTRICTED: '이용 제한',
}
function consentDetail(status) {
  const c = status?.consent
  if (!c || c.revoked_at) return null
  const date = new Date(c.granted_at).toLocaleDateString('ko-KR')
  const parts = [`${date} 동의 기록`]
  if (c.age_band) parts.push(BAND_LABEL[c.age_band] ?? c.age_band)
  if (c.minor_attested_at) parts.push('보호자 동의 확인 체크함')
  parts.push(`동의서 ${c.policy_version}`)
  return parts.join(' · ')
}

/** 동의 상태 + 철회 (각 동의서에 "마이페이지에서 언제든 철회 가능"으로 안내함) */
function ConsentRow({ icon: Icon, title, load, revoke, confirmMessage }) {
  const confirm = useConfirm()
  const { data: consent, reload } = useAsync(load)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function handleRevoke() {
    const ok = await confirm({
      title: `${title} 동의를 철회할까요?`,
      message: confirmMessage,
      confirmLabel: '철회하기',
      danger: true,
    })
    if (!ok) return
    setBusy(true)
    setError('')
    try {
      await revoke()
      reload()
    } catch (err) {
      setError(toErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={`${styles.row} ${styles.wrap}`}>
      <span className={styles.icon}>
        <Icon size={17} aria-hidden />
      </span>
      <span className={styles.rowLabel}>{title}</span>
      {consent?.is_valid || LIMITED[consent?.reason] ? (
        <>
          <span className={`${styles.badge} ${consent.is_valid ? styles.on : ''}`}>
            {consent.is_valid ? '동의함' : LIMITED[consent.reason]}
          </span>
          <button type="button" className={styles.revoke} onClick={handleRevoke} disabled={busy}>
            {busy ? '철회하는 중…' : '철회'}
          </button>
        </>
      ) : (
        consent && <span className={styles.badge}>동의 안 함</span>
      )}
      {consentDetail(consent) && <p className={styles.consentDetail}>{consentDetail(consent)}</p>}
      {error && <p className={styles.error}>{error}</p>}
    </div>
  )
}
