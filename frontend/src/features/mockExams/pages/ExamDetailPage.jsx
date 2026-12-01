import { useCallback, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import { Button, Card } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { getExam, startAttempt } from '../api'
import { ExamProblem, ImageLightbox, StatusBadge, UniversityLogo } from '../components/parts'
import { UNIT_KIND_LABELS, examYearTrack, universityName } from '../view'
import styles from '../MockExam.module.css'

/**
 * 실기 문제 상세 (/mock-exams/exams/:examId?department=). 시작 전에는 합격작 이미지·공통점 분석을
 * 보여 주지 않는다. v1.5: 고른 학과를 함께 보여 주고 응시 기록에 남긴다.
 */
export default function ExamDetailPage() {
  const { examId } = useParams()
  const departmentId = useSearchParams()[0].get('department')
  const navigate = useNavigate()
  const load = useCallback(() => getExam(examId, departmentId), [examId, departmentId])
  const { data: exam, error, reload } = useAsync(load)
  const [zoom, setZoom] = useState(null)
  const [busy, setBusy] = useState(false)
  const [startError, setStartError] = useState('')

  if (error) {
    return (
      <FullScreenStatus title="실기 문제를 불러오지 못했어요" description={toErrorMessage(error)}>
        <Button onClick={reload}>다시 시도</Button>
      </FullScreenStatus>
    )
  }
  if (!exam) return <FullScreenStatus />

  async function start() {
    setBusy(true)
    setStartError('')
    try {
      // 진행 중이면 그 응시로 (이어서). 고른 학과를 응시 기록에 남긴다
      const attempt = await startAttempt(exam.id, exam.department?.id)
      navigate(`/mock-exams/attempts/${attempt.id}`)
    } catch (err) {
      setStartError(toErrorMessage(err))
      setBusy(false)
    }
  }

  return (
    <>
      <TopBar title="실기 문제" belowHeader />
      <main className={styles.body}>
        <Card className={styles.section}>
          <span className={styles.uniHead}>
            <UniversityLogo university={exam.university} size={40} />
            <span className={styles.uniText}>
              <span className={styles.uniName}>{universityName(exam.university)}</span>
              <span className={styles.uniSub}>
                {exam.department
                  ? exam.department.name
                  : `${exam.unit.name} · ${UNIT_KIND_LABELS[exam.unit.kind]}`}
              </span>
            </span>
          </span>
          <span className={styles.itemTitle}>{exam.title}</span>
          <span className={styles.itemMeta}>
            {[examYearTrack(exam), exam.practical_type_label].filter(Boolean).join(' · ')}
          </span>
          {exam.unit.departments.length > 0 && (
            <span className={styles.small}>모집 학과: {exam.unit.departments.join(', ')}</span>
          )}
          <span className={styles.badges}>
            <StatusBadge status={exam.data_status} />
          </span>
        </Card>

        {exam.data_status === 'DEMO' && (
          <p className={styles.notice} role="note">
            화면 시연을 위한 임시 문제예요. 실제 대학의 기출 문제가 아니에요.
          </p>
        )}
        {exam.data_status === 'UNVERIFIED' && (
          <p className={styles.notice} role="note">
            공식 모집요강으로 확인하기 전인 정보예요. 실제 시험과 다를 수 있어요.
          </p>
        )}

        {(exam.student_notice || exam.department?.demo_mapping) && (
          <div className={styles.section}>
            {exam.student_notice && <p className={styles.sourceNote}>{exam.student_notice}</p>}
            {exam.department?.demo_mapping && (
              <p className={styles.sourceNote}>
                {exam.department.name}와(과) 이 실기고사의 연결은 기능 시연을 위한 임시 연결이에요.
              </p>
            )}
          </div>
        )}

        <Card className={styles.section}>
          <h2 className={styles.heading}>실기 문제</h2>
          <ExamProblem exam={exam} onZoom={setZoom} />
          {exam.source_note && <p className={styles.small}>출처: {exam.source_note}</p>}
        </Card>

        <div className={styles.actions}>
          {startError && (
            <p className={styles.error} role="alert">
              {startError}
            </p>
          )}
          <Button size="compact" withArrow onClick={start} disabled={busy}>
            {busy ? '준비 중…' : '실기고사 시작'}
          </Button>
          <p className={styles.small}>
            시작하면 타이머가 켜져요. 제한 시간이 지나도 작품을 올리고 제출할 수 있어요.
          </p>
        </div>
      </main>
      <ImageLightbox image={zoom} onClose={() => setZoom(null)} />
    </>
  )
}
