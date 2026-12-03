import { useCallback } from 'react'
import { ChevronRight } from 'lucide-react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import { Button } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { getSelection } from '../api'
import { StatusBadge, UniversityLogo } from '../components/parts'
import { universityMascot } from '../universityMascots'
import {
  departmentsForYear,
  examYearTrack,
  formatLimit,
  offeringFor,
  tracksFor,
  universityName,
  universityTrend,
} from '../view'
import styles from '../MockExam.module.css'
import ui from './ExamSelectPage.module.css'

/**
 * 실기고사 선택 (/mock-exams/universities/:universityId?year=&dept=&track=)
 * 위: 대학 고양이 말풍선 ('어느 학과로 볼까요?') + 합격작 경향 칩 (한 번만)
 * 학년도 토글 (기본: 최신) → 학과 칩. 응시할 수 있는 학과만 주황 칩 + [수시 ›]·[정시 ›],
 * 나머지는 옅은 회색 칩 (누를 수 없음). 통합 실기 대학은 학과 없이 전형 버튼만.
 * 전형을 누르면 실기 문제가 하나면 바로 상세로, 여럿일 때만 아래에서 문제를 고른다 (dept·track을 주소에).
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

  const yearParam = Number(params.get('year'))
  const year = selection.years.includes(yearParam) ? yearParam : (selection.years[0] ?? null)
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

  /** 전형 버튼: 대학·학년도·학과·전형이 정해지면 바로 실기 문제 상세로 */
  function chooseTrack(deptId, key) {
    const off = offeringFor(selection, deptId, year, key)
    if (!off) return
    if (off.exams.length === 1) {
      navigate(examPath(off.exams[0].id, deptId))
      return
    }
    set({ year, dept: deptId, track: key })
  }

  const openTracks = (deptId) => tracksFor(selection, deptId, year).filter((t) => t.available)

  return (
    <>
      <TopBar title="실기고사 선택" belowHeader />
      <main className={styles.body}>
        <Hero university={university} unified={unified} />

        {selection.years.length === 0 ? (
          <p className={styles.empty}>
            실기고사 데이터 준비 중이에요. 공식 모집요강을 확인한 뒤 추가될 예정이에요.
          </p>
        ) : (
          <>
            <div className={ui.row}>
              <h2 id="step-year" className={ui.label}>
                학년도
              </h2>
              <div className={ui.years} role="group" aria-labelledby="step-year">
                {selection.years.map((y) => (
                  <button
                    key={y}
                    type="button"
                    className={y === year ? ui.yearOn : ui.year}
                    aria-pressed={y === year}
                    aria-label={`${y}학년도`}
                    onClick={() => set({ year: y, dept: null, track: null })}
                  >
                    {y}
                  </button>
                ))}
              </div>
            </div>

            <section aria-labelledby="step-dept">
              <div className={ui.row}>
                <h2 id="step-dept" className={ui.label}>
                  {unified ? '전형' : '학과'}
                </h2>
                <span className={ui.hint}>
                  {unified ? '전형을 눌러 시작해요' : '주황색 학과를 눌러 시작해요'}
                </span>
              </div>
              {unified ? (
                <div className={ui.chips}>
                  {openTracks(null).map((t) => (
                    <button
                      key={t.key}
                      type="button"
                      className={`${ui.chip} ${ui.chipOn}`}
                      onClick={() => chooseTrack(null, t.key)}
                    >
                      {t.label}
                      <span className={ui.go}>
                        시작 <ChevronRight size={14} strokeWidth={2.6} aria-hidden />
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                <ul className={ui.chips} aria-label="학과 목록">
                  {departments.map((d) => {
                    const tracks = d.available ? openTracks(d.id) : []
                    if (!tracks.length) {
                      return (
                        <li key={d.id} className={ui.chip} aria-disabled="true">
                          {d.name}
                          <span className={ui.srOnly}> (준비 중)</span>
                        </li>
                      )
                    }
                    return (
                      <li
                        key={d.id}
                        className={`${ui.chip} ${ui.chipOn} ${department?.id === d.id ? ui.chipPicked : ''}`}
                      >
                        <span className={ui.deptName}>{d.name}</span>
                        {tracks.map((t) => (
                          <button
                            key={t.key}
                            type="button"
                            className={ui.go}
                            aria-label={`${d.name} ${t.label}`}
                            onClick={() => chooseTrack(d.id, t.key)}
                          >
                            {t.label} <ChevronRight size={14} strokeWidth={2.6} aria-hidden />
                          </button>
                        ))}
                      </li>
                    )
                  })}
                </ul>
              )}
            </section>

            {choosing && (
              <section className={styles.section} aria-labelledby="step-problem">
                <h2 id="step-problem" className={ui.label}>
                  실기 문제
                </h2>
                <ul className={ui.exams}>
                  {choosing.exams.map((e) => (
                    <li key={e.id}>
                      <Link to={examPath(e.id, department?.id)} className={ui.exam}>
                        <span className={ui.examText}>
                          <span className={ui.examTitle}>{e.title}</span>
                          <span className={ui.examMeta}>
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
                        </span>
                        <StatusBadge status={e.data_status} />
                        <ChevronRight size={18} className={ui.examArrow} aria-hidden />
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </main>
    </>
  )
}

/** 대학 고양이 + 말풍선 (경향 칩은 여기 한 번만). 고양이가 없는 대학은 로고 + 말풍선 */
function Hero({ university, unified }) {
  const mascot = universityMascot(university)
  const trend = universityTrend(university)
  const short = university.name.replace(/학교$/, '')
  return (
    <div className={ui.hero}>
      {mascot ? (
        <img className={ui.cat} src={mascot.src} alt="" />
      ) : (
        <span className={ui.logoWrap}>
          <UniversityLogo university={university} size={64} />
        </span>
      )}
      <div className={ui.bubble}>
        <p className={ui.ask}>
          {universityName({ ...university, name: short })}, 어느 {unified ? '전형' : '학과'}로
          볼까요?
        </p>
        {trend.tags?.length > 0 && (
          <span className={ui.tags}>
            {trend.tags.map((t) => (
              <span key={t} className={ui.tag} style={mascot ? { '--ink': mascot.ink } : null}>
                {t}
              </span>
            ))}
            {trend.is_demo && <span className={ui.demo}>시연용 예시</span>}
          </span>
        )}
        {trend.basis && !trend.is_demo && <span className={ui.basis}>{trend.basis} 기준</span>}
        <StatusBadge status={university.data_status} />
      </div>
    </div>
  )
}
