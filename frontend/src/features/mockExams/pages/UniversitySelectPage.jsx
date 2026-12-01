import { useCallback, useEffect, useState } from 'react'
import { ChevronRight, Search } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import TopBar from '../../../components/layout/TopBar'
import { Button, Input } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { listUniversities } from '../api'
import { StatusBadge, UniversityLogo, UniversityTrend } from '../components/parts'
import { universityName } from '../view'
import styles from '../MockExam.module.css'

const SEARCH_DELAY_MS = 250

/** 대학 선택 (/mock-exams/universities?q=): 로고 · 대학명 · 합격작 경향 · 데이터 상태 */
export default function UniversitySelectPage() {
  const [params, setParams] = useSearchParams()
  const [q, setQ] = useState(params.get('q') ?? '')
  const [query, setQuery] = useState(q)

  // 입력이 멈추면 검색 (주소에도 남겨 뒤로 가기 때 유지)
  useEffect(() => {
    const id = setTimeout(() => {
      setQuery(q)
      setParams(q.trim() ? { q: q.trim() } : {}, { replace: true })
    }, SEARCH_DELAY_MS)
    return () => clearTimeout(id)
  }, [q, setParams])

  const load = useCallback(() => listUniversities(query), [query])
  const { data, error, reload } = useAsync(load)

  return (
    <>
      <TopBar title="대학 선택" belowHeader />
      <main className={styles.body}>
        <form role="search" onSubmit={(e) => e.preventDefault()}>
          <Input
            icon={Search}
            aria-label="대학명 검색"
            placeholder="대학명으로 찾기"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            enterKeyHint="search"
          />
        </form>

        {error ? (
          <div className={styles.section} role="alert">
            <p className={styles.error}>{toErrorMessage(error)}</p>
            <Button variant="soft" onClick={reload}>
              다시 시도
            </Button>
          </div>
        ) : !data ? (
          <p className={styles.small} aria-busy="true">
            불러오는 중…
          </p>
        ) : data.length === 0 ? (
          <p className={styles.empty}>
            {query.trim() ? `'${query.trim()}'에 맞는 대학이 없어요.` : '등록된 대학이 없어요.'}
          </p>
        ) : (
          <ul className={styles.list} aria-label="대학 목록">
            {data.map((u) => (
              <li key={u.id}>
                <Link to={`/mock-exams/universities/${u.id}`} className={styles.item}>
                  <span className={styles.itemRow}>
                    <span className={styles.uniHead}>
                      <UniversityLogo university={u} />
                      <span className={styles.uniName}>{universityName(u)}</span>
                    </span>
                    <ChevronRight size={18} aria-hidden />
                  </span>
                  <UniversityTrend card={u} />
                  <span className={styles.badges}>
                    {u.exam_data === 'AVAILABLE' ? (
                      <span className={`${styles.status} ${styles.ready}`}>실기고사 응시 가능</span>
                    ) : (
                      <span className={styles.status}>실기고사 준비 중</span>
                    )}
                    {u.selection === 'UNIFIED' && <span className={styles.status}>통합 실기</span>}
                    {/* 공식 확인 전(UNVERIFIED)은 목록 하단 안내 한 줄로 대신하고, 시연용만 카드마다 표시 */}
                    {u.data_status === 'DEMO' && <StatusBadge status={u.data_status} />}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
        <p className={styles.small}>
          대학 목록과 실기 정보는 공식 모집요강으로 확인하는 중이며, 확인된 대학부터 순차적으로
          추가돼요. 합격작 경향은 실제 합격작 분석 결과이며 대학의 공식 평가 기준이 아니에요.
        </p>
      </main>
    </>
  )
}
