import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { countByStage } from '../feedbackGroups'
import { useArtworkFeedback } from '../useArtworkFeedback'
import AddFeedbackButtons from './AddFeedbackButtons'
import styles from './StageFeedbackPanel.module.css'

/**
 * 작품 상세의 피드백 카드 (한 곳에 모음): 고른 단계 줄 + 작품 전체 줄.
 * 줄마다 [녹음 · 글 첨삭 등록 아이콘] + '피드백 N개 ›' (피드백 내용은 피드백 보기 화면에서).
 * stage: { stageId, title, photoId } 지금 고른 단계 (없거나 stageId가 없으면 작품 전체 줄만)
 * renderStageExtras({ artworkId, stageId, title, photoId }) (선택): 단계 줄 아래 (AI 수정본 보기, 라우터에서 주입)
 */
export default function StageFeedbackPanel({ artworkId, stage, stageIds = [], renderStageExtras }) {
  const { items, error, reload } = useArtworkFeedback(artworkId)
  const counts = items ? countByStage(items, new Set(stageIds.filter(Boolean))) : null

  const viewLink = (stageId, photoId) => {
    const params = new URLSearchParams()
    if (stageId) params.set('stage', stageId)
    if (photoId) params.set('photo', photoId)
    const query = params.toString()
    // 불러온 뒤에는 피드백이 없는 단계도 0개로
    const count = counts ? (counts.get(stageId ?? null) ?? 0) : null
    return (
      <Link
        to={`/artworks/${artworkId}/feedback${query ? `?${query}` : ''}`}
        className={styles.view}
      >
        피드백{count != null ? ` ${count}개` : ''}
        <ChevronRight size={16} aria-hidden />
      </Link>
    )
  }

  const staged = Boolean(stage?.stageId)
  return (
    <section className={styles.card} aria-labelledby="feedback-title">
      <h2 id="feedback-title" className={styles.title}>
        피드백
      </h2>
      {staged && (
        <div className={styles.block}>
          <div className={styles.row}>
            <span className={styles.label}>{stage.title} 단계</span>
            <AddFeedbackButtons
              artworkId={artworkId}
              stageId={stage.stageId}
              photoId={stage.photoId}
              compact
            />
            {viewLink(stage.stageId, stage.photoId)}
          </div>
          {renderStageExtras?.({
            artworkId,
            stageId: stage.stageId,
            title: stage.title,
            photoId: stage.photoId,
          })}
        </div>
      )}
      <div className={styles.row}>
        <span className={styles.label}>{staged ? '작품 전체' : '전체'}</span>
        <AddFeedbackButtons artworkId={artworkId} compact />
        {viewLink(null)}
      </div>
      {error && (
        <p className={styles.error}>
          피드백을 불러오지 못했어요.{' '}
          <button type="button" className={styles.retry} onClick={reload}>
            다시 시도
          </button>
        </p>
      )}
    </section>
  )
}
