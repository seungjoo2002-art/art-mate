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
 * 실기고사 선택 (/mock-exams/universities/:universityId?year=&dept=&track=) — 1. 학년도
 * 2. 학과 및 전형 선택 (학과 카드 안 수시·정시 버튼). 학과는 각각 독립 선택지이고, 공통 실기를 보는
 * 학과는 백엔드가 같은 실기고사로 연결한다. 전형 버튼을 누르면 대학·학년도·학과·전형이 정해져
 * 실기 문제가 하나면 바로 상세로 가고, 여럿일 때만 3. 실기 문제를 고른다 (dept·track을 주소에 남김).
 * 통합 실기 대학은 학과 없이 전형 버튼만 보인다.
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
  const track = params.get('track')
  // 같은 학년도·학과·전형에 실기 문제가 여럿일 때만 문제를 고르게 한다
  const offering =
    year != null && track && (unified || department)
      ? offeringFor(selection, department?.id, year, track)
      : null
  const choosing = offering && offering.exams.length > 1 ? offering : null

  const set = (patch) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v == null) next.delete(k)
      else next.set(k, String(v))
    }
    setParams(next, { replace: true })
  }

  const examPath = (examId, deptId) =>
    `/mock-exams/exams/${examId}${deptId ? `?department=${deptId}` : ''}`

  /** 학과 카드의 수시·정시 버튼: 대학·학년도·학과·전형이 정해지면 바로 실기 문제 상세로 */
  function chooseTrack(deptId, key) {
    const off = offeringFor(selection, deptId, year, key)
    if (!off) return
    if (off.exams.length === 1) {
      navigate(examPath(off.exams[0].id, deptId))
      return
    }
    set({ dept: deptId, track: key })
  }

  const trackCard = (deptId) => (
    <TrackButtons
      tracks={tracksFor(selection, deptId, year)}
      onChoose={(key) => chooseTrack(deptId, key)}
    />
  )

  return (
    <>
      <TopBar title="실기고사 선택" belowHeader />
      <main className={styles.body}>
        <Card className={styles.section}>
          <span className={styles.uniHead}>
            <UniversityLogo university={university} />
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

            {year != null && (
              <section className={styles.section} aria-labelledby="step-dept">
                <h2 id="step-dept" className={styles.stepLabel}>
                  2. {unified ? '전형 선택' : '학과 및 전형 선택'}
                </h2>
                {unified ? (
                  <div className={styles.deptCard}>{trackCard(null)}</div>
                ) : (
                  <ul className={styles.list} aria-label="학과 목록">
                    {departments.map((d) => (
                      <li
                        key={d.id}
                        className={`${styles.deptCard} ${d.available ? '' : styles.deptCardOff}`}
                        aria-disabled={!d.available || undefined}
                      >
                        <span className={styles.itemRow}>
                          <span className={styles.itemTitle}>{d.name}</span>
                          {!d.available && (
                            <span className={styles.status}>실기고사 데이터 준비 중</span>
                          )}
                        </span>
                        {d.available && (
                          <>
                            <TrendText trend={d.trend} note={TREND_PREPARING} tagsOnly />
                            {trackCard(d.id)}
                          </>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            )}

            {choosing && (
              <section className={styles.section} aria-labelledby="step-problem">
                <h2 id="step-problem" className={styles.stepLabel}>
                  3. 실기 문제
                </h2>
                <ul className={styles.list}>
                  {choosing.exams.map((e) => (
                    <li key={e.id}>
                      <Link to={examPath(e.id, department?.id)} className={styles.item}>
                        <span className={styles.itemRow}>
                          <span className={styles.itemTitle}>{e.title}</span>
                          <ChevronRight size={18} aria-hidden />
                        </span>
                        <span className={styles.itemMeta}>
                          {[
                            examYearTrack(e),
                            e.practical_type_label,
                            e.time_limit_minutes
                              ? `제한 ${formatLimit(e.time_limit_minutes)}`
                              : null,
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

/** 학과 카드 안 [수시 >] [정시 · 준비 중]. 데이터가 없는 전형은 비활성(눌러도 이동하지 않음) */
function TrackButtons({ tracks, onChoose }) {
  return (
    <div className={styles.trackButtons} role="group" aria-label="전형 선택">
      {tracks.map((t) => (
        <button
          key={t.key}
          type="button"
          className={styles.trackButton}
          disabled={!t.available}
          onClick={() => t.available && onChoose(t.key)}
        >
          {t.available ? (
            <>
              {t.label}
              <ChevronRight size={18} aria-hidden />
            </>
          ) : (
            `${t.label} · 준비 중`
          )}
        </button>
      ))}
    </div>
  )
}
