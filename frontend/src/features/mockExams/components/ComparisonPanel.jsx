import { useEffect, useState } from 'react'
import { LoaderCircle } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { Button, Card } from '../../../components/ui'
import { toErrorMessage } from '../../../utils/errorMessages'
import { requestAnalysis } from '../api'
import { analysisView } from '../view'
import styles from '../MockExam.module.css'
import { ReportAiButton } from '../../aiSafety/ReportAiButton'

const POLL_MS = 4000

/**
 * 합격작 비교 분석 (v1.5). 점수·수치·그래프 없이 문단만:
 * 합격작들의 공통적인 특징 / 내 작품과의 공통점 / 내 작품과의 차이점 및 개선 방향.
 * 분석 중에는 진행 상태를 보여 주고 주기적으로 다시 불러온다 (새로고침해도 결과 유지).
 * 결과가 없으면 가짜 피드백을 보여 주지 않는다.
 */
export default function ComparisonPanel({ attempt, onChanged }) {
  const location = useLocation()
  const view = analysisView(attempt.comparison)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!view.polling) return undefined
    const id = setInterval(onChanged, POLL_MS)
    return () => clearInterval(id)
  }, [view.polling, onChanged])

  async function request() {
    setBusy(true)
    setError('')
    try {
      await requestAnalysis(attempt.id)
      onChanged()
    } catch (err) {
      setError(toErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const fb = attempt.feedback
  return (
    <Card className={styles.section} aria-labelledby="compare-title" aria-busy={view.polling}>
      <h2 id="compare-title" className={styles.heading}>
        합격작 비교 분석
      </h2>

      {view.tone === 'ready' && fb ? (
        <>
          <div className={styles.feedbackBlock}>
            <h3>합격작들의 공통적인 특징</h3>
            <p>{fb.common_traits}</p>
          </div>
          <div className={styles.feedbackBlock}>
            <h3>내 작품과의 공통점</h3>
            <p>{fb.similarities}</p>
          </div>
          <div className={styles.feedbackBlock}>
            <h3>내 작품과의 차이점 및 개선 방향</h3>
            <p>{fb.differences}</p>
            <p>{fb.suggestions}</p>
          </div>
          {fb.basis && <p className={styles.sourceNote}>{fb.basis}</p>}
          <p className={styles.sourceNote}>
            AI 분석은 틀릴 수 있어요. 합격작과 다르다고 잘못된 표현은 아니니 참고용으로 봐 주세요.
          </p>
          <ReportAiButton targetType="MOCK_EXAM" targetId={attempt.id} />
        </>
      ) : view.tone === 'progress' ? (
        <p className={styles.progress} role="status">
          <LoaderCircle size={18} className={styles.spin} aria-hidden />
          {view.text}
        </p>
      ) : (
        <p className={view.tone === 'error' ? styles.error : styles.muted} role={view.tone === 'error' ? 'alert' : undefined}>
          {view.text}
        </p>
      )}

      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
      {view.action === 'request' && (
        <Button onClick={request} disabled={busy}>
          {busy
            ? '요청 중…'
            : attempt.comparison.status === 'FAILED'
              ? '다시 분석하기'
              : '합격작 비교 분석 받기'}
        </Button>
      )}
      {view.action === 'consent' && (
        <Link
          to="/ai-consent?purpose=MOCK_EXAM_COMPARISON"
          state={{ from: location.pathname }}
          className={styles.more}
        >
          동의하고 분석 받기
        </Link>
      )}
    </Card>
  )
}
