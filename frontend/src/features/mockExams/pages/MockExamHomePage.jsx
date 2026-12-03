import { useCallback, useState } from 'react'
import { ArrowRight, ChevronRight, Search } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import mascotExamDay from '../../../assets/mascot/mascot-examday.webp'
import TopBar from '../../../components/layout/TopBar'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { listAttempts } from '../api'
import { UniversityLogo } from '../components/parts'
import { examYearTrack } from '../view'
import styles from './MockExamHomePage.module.css'

/**
 * 실기 모의고사 메인 (/mock-exams) — 수험표 콘셉트.
 * 위: 고양이 + 대학 찾기(빈 칸으로 넘기면 전체 대학)
 * 아래: 내가 본 시험 영수증 (진행 중은 맨 위 '이어서')
 */
export default function MockExamHomePage() {
  const load = useCallback(() => listAttempts(), [])
  const { data, error, reload } = useAsync(load)
  const inProgress = data?.filter((a) => a.status === 'IN_PROGRESS') ?? []
  const submitted = data?.filter((a) => a.status === 'SUBMITTED') ?? []

  return (
    <>
      <TopBar title="실기 모의고사" belowHeader />
      <main className={styles.body}>
        <StartCard />

        {error ? (
          <p className={styles.error} role="alert">
            {toErrorMessage(error)}{' '}
            <button type="button" className={styles.retry} onClick={reload}>
              다시 시도
            </button>
          </p>
        ) : !data ? (
          <p className={styles.muted} aria-busy="true">
            불러오는 중…
          </p>
        ) : (
          <>
            {/* 진행 중은 영수증 맨 위에 '이어서', 그 아래 제출한 시험 */}
            <History attempts={[...inProgress, ...submitted]} />
          </>
        )}
      </main>
    </>
  )
}

/** 고양이 + 대학 찾기. 대학명을 넣으면 검색 결과로, 비워 두면 전체 대학 목록으로 */
function StartCard() {
  const navigate = useNavigate()
  const [q, setQ] = useState('')

  function start(e) {
    e.preventDefault()
    const query = q.trim()
    navigate(`/mock-exams/universities${query ? `?q=${encodeURIComponent(query)}` : ''}`)
  }

  return (
    <section className={styles.start} aria-labelledby="mock-start">
      <div className={styles.startHead}>
        <div className={styles.startText}>
          <p className={styles.eyebrow}>실기 모의고사</p>
          <h2 id="mock-start" className={styles.startTitle}>
            오늘은 어느 대학
            <br />
            실기 볼까요?
          </h2>
          <p className={styles.startSub}>기출 문제로 시간을 재며 그리고, 합격작과 비교해요.</p>
        </div>
        <img className={styles.cat} src={mascotExamDay} alt="" />
      </div>
      <form className={styles.search} role="search" onSubmit={start}>
        <Search size={20} className={styles.searchIcon} aria-hidden />
        <input
          className={styles.searchInput}
          aria-label="대학명 검색"
          placeholder="대학 찾기 (예: 건국대학교)"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          enterKeyHint="search"
        />
        <button type="submit" className={styles.searchGo} aria-label="대학 고르러 가기">
          <ArrowRight size={20} strokeWidth={2.4} aria-hidden />
        </button>
      </form>
      <Link to="/mock-exams/universities" className={styles.allLink}>
        전체 대학 보기 <ChevronRight size={16} aria-hidden />
      </Link>
    </section>
  )
}

const PREVIEW_COUNT = 5

/** 제출일 "12.04" */
const dotDate = (iso) => {
  if (!iso) return ''
  const d = new Date(iso)
  return `${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}`
}

/**
 * 내가 본 시험: 영수증 한 장 ('응시 기록' · 줄마다 로고 · 대학/학과 · 학년도 · 제출일, 아래 톱니).
 * 진행 중인 시험은 맨 위 줄에 '이어서 ›' (누르면 응시 화면으로)
 */
function History({ attempts }) {
  const [all, setAll] = useState(false)
  const shown = all ? attempts : attempts.slice(0, PREVIEW_COUNT)
  return (
    <section className={styles.section} aria-labelledby="mock-history">
      <h2 id="mock-history" className={styles.heading}>
        내가 본 시험
      </h2>
      <div className={styles.receipt}>
        <p className={styles.receiptTitle} aria-hidden>
          응 시 기 록
        </p>
        {attempts.length === 0 ? (
          <p className={styles.receiptEmpty}>아직 본 시험이 없어요.</p>
        ) : (
          <ul className={styles.receiptList}>
            {shown.map((a) => {
              const going = a.status === 'IN_PROGRESS'
              return (
                <li key={a.id}>
                  <Link
                    to={`/mock-exams/attempts/${a.id}${going ? '' : '/result'}`}
                    className={styles.receiptRow}
                  >
                    <span className={styles.receiptLogo}>
                      <UniversityLogo university={a.university} size={30} />
                    </span>
                    <span className={styles.historyText}>
                      <span className={styles.historyTitle}>
                        {a.university.name.replace(/학교$/, '')} ·{' '}
                        {(a.department_name ?? a.unit_name).replace(/학과$/, '')}
                      </span>
                      <span className={styles.historyMeta}>{examYearTrack(a)}</span>
                    </span>
                    {going ? (
                      <span className={styles.receiptGo}>
                        이어서 <ChevronRight size={14} strokeWidth={2.6} aria-hidden />
                      </span>
                    ) : (
                      <span className={styles.receiptDate}>{dotDate(a.submitted_at)} 제출</span>
                    )}
                  </Link>
                </li>
              )
            })}
          </ul>
        )}
        {attempts.length > PREVIEW_COUNT && (
          <button type="button" className={styles.showAll} onClick={() => setAll((v) => !v)}>
            {all ? '접기' : `전체 보기 (${attempts.length}개)`}
          </button>
        )}
      </div>
    </section>
  )
}
