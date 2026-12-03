import { useCallback, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import MascotCheer from '../../../components/mascot/MascotCheer'
import { Button } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { getExam, startAttempt } from '../api'
import { ExamProblem, ImageLightbox, UniversityLogo } from '../components/parts'
import { examYearTrack, formatLimit, universityName } from '../view'
import styles from '../MockExam.module.css'
import ui from './ExamDetailPage.module.css'

/**
 * 실기 문제 상세 (/mock-exams/exams/:examId?department=). 시작 전에는 합격작 이미지·공통점 분석을
 * 보여 주지 않는다. v1.5: 고른 학과를 함께 보여 주고 응시 기록에 남긴다.
 * 상단: 로고·대학·학과·학년도·전형·제한 시간 / 본문: 문제·주제물 3장(크게 보기)·안내 / 하단: 시작하기.
 * 타이머는 '실기고사 시작하기'를 눌러 응시가 만들어질 때부터 잰다.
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
        <div className={ui.uni}>
          <span className={ui.logo}>
            <UniversityLogo university={exam.university} size={44} />
          </span>
          <span className={ui.uniText}>
            <span className={ui.uniName}>
              {universityName(exam.university)} ·{' '}
              {exam.department ? exam.department.name : exam.unit.name}
            </span>
            <span className={ui.uniSub}>
              {[
                examYearTrack(exam),
                exam.time_limit_minutes ? formatLimit(exam.time_limit_minutes) : null,
                exam.data_status === 'DEMO' ? '시연용 문제' : null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </span>
          </span>
        </div>

        {/* 시험지: '문제' 꼬리표 · 큰 제목 · 문제 · 제시물 · 안내 한 줄 */}
        <section className={ui.paper} aria-labelledby="paper-title">
          <span className={ui.tag}>문제</span>
          <h2 id="paper-title" className={ui.paperTitle}>
            {exam.topic || exam.title}
          </h2>
          <ExamProblem exam={exam} onZoom={setZoom} showTitle={false} hideTime />
          <ExamInfo exam={exam} />
        </section>

        <MascotCheer
          pose="examday"
          sub={
            exam.time_limit_minutes
              ? `시작하면 ${formatLimit(exam.time_limit_minutes)} 타이머가 켜져요`
              : '시작하면 타이머가 켜져요'
          }
        >
          준비됐나요? 시험 보러 가요!
        </MascotCheer>

        <div className={styles.actions}>
          {startError && (
            <p className={styles.error} role="alert">
              {startError}
            </p>
          )}
          <Button size="compact" withArrow onClick={start} disabled={busy}>
            {busy ? '준비 중…' : '실기고사 시작하기'}
          </Button>
          <p className={styles.small}>제한 시간이 지나도 작품을 올리고 제출할 수 있어요.</p>
        </div>
      </main>
      <ImageLightbox image={zoom} onClose={() => setZoom(null)} />
    </>
  )
}

/** 시험 정보 더 보기: 데이터 상태 · 모집 학과 · 임시 연결 · 출처 (평소엔 접어 둠) */
function ExamInfo({ exam }) {
  const [open, setOpen] = useState(false)
  const lines = [
    exam.data_status === 'DEMO' &&
      '화면 시연을 위한 임시 문제예요. 실제 대학의 기출 문제가 아니에요.',
    exam.data_status === 'UNVERIFIED' &&
      '공식 모집요강으로 확인하기 전인 정보라 실제 시험과 다를 수 있어요.',
    exam.unit.departments.length > 0 &&
      `같은 실기를 보는 학과: ${exam.unit.departments.join(', ')}`,
    exam.department?.demo_mapping &&
      `${exam.department.name}와(과) 이 실기고사의 연결은 기능 시연을 위한 임시 연결이에요.`,
    exam.source_note && `출처: ${exam.source_note}`,
  ].filter(Boolean)
  if (!lines.length) return null
  return (
    <div className={ui.info}>
      <button
        type="button"
        className={ui.infoToggle}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? '시험 정보 접기' : '시험 정보 더 보기'}
      </button>
      {open && (
        <ul className={ui.infoList}>
          {lines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
    </div>
  )
}
