import { useCallback, useEffect, useState } from 'react'
import { ChevronRight, Search } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import mascotMockExam from '../../../assets/mascot/mascot-mockexam.webp'
import TopBar from '../../../components/layout/TopBar'
import { Button, Input } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { listUniversities } from '../api'
import { StatusBadge, UniversityLogo } from '../components/parts'
import { canEnterUniversity, universityName, universityTrend } from '../view'
import styles from '../MockExam.module.css'
import ui from './UniversitySelectPage.module.css'

const SEARCH_DELAY_MS = 250

/**
 * 대학 선택 (/mock-exams/universities?q=): 고양이 말풍선 · 검색 · 대학 로고 타일 3열.
 * 모든 대학이 같은 크기 타일. 응시할 수 있는 대학만 주황(누르면 시작), 특징(합격작 경향)은 칩 1개 + N.
 */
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
        <div className={ui.hero}>
          <img className={ui.cat} src={mascotMockExam} alt="" />
          <p className={ui.bubble}>
            어느 대학 실기
            <br />
            볼까요?
          </p>
        </div>
        <form role="search" onSubmit={(e) => e.preventDefault()}>
          <Input
            className={ui.search}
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
          <section aria-labelledby="uni-title">
            <div className={ui.row}>
              <h2 id="uni-title" className={ui.label}>
                대학
              </h2>
              <span className={ui.hint}>주황색 대학을 눌러 시작해요</span>
            </div>
            <ul className={ui.tiles} aria-label="대학 목록">
              {data.map((u) => (
                <li key={u.id}>
                  <UniversityTile university={u} />
                </li>
              ))}
            </ul>
          </section>
        )}
        <Notice />
      </main>
    </>
  )
}

/**
 * 대학 타일 (모두 같은 크기): 동그란 로고 · 짧은 이름 · 특징 칩 1개(+N).
 * 응시할 수 있는 대학만 주황 (타일을 누르면 시작), 나머지는 옅게 (이동하지 않음).
 */
function UniversityTile({ university: u }) {
  const ready = canEnterUniversity(u)
  const name = universityName({ ...u, name: u.name.replace(/학교$/, '') })
  // 대학 특징: 합격작 경향 태그 (시연용 예시는 표시하지 않음)
  const trend = universityTrend(u)
  const tags = trend.is_demo ? [] : (trend.tags ?? [])
  const body = (
    <>
      <span className={ui.logo}>
        <UniversityLogo university={u} size={70} />
      </span>
      <span className={ui.name}>{name}</span>
      {tags.length > 0 && (
        <span className={ui.tag} title={tags.join(' · ')}>
          {tags[0]}
          {tags.length > 1 && <span className={ui.more}> +{tags.length - 1}</span>}
          <span className={ui.srOnly}>{`합격작 경향: ${tags.join(', ')}`}</span>
        </span>
      )}
      {ready && u.data_status === 'DEMO' && <StatusBadge status={u.data_status} />}
    </>
  )
  if (!ready) {
    return (
      <div className={ui.tile} aria-disabled="true" title={universityName(u)}>
        {body}
        <span className={ui.srOnly}> (준비 중)</span>
      </div>
    )
  }
  return (
    <Link
      to={`/mock-exams/universities/${u.id}`}
      className={`${ui.tile} ${ui.ready}`}
      aria-label={`${universityName(u)} 실기고사 고르기`}
    >
      {body}
    </Link>
  )
}

/** 고지 한 줄 + '안내'로 전체 문구 펼치기 */
function Notice() {
  const [open, setOpen] = useState(false)
  return (
    <div className={ui.notice}>
      <p className={ui.noticeRow}>
        <span>공식 모집요강으로 확인된 대학부터 순서대로 추가돼요.</span>
        <button
          type="button"
          className={ui.noticeToggle}
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? '접기' : '안내'}
          <ChevronRight size={14} className={open ? ui.up : undefined} aria-hidden />
        </button>
      </p>
      {open && (
        <p className={ui.noticeMore}>
          경향 문구는 합격작 분석 결과(근거 표시) 또는 &apos;시연용 예시&apos;이며, 대학의 공식 평가
          기준이 아니에요. 대학명·로고는 대학을 알아보기 쉽게 표시한 것이며, ART MATE는 각 대학과
          제휴하거나 인증받은 서비스가 아니에요.
        </p>
      )}
    </div>
  )
}
