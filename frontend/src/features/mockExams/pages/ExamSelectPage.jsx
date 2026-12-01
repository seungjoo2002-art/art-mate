import { useCallback } from 'react'
import { ChevronRight } from 'lucide-react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import { Button, Card, Chip } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { getUniversity, listUnitExams } from '../api'
import { StatusBadge, TrendText, UniversityLogo, UniversityTrend } from '../components/parts'
import {
  TREND_PREPARING,
  UNIT_KIND_LABELS,
  examTracks,
  examYears,
  examsFor,
  formatLimit,
  resolveChoice,
  universityName,
} from '../view'
import styles from '../MockExam.module.css'

/**
 * 실기고사 선택 (/mock-exams/universities/:universityId?unit=&year=&track=)
 * 학과·실기 그룹 → 학년도 → 수시·정시 → 실기 문제. 통합 실기 대학은 학과 단계를 건너뛰고,
 * 선택지가 하나뿐인 단계는 자동으로 고른다. 선택은 주소에 남아 뒤로 가기·새로고침에도 유지
 */
export default function ExamSelectPage() {
  const { universityId } = useParams()
  const load = useCallback(() => getUniversity(universityId), [universityId])
  const { data: university, error, reload } = useAsync(load)

  if (error) {
    return (
      <FullScreenStatus title="대학 정보를 불러오지 못했어요" description={toErrorMessage(error)}>
        <Button onClick={reload}>다시 시도</Button>
      </FullScreenStatus>
    )
  }
  if (!university) return <FullScreenStatus />
  return <ExamSelect university={university} />
}

function ExamSelect({ university }) {
  const [params, setParams] = useSearchParams()
  const units = university.units
  // 통합 실기(단위 1개)나 단위가 하나뿐이면 자동 선택
  const unitId = resolveChoice(
    params.get('unit'),
    units.map((u) => u.id),
  )
  const unit = units.find((u) => u.id === unitId) ?? null

  const set = (patch) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v == null) next.delete(k)
      else next.set(k, String(v))
    }
    setParams(next, { replace: true })
  }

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
          <UniversityTrend card={university} />
        </Card>

        {units.length === 0 ? (
          <p className={styles.empty}>
            아직 등록된 실기고사가 없어요. 공식 모집요강을 확인한 뒤 추가될 예정이에요.
          </p>
        ) : (
          <div className={styles.steps}>
            {university.selection !== 'UNIFIED' && (
              <section className={styles.section} aria-labelledby="step-unit">
                <h2 id="step-unit" className={styles.stepLabel}>
                  1. 학과 또는 실기 그룹
                </h2>
                <ul className={styles.list}>
                  {units.map((u) => (
                    <li key={u.id}>
                      <button
                        type="button"
                        className={`${styles.item} ${u.id === unitId ? styles.selected : ''}`}
                        aria-pressed={u.id === unitId}
                        onClick={() => set({ unit: u.id, year: null, track: null })}
                      >
                        <span className={styles.itemRow}>
                          <span className={styles.itemTitle}>{u.name}</span>
                          <StatusBadge status={u.data_status} />
                        </span>
                        <span className={styles.itemMeta}>
                          {UNIT_KIND_LABELS[u.kind]}
                          {u.departments.length > 0 && ` · ${u.departments.join(', ')}`}
                        </span>
                        <TrendText trend={u.trend} note={TREND_PREPARING} />
                        {u.exam_count === 0 && (
                          <span className={styles.small}>실기고사 데이터 준비 중</span>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {unit && (
              <UnitExams
                key={unit.id}
                unit={unit}
                numbered={university.selection !== 'UNIFIED'}
                params={params}
                set={set}
              />
            )}
          </div>
        )}
      </main>
    </>
  )
}

function UnitExams({ unit, numbered, params, set }) {
  const load = useCallback(() => listUnitExams(unit.id), [unit.id])
  const { data: exams, error, reload } = useAsync(load)
  const n = (i) => (numbered ? i + 1 : i)

  if (error) {
    return (
      <div className={styles.section} role="alert">
        <p className={styles.error}>{toErrorMessage(error)}</p>
        <Button variant="soft" onClick={reload}>
          다시 시도
        </Button>
      </div>
    )
  }
  if (!exams) return <p className={styles.small}>불러오는 중…</p>
  if (!exams.length) return <p className={styles.empty}>이 단위의 실기고사가 아직 없어요.</p>

  const years = examYears(exams)
  const year = resolveChoice(Number(params.get('year')) || null, years)
  const tracks = year ? examTracks(exams, year) : []
  const track = resolveChoice(
    params.get('track'),
    tracks.map((t) => t.key),
  )
  const problems = year && track ? examsFor(exams, year, track) : []

  return (
    <>
      <section className={styles.section} aria-labelledby="step-year">
        <h2 id="step-year" className={styles.stepLabel}>
          {n(1)}. 학년도
        </h2>
        <div className={styles.chips} role="group" aria-labelledby="step-year">
          {years.map((y) => (
            <Chip key={y} selected={y === year} onClick={() => set({ year: y, track: null })}>
              {y}학년도
            </Chip>
          ))}
        </div>
      </section>

      {year && (
        <section className={styles.section} aria-labelledby="step-track">
          <h2 id="step-track" className={styles.stepLabel}>
            {n(2)}. 수시 · 정시
          </h2>
          <div className={styles.chips} role="group" aria-labelledby="step-track">
            {tracks.map((t) => (
              <Chip key={t.key} selected={t.key === track} onClick={() => set({ track: t.key })}>
                {t.label}
              </Chip>
            ))}
          </div>
        </section>
      )}

      {track && (
        <section className={styles.section} aria-labelledby="step-problem">
          <h2 id="step-problem" className={styles.stepLabel}>
            {n(3)}. 실기 문제
          </h2>
          <ul className={styles.list}>
            {problems.map((e) => (
              <li key={e.id}>
                <Link to={`/mock-exams/exams/${e.id}`} className={styles.item}>
                  {e.problem_image_url && (
                    <img
                      src={e.problem_image_url}
                      alt=""
                      className={styles.finalImage}
                      style={{ maxHeight: 160 }}
                      loading="lazy"
                    />
                  )}
                  <span className={styles.itemRow}>
                    <span className={styles.itemTitle}>{e.title}</span>
                    <ChevronRight size={18} aria-hidden />
                  </span>
                  <span className={styles.itemMeta}>
                    {[
                      `${e.admission_year}학년도 ${e.track_label}`,
                      e.practical_type_label,
                      e.time_limit_minutes && `제한 ${formatLimit(e.time_limit_minutes)}`,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </span>
                  {e.topic && <span className={styles.muted}>주제: {e.topic}</span>}
                  {e.materials_text && (
                    <span className={styles.muted}>제시 소재: {e.materials_text}</span>
                  )}
                  <span className={styles.badges}>
                    <span className={styles.status}>
                      {e.has_accepted_works ? '합격작 데이터 확보' : '합격작 데이터 준비 중'}
                    </span>
                    <StatusBadge status={e.data_status} />
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
