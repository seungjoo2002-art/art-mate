import { useCallback } from 'react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import Highlight from '../../../components/decor/Highlight'
import MascotCheer from '../../../components/mascot/MascotCheer'
import { Button, Card } from '../../../components/ui'
import { getArtwork } from '../../artworks/api'
import ArtworkPhoto from '../../artworks/components/ArtworkPhoto'
import { formatDurationSeconds } from '../../artworks/exam'
import { useAsync } from '../../../hooks/useAsync'
import { toErrorMessage } from '../../../utils/errorMessages'
import { getAttempt } from '../api'
import { StatusBadge, UniversityLogo } from '../components/parts'
import { examYearTrack, formatLimit, stagePhotos, universityName } from '../view'
import styles from '../MockExam.module.css'

async function loadResult(attemptId) {
  const attempt = await getAttempt(attemptId)
  const artwork = await getArtwork(attempt.artwork_id)
  return { attempt, artwork }
}

/** 제출 완료 (/mock-exams/attempts/:attemptId/result). 가짜 분석·점수 없이 '준비 중'만 */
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
  const stages = artwork.stage_plan
    .filter((s) => !s.archived)
    .map((s) => ({ ...s, count: stagePhotos(artwork.photos, s.id).length }))

  return (
    <>
      <TopBar title="제출 완료" belowHeader />
      <main className={styles.body}>
        <MascotCheer pose="happy">
          <Highlight>실기 모의고사 제출 완료!</Highlight> 수고했어요
        </MascotCheer>

        <Card className={styles.section}>
          <span className={styles.uniHead}>
            <UniversityLogo university={attempt.university} />
            <span>
              <span className={styles.uniName}>{universityName(attempt.university)}</span>
              <br />
              <span className={styles.uniSub}>
                {attempt.unit_name} · {examYearTrack(attempt)}
              </span>
            </span>
          </span>
          <span className={styles.itemTitle}>{attempt.exam_title}</span>
          <span className={styles.badges}>
            <StatusBadge status={attempt.exam_data_status} />
          </span>
        </Card>

        {final && (
          <ArtworkPhoto
            artworkId={artwork.id}
            photoId={final.id}
            url={final.url}
            alt="제출한 완성작"
            className={styles.finalImage}
            loading="eager"
          />
        )}

        <div className={styles.stats}>
          <Card className={styles.stat}>
            <span className={styles.small}>소요 시간</span>
            <strong className={styles.statValue}>
              {formatDurationSeconds(attempt.elapsed_seconds ?? 0)}
            </strong>
          </Card>
          <Card className={styles.stat}>
            <span className={styles.small}>제한 시간</span>
            <strong className={styles.statValue}>
              {attempt.time_limit_minutes ? formatLimit(attempt.time_limit_minutes) : '-'}
            </strong>
            {attempt.over_time_limit && <span className={styles.small}>제한 시간을 넘겼어요</span>}
          </Card>
        </div>

        <Card className={styles.section}>
          <h2 className={styles.heading}>등록한 작품 단계</h2>
          <ul className={styles.facts}>
            {stages.map((s) => (
              <li key={s.id} className={styles.fact}>
                <span>{s.name}</span>
                <span>{s.count ? `사진 ${s.count}장` : '올리지 않음'}</span>
              </li>
            ))}
          </ul>
        </Card>

        <Card className={styles.section} aria-labelledby="compare-title">
          <h2 id="compare-title" className={styles.heading}>
            합격작 비교 분석
          </h2>
          <p className={styles.muted}>
            합격작 비교 분석은 준비 중이에요. 기능이 열리면 이 실기고사의 합격작과 내 작품을 비교해
            아래 내용을 글로 알려 드릴게요.
          </p>
          <ul className={styles.analysisList}>
            <li>합격작들의 공통적인 특징</li>
            <li>내 작품과의 공통점</li>
            <li>내 작품과의 차이점</li>
            <li>구체적인 개선 방향</li>
          </ul>
          <Button variant="soft" disabled aria-disabled="true">
            준비 중
          </Button>
        </Card>

        <div className={styles.buttons}>
          <Button variant="soft" onClick={() => navigate('/mock-exams')}>
            모의고사 메인
          </Button>
          <Button onClick={() => navigate(`/artworks/${artwork.id}`)}>작품 기록 보기</Button>
        </div>
      </main>
    </>
  )
}
