import { useCallback } from 'react'
import { ChevronRight } from 'lucide-react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import { Button, Card, Chip } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { getSelection } from '../api'
import { StatusBadge, TrendText, UniversityLogo, UniversityTrend } from '../components/parts'
import {
  TREND_PREPARING,
  departmentsForYear,
  examYearTrack,
  formatLimit,
  offeringFor,
  tracksFor,
  universityName,
} from '../view'
import styles from '../MockExam.module.css'

/**
 * 실기고사 선택 (/mock-exams/universities/:universityId?year=&dept=&track=) — v1.5 순서:
 * 학년도 → 학과 → 수시·정시 → 실기 문제. 학과는 각각 독립 선택지이고, 공통 실기를 보는 학과는
 * 백엔드가 같은 실기고사로 연결한다. 실기 문제가 하나뿐이면 전형을 고르는 즉시 문제 상세로 간다.
 * 통합 실기 대학은 학과 단계를 건너뛴다. 선택은 주소에 남아 뒤로 가기·새로고침에도 유지된다.
 */
export default function ExamSelectPage() {
  const { universityId } = useParams()
  const load = useCallback(() => getSelection(universityId), [universityId])
  const { data: selection, error, reload } = useAsync(load)

  if (error) {
    return (
      <FullScreenStatus title="대학 정보를 불러오지 못했어요" description={toErrorMessage(error)}>
        <Button onClick={reload}>다시 시도</Button>
      </FullScreenStatus>
    )
  }
  if (!selection) return <FullScreenStatus />
  return <ExamSelect selection={selection} />
}

function ExamSelect({ selection }) {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const university = selection.university
  const unified = university.selection === 'UNIFIED'

  const year = selection.years.includes(Number(params.get('year')))
    ? Number(params.get('year'))
    : null
  const departments = departmentsForYear(selection, year)
  const deptParam = params.get('dept')
  const department = unified
    ? null
    : (departments.find((d) => d.id === deptParam && d.available) ?? null)
  const ready = year != null && (unified || department != null)
  const tracks = ready ? tracksFor(selection, department?.id, year) : []
  const track = tracks.find((t) => t.key === params.get('track') && t.available)?.key ?? null
  const offering = track ? offeringFor(selection, department?.id, year, track) : null

  const set = (patch) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v == null) next.delete(k)
      else next.set(k, String(v))
    }
    setParams(next, { replace: true })
  }

  const examPath = (examId) =>
    `/mock-exams/exams/${examId}${department ? `?department=${department.id}` : ''}`

  function chooseTrack(key) {
    set({ track: key })
    const off = offeringFor(selection, department?.id, year, key)
    // 실기 문제가 하나뿐이면 불필요한 선택 단계를 건너뛴다 (뒤로 오면 목록이 보임)
    if (off?.exams.length === 1) navigate(examPath(off.exams[0].id))
  }

  const n = (i) => (unified ? i - 1 : i)

  return (
    <>
      <TopBar title="실기고사 선택" belowHeader />
      <main className={styles.body}>
        <Card className={styles.section}>
          <span className={styles.uniHead}>
            <UniversityLogo university={university} size={40} />
            <span className={styles.uniName}>{universityName(university)}</span>
            <StatusBadge status={university.data_status} />
          </span>
          <UniversityTrend card={university} showBasis />
        </Card>

        {selection.years.length === 0 ? (
          <p className={styles.empty}>
            실기고사 데이터 준비 중이에요. 공식 모집요강을 확인한 뒤 추가될 예정이에요.
          </p>
        ) : (
          <div className={styles.steps}>
            <section className={styles.section} aria-labelledby="step-year">
              <h2 id="step-year" className={styles.stepLabel}>
                1. 학년도
              </h2>
              <div className={styles.chips} role="group" aria-labelledby="step-year">
                {selection.years.map((y) => (
                  <Chip
                    key={y}
                    selected={y === year}
                    onClick={() => set({ year: y, dept: null, track: null })}
                  >
                    {y}학년도
                  </Chip>
                ))}
              </div>
            </section>

            {year != null && !unified && (
              <section className={styles.section} aria-labelledby="step-dept">
                <h2 id="step-dept" className={styles.stepLabel}>
                  2. 학과
                </h2>
                <ul className={styles.list} aria-label="학과 목록">
                  {departments.map((d) => (
                    <li key={d.id}>
                      <button
                        type="button"
                        className={`${styles.item} ${d.id === department?.id ? styles.selected : ''}`}
                        aria-pressed={d.id === department?.id}
                        aria-disabled={!d.available}
                        disabled={!d.available}
                        onClick={() => set({ dept: d.id, track: null })}
                      >
                        <span className={styles.itemRow}>
                          <span className={styles.itemTitle}>{d.name}</span>
                          {!d.available && (
                            <span className={styles.status}>실기고사 데이터 준비 중</span>
                          )}
                        </span>
                        {d.available && <TrendText trend={d.trend} note={TREND_PREPARING} />}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {ready && (
              <section className={styles.section} aria-labelledby="step-track">
                <h2 id="step-track" className={styles.stepLabel}>
                  {n(3)}. 수시 · 정시
                </h2>
                <div className={styles.chips} role="group" aria-labelledby="step-track">
                  {tracks.map((t) => (
                    <Chip
                      key={t.key}
                      selected={t.key === track}
                      disabled={!t.available}
                      onClick={() => chooseTrack(t.key)}
                    >
                      {t.available ? t.label : `${t.label} · 준비 중`}
                    </Chip>
                  ))}
                </div>
              </section>
            )}

            {offering && (
              <section className={styles.section} aria-labelledby="step-problem">
                <h2 id="step-problem" className={styles.stepLabel}>
                  {n(4)}. 실기 문제
                </h2>
                {offering.demo_mapping && (
                  <p className={styles.small}>
                    이 학과와 실기고사의 연결은 기능 시연을 위한 임시 연결이에요.
                  </p>
                )}
                <ul className={styles.list}>
                  {offering.exams.map((e) => (
                    <li key={e.id}>
                      <Link to={examPath(e.id)} className={styles.item}>
                        <span className={styles.itemRow}>
                          <span className={styles.itemTitle}>{e.title}</span>
                          <ChevronRight size={18} aria-hidden />
                        </span>
                        <span className={styles.itemMeta}>
                          {[
                            examYearTrack(e),
                            e.practical_type_label,
                            e.time_limit_minutes ? `제한 ${formatLimit(e.time_limit_minutes)}` : null,
                          ]
                            .filter(Boolean)
                            .join(' · ')}
                        </span>
                        <span className={styles.badges}>
                          <span className={styles.status}>
                            {e.has_accepted_works ? '합격작 비교 가능' : '합격작 데이터 준비 중'}
                          </span>
                          <StatusBadge status={e.data_status} />
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </div>
        )}
      </main>
    </>
  )
}
