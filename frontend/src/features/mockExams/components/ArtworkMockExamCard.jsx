import { useCallback } from 'react'
import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAsync } from '../../../hooks/useAsync'
import { getArtworkMockExam } from '../api'
import { examYearTrack, universityName } from '../view'
import styles from '../MockExam.module.css'

const STATUS_TEXT = {
  READY: '합격작 비교 분석 결과가 있어요',
  QUEUED: '합격작 비교 분석 중이에요',
  RUNNING: '합격작 비교 분석 중이에요',
  NOT_REQUESTED: '합격작 비교 분석을 받을 수 있어요',
  CONSENT_REQUIRED: '합격작 비교 분석을 받을 수 있어요',
  FAILED: '합격작 비교 분석을 다시 요청할 수 있어요',
  STALE: '완성작이 바뀌어 다시 분석할 수 있어요',
}

async function loadLinked(artworkId) {
  try {
    return await getArtworkMockExam(artworkId)
  } catch (err) {
    if (err?.status === 404) return null // 실기 모의고사 응시로 만든 작품이 아님
    throw err
  }
}

/**
 * 아카이브 작품 상세: 실기 모의고사로 만든 작품이면 응시 정보와 합격작 비교 분석 결과로 연결 (v1.5).
 * 모의고사 작품이 아니면 children(기존 실기시험 모드 버튼 등)만 그린다. chip이면 작은 알약 한 줄.
 */
export default function ArtworkMockExamCard({ artworkId, children, chip = false }) {
  const load = useCallback(() => loadLinked(artworkId), [artworkId])
  const { data, error, loading } = useAsync(load)
  if (loading) return null
  if (error || data == null) return children ?? null // 기존 실기시험 모드 버튼 등
  const { attempt, comparison } = data
  const submitted = attempt.status === 'SUBMITTED'
  const to = `/mock-exams/attempts/${attempt.id}${submitted ? '/result' : ''}`
  // chip: 작품 상세 정보 카드 맨 위 작은 알약 한 줄 (실기 모의고사 · 대학 학과 · 학년도 전형 ›)
  if (chip) {
    return (
      <Link to={to} className={styles.examChip}>
        <span className={styles.examChipText}>
          {[
            '실기 모의고사',
            universityName(attempt.university).replace(/학교/, ''),
            attempt.department_name,
            examYearTrack(attempt),
          ]
            .filter(Boolean)
            .join(' · ')}
        </span>
        <ChevronRight size={14} strokeWidth={2.6} aria-hidden />
      </Link>
    )
  }
  return (
    <Link to={to} className={styles.item}>
      <span className={styles.itemRow}>
        <span className={styles.itemTitle}>실기 모의고사</span>
        <ChevronRight size={18} aria-hidden />
      </span>
      <span className={styles.itemMeta}>
        {[universityName(attempt.university), attempt.department_name, examYearTrack(attempt)]
          .filter(Boolean)
          .join(' · ')}
      </span>
      <span className={styles.small}>
        {submitted ? (STATUS_TEXT[comparison.status] ?? '제출 완료') : '진행 중 · 이어서 하기'}
      </span>
    </Link>
  )
}
