import { useCallback, useEffect, useState } from 'react'
import { Pause, Play } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import MascotCheer from '../../../components/mascot/MascotCheer'
import { MASCOT_POSES } from '../../../components/mascot/poses'
import { Button, Card } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { useOptions } from '../../../hooks/useOptions'
import { labelOf } from '../../../lib/options'
import { toErrorMessage } from '../../../utils/errorMessages'
import { approveFeedback, getFeedback, reopenFeedback, updateFeedback } from '../aiApi'
import FeedbackEditor from '../components/FeedbackEditor'
import { getGrowthSummary } from '../../growth/api'
import { ORIGIN_LABELS } from '../feedbackKinds'
import { displayTags, repeatedWeaknesses } from '../reviewSections'
import { useEvidencePlayer } from '../useEvidencePlayer'
import styles from './FeedbackReviewPage.module.css'
import ui from './FeedbackReviewTalk.module.css'
import { AiDisclosure } from '../../aiSafety/AiDisclosure'

const STATUS_LABELS = {
  DRAFT: '확인 필요',
  IN_REVIEW: '확인 필요',
  APPROVED: '확정됨',
  REJECTED: '반려됨',
}

/** AI 정리 결과 보기·수정·확정 (개인 작품은 학생 본인이 확정: review_mode SELF) */
export default function FeedbackReviewPage() {
  const { feedbackId } = useParams()
  const load = useCallback(() => getFeedback(feedbackId), [feedbackId])
  const { data: feedback, error, reload } = useAsync(load)
  const options = useOptions()
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  // v1.2 확정·확정 취소 직후 안내 (성장 분석·홈 브리핑 반영 여부)
  const [decision, setDecision] = useState(null)
  const player = useEvidencePlayer(feedback?.artwork_id, feedback?.recording_id)
  const [growth, setGrowth] = useState(null) // 반복 약점 판단용 (확정 첨삭 기준 통계)

  useEffect(() => {
    let alive = true
    getGrowthSummary()
      .then((value) => alive && setGrowth(value))
      .catch(() => alive && setGrowth(null))
    return () => {
      alive = false
    }
  }, [feedbackId])

  if (error) {
    return (
      <FullScreenStatus title="정리 결과를 불러오지 못했어요" description={toErrorMessage(error)}>
        <Button onClick={reload}>다시 시도</Button>
      </FullScreenStatus>
    )
  }
  if (!feedback) return <FullScreenStatus />

  const canReview = feedback.review_mode === 'SELF'
  const approved = feedback.status === 'APPROVED'
  const categoryLabel = (code) => (options ? labelOf(options.weakness_categories, code) : code)
  const repeated = repeatedWeaknesses(feedback, growth)
  const tags = displayTags(feedback, categoryLabel)

  /** 말풍선 안 항목: 문장 + 작은 '원문'(펼치기) · '근거 듣기' */
  const renderItems = (items) => (
    <ul className={ui.items}>
      {items.map((item) => (
        <li key={item.id} className={ui.item}>
          <p className={ui.itemText}>{item.content}</p>
          {(item.evidence.some((e) => e.text) ||
            item.evidence[0]?.start_ms != null ||
            ORIGIN_LABELS[item.origin]) && (
            <div className={ui.itemMeta}>
              {ORIGIN_LABELS[item.origin] && (
                <span className={ui.origin}>{ORIGIN_LABELS[item.origin]}</span>
              )}
              {item.evidence[0]?.start_ms != null && (
                <button
                  type="button"
                  className={ui.mini}
                  onClick={() =>
                    player.play(item.id, item.evidence[0].start_ms, item.evidence.at(-1).end_ms)
                  }
                >
                  {player.playingKey === item.id ? <Pause size={12} /> : <Play size={12} />}
                  근거 듣기
                </button>
              )}
              {item.evidence.some((e) => e.text) && (
                <details className={ui.source}>
                  <summary className={ui.mini}>원문</summary>
                  <p>
                    “
                    {item.evidence
                      .map((e) => e.text)
                      .filter(Boolean)
                      .join(' ')}
                    ”
                  </p>
                </details>
              )}
            </div>
          )}
        </li>
      ))}
    </ul>
  )

  async function run(action, { after } = {}) {
    setBusy(true)
    setActionError('')
    setDecision(null)
    try {
      await action()
      after?.()
      reload()
    } catch (err) {
      setActionError(toErrorMessage(err))
      if (err.code === 'FEEDBACK_VERSION_CONFLICT') {
        setEditing(false)
        reload()
      }
    } finally {
      setBusy(false)
    }
  }

  const handleSave = (body) =>
    run(() => updateFeedback(feedback.id, { version: feedback.version, ...body }), {
      after: () => setEditing(false),
    })

  return (
    <>
      <TopBar
        title="아트메이트 정리"
        belowHeader
        right={
          <span className={approved ? styles.statusDone : styles.statusTodo}>
            {STATUS_LABELS[feedback.status] ?? feedback.status}
          </span>
        }
      />
      <main className={styles.body}>
        {editing ? (
          <FeedbackEditor
            feedback={feedback}
            options={options}
            saving={busy}
            onSave={handleSave}
            onCancel={() => setEditing(false)}
          />
        ) : (
          <>
            {decision === 'approved' && approved && (
              <Card variant="soft" className={styles.done} role="status">
                <strong>첨삭을 확정했어요.</strong>
                <span>아카이브 분석 리포트와 홈 오늘의 브리핑에 반영돼요.</span>
                <div className={styles.doneLinks}>
                  <Link to="/archive?tab=report">분석 리포트 보기</Link>
                  <Link to="/home">홈 브리핑 보기</Link>
                </div>
              </Card>
            )}
            {decision === 'reopened' && !approved && (
              <Card variant="soft" className={styles.notice} role="status">
                확정을 취소했어요. 다시 확정하기 전까지는 성장 분석과 홈 브리핑에서 빠져요.
              </Card>
            )}
            {!approved && canReview && decision !== 'reopened' && (
              <Card variant="soft" className={styles.notice}>
                아트메이트가 첨삭을 정리해 두었어요. 맞게 정리됐는지 살펴보고, 다른 부분은 고친 뒤
                아래
                <strong> 확정하기</strong>를 눌러 주세요. 확정한 첨삭부터 성장 기록과 홈 브리핑에
                담겨요.
              </Card>
            )}
            {/* 안경 쓴 체크 고양이가 한 줄 요약을 말해 줌 */}
            <MascotCheer pose="check" eyebrow="한 줄 요약">
              {feedback.summary || '요약이 아직 없어요'}
            </MascotCheer>

            <ul className={ui.chips} aria-label="첨삭 분류">
              {tags.map((tag) => (
                <li key={tag.key} className={tag.needsWork ? ui.chipWork : ui.chip}>
                  {tag.label}
                  <span className={styles.srOnly}>
                    {tag.needsWork ? ' (개선할 점 있음)' : ' (잘한 점)'}
                  </span>
                </li>
              ))}
              {/* v0.9.7 어느 단계의 피드백인지 · v0.9.8 기준 사진 */}
              <li className={ui.chip}>
                {feedback.stage_name ? `${feedback.stage_name} 단계` : '작품 전체'}
              </li>
              <li className={ui.chip}>{refsLabel(feedback.image_refs)}</li>
            </ul>
            {feedback.recording_id && (
              <Link
                to={`/artworks/${feedback.artwork_id}/recordings/${feedback.recording_id}/transcript`}
                className={ui.transcript}
              >
                녹음 대본 보기 · 고치기 ›
              </Link>
            )}

            <Talk pose="good" tone={ui.toneGood} title="잘한 점">
              {feedback.strengths.length ? (
                renderItems(feedback.strengths)
              ) : (
                <p className={ui.none}>이번 첨삭에는 언급되지 않았어요.</p>
              )}
            </Talk>

            <Talk pose="practice" tone={ui.toneFix} title="개선할 점">
              {feedback.weaknesses.length === 0 && feedback.fixes.length === 0 ? (
                <p className={ui.none}>이번 첨삭에는 언급되지 않았어요.</p>
              ) : (
                <>
                  {feedback.weaknesses.length > 0 && renderItems(feedback.weaknesses)}
                  {feedback.fixes.length > 0 && (
                    <div className={ui.fixBox}>
                      <span className={ui.fixLabel}>이렇게 수정해 보세요</span>
                      {renderItems(feedback.fixes)}
                    </div>
                  )}
                </>
              )}
            </Talk>

            {feedback.next_tips.length > 0 && (
              <Talk pose="teacher" tone={ui.toneTip} title="다음 작품에서 연습해 봐요">
                {renderItems(feedback.next_tips)}
              </Talk>
            )}

            {repeated.status === 'found' && (
              <div className={ui.repeat}>
                <span className={ui.repeatChips}>
                  {repeated.items.map((item) => (
                    <span key={item.category} className={ui.chipWork}>
                      {categoryLabel(item.category)}
                    </span>
                  ))}
                </span>
                <span className={ui.repeatText}>
                  이전 첨삭{' '}
                  {repeated.items
                    .map((item) => `${categoryLabel(item.category)} ${item.artworkCount}작품`)
                    .join(', ')}
                  에서도 나온 약점이에요
                </span>
              </div>
            )}

            <AiDisclosure />
            {player.error && <p className={styles.error}>{player.error}</p>}
            {actionError && <p className={styles.error}>{actionError}</p>}

            {canReview ? (
              <div className={ui.actions}>
                {approved ? (
                  <button
                    type="button"
                    className={ui.pillSoft}
                    disabled={busy}
                    onClick={() =>
                      run(() => reopenFeedback(feedback.id, feedback.version), {
                        after: () => setDecision('reopened'),
                      })
                    }
                  >
                    확정 취소하고 수정하기
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      className={ui.pillSoft}
                      disabled={busy}
                      onClick={() => setEditing(true)}
                    >
                      수정하기
                    </button>
                    <button
                      type="button"
                      className={ui.pill}
                      disabled={busy}
                      onClick={() =>
                        run(() => approveFeedback(feedback.id, feedback.version), {
                          after: () => setDecision('approved'),
                        })
                      }
                    >
                      {busy ? '처리하는 중…' : '이대로 확정하기'}
                    </button>
                  </>
                )}
              </div>
            ) : (
              <p className={styles.hint}>선생님이 확인한 정리예요.</p>
            )}
          </>
        )}
      </main>
    </>
  )
}

/** 기준 사진 상태 한 줄 (사진은 작품 화면에서 확인·변경) */
function refsLabel(refs) {
  const count = refs?.photos?.length ?? 0
  if (refs?.status === 'CONFIRMED') return `기준 사진 ${count}장 · 확인됨`
  if (refs?.status === 'SUGGESTED') return `기준 사진 ${count}장 · 확인 필요`
  return '기준 사진 없음'
}

/** 고양이 + 말풍선 섹션 (분석 리포트와 같은 말투) */
function Talk({ pose, tone, title, children }) {
  return (
    <section className={ui.talk} aria-label={title}>
      <img
        className={`${ui.cat} ${pose === 'growth' ? ui.multiply : ''}`}
        src={MASCOT_POSES[pose]}
        alt=""
      />
      <div className={`${ui.bubble} ${tone}`}>
        <h2 className={ui.title}>{title}</h2>
        {children}
      </div>
    </section>
  )
}
