import { useCallback } from 'react'
import { ChevronRight } from 'lucide-react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import MascotCheer from '../../../components/mascot/MascotCheer'
import { Button } from '../../../components/ui'
import { getArtwork } from '../../artworks/api'
import ArtworkPhoto from '../../artworks/components/ArtworkPhoto'
import { formatDurationSeconds } from '../../artworks/exam'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { getAttempt } from '../api'
import ComparisonPanel from '../components/ComparisonPanel'
import { examYearTrack, formatLimit, stagePhotos } from '../view'
import styles from '../MockExam.module.css'
import ui from './AttemptResultPage.module.css'

async function loadResult(attemptId) {
  const attempt = await getAttempt(attemptId)
  const artwork = await getArtwork(attempt.artwork_id)
  return { attempt, artwork }
}

/**
 * 제출 완료 (/mock-exams/attempts/:attemptId/result).
 * 고양이 한마디 · '제출' 도장 찍힌 완성작 · 걸린 시간/제한/사진 3칸 · 합격작 비교(1→2→3 단계, 점수 없음)
 */
export default function AttemptResultPage() {
  const { attemptId } = useParams()
  const navigate = useNavigate()
  const load = useCallback(() => loadResult(attemptId), [attemptId])
  const { data, error, reload } = useAsync(load)

  if (error) {
    return (
      <FullScreenStatus title="기록을 불러오지 못했어요" description={toErrorMessage(error)}>
        <Button onClick={reload}>다시 시도</Button>
      </FullScreenStatus>
    )
  }
  if (!data) return <FullScreenStatus />
  const { attempt, artwork } = data
  if (attempt.status !== 'SUBMITTED') {
    return <Navigate to={`/mock-exams/attempts/${attemptId}`} replace />
  }
  const final = artwork.photos.find((p) => p.id === attempt.final_photo_id)
  const photoCount = artwork.stage_plan
    .filter((s) => !s.archived)
    .reduce((n, s) => n + stagePhotos(artwork.photos, s.id).length, 0)
  const universityShort = attempt.university.name.replace(/학교$/, '')
  // 데이터 상태는 따로 배지로 두지 않고 대학·전형 줄 끝에 짧게
  const dataNote = { UNVERIFIED: '공식 확인 전 문제', DEMO: '시연용 문제' }[
    attempt.exam_data_status
  ]
  const subLine = [
    universityShort,
    attempt.department_name ?? attempt.unit_name,
    examYearTrack(attempt),
    dataNote,
  ]
    .filter(Boolean)
    .join(' · ')
  // 제한 시간을 넘긴 만큼 (분, 올림)
  const overMinutes =
    attempt.over_time_limit && attempt.time_limit_minutes
      ? Math.max(1, Math.ceil((attempt.elapsed_seconds ?? 0) / 60 - attempt.time_limit_minutes))
      : 0

  return (
    <>
      <TopBar title="제출 완료" belowHeader />
      <main className={styles.body}>
        <MascotCheer pose="happy" sub={subLine}>
          제출 완료! 수고했어요
        </MascotCheer>

        {final && (
          <div className={ui.photo}>
            <ArtworkPhoto
              artworkId={artwork.id}
              photoId={final.id}
              url={final.url}
              alt="제출한 완성작"
              className={ui.photoImage}
              loading="eager"
            />
            <span className={ui.stamp} aria-hidden>
              제출
            </span>
          </div>
        )}

        <dl className={ui.stats}>
          <div className={ui.stat}>
            <dt>걸린 시간</dt>
            <dd>{formatDurationSeconds(attempt.elapsed_seconds ?? 0)}</dd>
            {overMinutes > 0 && (
              <span className={ui.overChip}>
                {overMinutes >= 60 ? formatLimit(overMinutes) : `${overMinutes}분`} 초과
              </span>
            )}
          </div>
          <div className={ui.stat}>
            <dt>제한</dt>
            <dd>{attempt.time_limit_minutes ? formatLimit(attempt.time_limit_minutes) : '-'}</dd>
          </div>
          <div className={ui.stat}>
            <dt>사진</dt>
            <dd>{photoCount}장</dd>
          </div>
        </dl>

        <ComparisonPanel attempt={attempt} onChanged={reload} />

        <div className={ui.buttons}>
          <button type="button" className={ui.secondary} onClick={() => navigate('/mock-exams')}>
            모의고사 메인
          </button>
          <button
            type="button"
            className={ui.primary}
            onClick={() => navigate(`/artworks/${artwork.id}`)}
          >
            작품 기록 보기 <ChevronRight size={16} strokeWidth={2.6} aria-hidden />
          </button>
        </div>
      </main>
    </>
  )
}
