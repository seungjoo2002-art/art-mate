import { useCallback, useState } from 'react'
import { ChevronRight, Search } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import TopBar from '../../../components/layout/TopBar'
import { Button, Input } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { formatUploadedAt } from '../../../utils/date'
import { toErrorMessage } from '../../../utils/errorMessages'
import { listAttempts } from '../api'
import { StatusBadge, UniversityLogo } from '../components/parts'
import { examYearTrack, universityName } from '../view'
import styles from '../MockExam.module.css'

/** 실기 모의고사 메인 (/mock-exams): 새로 시작 · 대학 찾기 · 진행 중 · 완료 기록 */
export default function MockExamHomePage() {
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const load = useCallback(() => listAttempts(), [])
  const { data, error, reload } = useAsync(load)
  const inProgress = data?.filter((a) => a.status === 'IN_PROGRESS') ?? []
  const submitted = data?.filter((a) => a.status === 'SUBMITTED') ?? []

  function search(e) {
    e.preventDefault()
    navigate(`/mock-exams/universities${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`)
  }

  return (
    <>
      <TopBar title="실기 모의고사" belowHeader />
      <main className={styles.body}>
        <p className={styles.lead}>
          대학과 실기 문제를 골라 실제 시험처럼 시간을 재며 그리고, 완성작을 제출해 기록으로
          남겨요.
        </p>
        <Button withArrow onClick={() => navigate('/mock-exams/universities')}>
          새로운 실기 모의고사 시작
        </Button>

        <section className={styles.section} aria-labelledby="mock-search">
          <h2 id="mock-search" className={styles.heading}>
            대학 선택
          </h2>
          <form onSubmit={search} role="search">
            <Input
              icon={Search}
              aria-label="대학명 검색"
              placeholder="대학명으로 찾기 (예: 건국대학교)"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              enterKeyHint="search"
            />
          </form>
        </section>

        {error ? (
          <p className={styles.error} role="alert">
            {toErrorMessage(error)}{' '}
            <button type="button" className={styles.more} onClick={reload}>
              다시 시도
            </button>
          </p>
        ) : (
          <>
            <AttemptSection
              title="진행 중인 실기 모의고사"
              attempts={data && inProgress}
              empty="진행 중인 모의고사가 없어요."
              to={(a) => `/mock-exams/attempts/${a.id}`}
              action="이어서 하기"
            />
            <AttemptSection
              title="완료한 실기 모의고사"
              attempts={data && submitted}
              empty="아직 제출한 모의고사가 없어요."
              to={(a) => `/mock-exams/attempts/${a.id}/result`}
              action="기록 보기"
            />
          </>
        )}
      </main>
    </>
  )
}

const PREVIEW_COUNT = 5

function AttemptSection({ title, attempts, empty, to, action }) {
  const [all, setAll] = useState(false)
  const shown = attempts && !all ? attempts.slice(0, PREVIEW_COUNT) : attempts
  return (
    <section className={styles.section}>
      <h2 className={styles.heading}>{title}</h2>
      {!attempts ? (
        <p className={styles.small} aria-busy="true">
          불러오는 중…
        </p>
      ) : attempts.length ? (
        <ul className={styles.list}>
          {shown.map((a) => (
            <li key={a.id}>
              <Link to={to(a)} className={styles.item}>
                <span className={styles.uniHead}>
                  <UniversityLogo university={a.university} size={32} />
                  <span>
                    <span className={styles.itemTitle}>{universityName(a.university)}</span>
                    <span className={styles.uniSub}>
                      {' '}
                      {a.unit_name}
                    </span>
                  </span>
                </span>
                <span className={styles.itemMeta}>
                  {examYearTrack(a)} · {a.exam_title}
                </span>
                <span className={styles.itemRow}>
                  <span className={styles.small}>
                    {a.submitted_at
                      ? `${formatUploadedAt(a.submitted_at)} 제출`
                      : `${formatUploadedAt(a.started_at)} 시작`}
                  </span>
                  <span className={styles.badges}>
                    <StatusBadge status={a.exam_data_status} />
                    <span className={styles.more}>
                      {action} <ChevronRight size={16} aria-hidden />
                    </span>
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className={styles.empty}>{empty}</p>
      )}
      {attempts && attempts.length > PREVIEW_COUNT && (
        <Button variant="soft" size="md" onClick={() => setAll((v) => !v)}>
          {all ? '접기' : `전체 보기 (${attempts.length}개)`}
        </Button>
      )}
    </section>
  )
}
