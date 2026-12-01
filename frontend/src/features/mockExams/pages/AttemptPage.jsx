import { useCallback, useEffect, useState } from 'react'
import { ChevronDown, ChevronUp, ImagePlus } from 'lucide-react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import { Button, Card } from '../../../components/ui'
import {
  deletePhoto,
  getArtwork,
  sendTimerEvent,
  uploadStagePhoto,
} from '../../artworks/api'
import ArtworkPhoto from '../../artworks/components/ArtworkPhoto'
import PhotoViewer from '../../artworks/components/PhotoViewer'
import StagePhotos from '../../artworks/components/StagePhotos'
import { formatClock, formatDurationSeconds } from '../../artworks/exam'
import { tabColor, tabLabel } from '../../artworks/sectionTabs'
import tabStyles from '../../artworks/SectionTabs.module.css'
import { useAsync } from '../../../hooks/useAsync'
import { IMAGE_ACCEPT, IMAGE_FORMATS_LABEL } from '../../../lib/imageFile'
import { toErrorMessage } from '../../../utils/errorMessages'
import { abandonAttempt, getAttempt, submitAttempt } from '../api'
import { ExamProblem, ImageLightbox, StatusBadge, UniversityLogo } from '../components/parts'
import {
  examYearTrack,
  formatLimit,
  liveElapsed,
  resolveFinalPhoto,
  stagePhotos,
  universityName,
} from '../view'
import styles from '../MockExam.module.css'

async function loadAttempt(attemptId) {
  const attempt = await getAttempt(attemptId)
  // 서버 시각 − 기기 시각 (기기 시계가 틀려도 시험 시간은 서버 기준)
  const offset = Date.parse(attempt.timer.server_time) - Date.now()
  const artwork = await getArtwork(attempt.artwork_id)
  return { attempt, artwork, offset }
}

/**
 * 실기 모의고사 진행 (/mock-exams/attempts/:attemptId)
 * 시간은 서버 타이머 기준 → 새로고침·다른 기기에서 열어도 시작 시각부터 이어서 계산.
 * 사진은 올리는 즉시 서버에 저장되므로 '임시 저장'은 타이머를 멈추고 나가는 것.
 */
export default function AttemptPage() {
  const { attemptId } = useParams()
  const load = useCallback(() => loadAttempt(attemptId), [attemptId])
  const { data, error, reload } = useAsync(load)

  if (error) {
    return (
      <FullScreenStatus title="모의고사를 불러오지 못했어요" description={toErrorMessage(error)}>
        <Button onClick={reload}>다시 시도</Button>
      </FullScreenStatus>
    )
  }
  if (!data) return <FullScreenStatus />
  if (data.attempt.status === 'SUBMITTED') {
    return <Navigate to={`/mock-exams/attempts/${attemptId}/result`} replace />
  }
  return <Attempt {...data} reload={reload} />
}

function useClock(timer, offset) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [])
  return liveElapsed(timer, now, offset)
}

function Attempt({ attempt, artwork, offset, reload }) {
  const navigate = useNavigate()
  const { exam, timer } = attempt
  const elapsed = useClock(timer, offset)
  const limitSeconds = (attempt.time_limit_minutes ?? 0) * 60
  const remaining = limitSeconds - elapsed
  const over = limitSeconds > 0 && remaining < 0
  const paused = timer.state === 'PAUSED'

  const [showProblem, setShowProblem] = useState(true)
  const [zoom, setZoom] = useState(null)
  const [viewing, setViewing] = useState(null) // 크게 보는 작품 사진
  const [busyStage, setBusyStage] = useState(null)
  const [stageErrors, setStageErrors] = useState({})
  const [indexes, setIndexes] = useState({})
  const [picked, setPicked] = useState(null)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')

  const stages = artwork.stage_plan.filter((s) => !s.archived)
  const finalStage = stages[stages.length - 1]
  const finals = finalStage ? stagePhotos(artwork.photos, finalStage.id) : []
  const finalId = resolveFinalPhoto(picked, finals)

  async function withStage(stageId, action) {
    setBusyStage(stageId)
    setStageErrors((e) => ({ ...e, [stageId]: '' }))
    try {
      await action()
    } catch (err) {
      setStageErrors((e) => ({ ...e, [stageId]: toErrorMessage(err) }))
    } finally {
      setBusyStage(null)
      reload()
    }
  }

  const addPhotos = (stage, files) =>
    withStage(stage.id, async () => {
      // 여러 장을 차례로 (하나가 실패해도 앞의 사진은 저장됨)
      for (const file of files) await uploadStagePhoto(artwork.id, stage.id, file)
    })

  const replacePhoto = (stage, photo, file) =>
    withStage(stage.id, () =>
      uploadStagePhoto(artwork.id, stage.id, file, { replacesPhotoId: photo.id }),
    )

  const removePhoto = (stage, photo) => {
    if (!window.confirm('이 사진을 삭제할까요?')) return
    withStage(stage.id, () => deletePhoto(artwork.id, photo.id))
  }

  async function run(action) {
    setBusy(true)
    setActionError('')
    try {
      await action()
    } catch (err) {
      setActionError(toErrorMessage(err))
      setBusy(false)
    }
  }

  const saveAndLeave = () =>
    run(async () => {
      if (timer.state === 'RUNNING') await sendTimerEvent(artwork.id, 'PAUSE')
      navigate('/mock-exams')
    })

  const resume = () =>
    run(async () => {
      await sendTimerEvent(artwork.id, 'RESUME')
      setBusy(false)
      reload()
    })

  const submit = () => {
    if (!finalId) return
    const message = over
      ? '제한 시간을 넘겼어요. 지금 작품으로 제출할까요? 제출하면 사진을 바꿀 수 없어요.'
      : '선택한 완성작으로 제출할까요? 제출하면 사진을 바꿀 수 없어요.'
    if (!window.confirm(message)) return
    run(async () => {
      await submitAttempt(attempt.id, finalId)
      navigate(`/mock-exams/attempts/${attempt.id}/result`, { replace: true })
    })
  }

  const cancel = () => {
    if (!window.confirm('모의고사를 취소할까요? 올린 사진과 기록이 모두 삭제돼요.')) return
    run(async () => {
      await abandonAttempt(attempt.id)
      navigate('/mock-exams', { replace: true })
    })
  }

  return (
    <>
      <TopBar title="실기 모의고사" belowHeader />
      <main className={styles.body}>
        <Card className={styles.section}>
          <span className={styles.uniHead}>
            <UniversityLogo university={attempt.university} />
            <span className={styles.uniText}>
              <span className={styles.uniName}>{universityName(attempt.university)}</span>
              <span className={styles.uniSub}>
                {attempt.department_name ?? attempt.unit_name} · {examYearTrack(attempt)}
              </span>
            </span>
          </span>
          <span className={styles.itemTitle}>{attempt.exam_title}</span>
          <span className={styles.badges}>
            <StatusBadge status={attempt.exam_data_status} />
          </span>
        </Card>

        <Card className={styles.clockCard}>
          <div className={styles.clockHead}>
            <span>{limitSeconds ? (over ? '초과 시간' : '남은 시간') : '경과 시간'}</span>
            <span>{limitSeconds ? `제한 ${formatLimit(attempt.time_limit_minutes)}` : ''}</span>
          </div>
          <span className={`${styles.clock} ${over ? styles.over : ''}`} role="timer">
            {limitSeconds ? `${over ? '+' : ''}${formatClock(remaining)}` : formatClock(elapsed)}
          </span>
          <span className={styles.small}>
            경과 {formatClock(elapsed)}
            {paused && ' · 일시정지됨'}
          </span>
          {limitSeconds > 0 && (
            <span className={styles.bar} aria-hidden>
              <span style={{ width: `${Math.min(100, (elapsed / limitSeconds) * 100)}%` }} />
            </span>
          )}
          {over && (
            <p className={styles.muted}>
              제한 시간이 지났어요. 작품은 계속 올리고 제출할 수 있어요.
            </p>
          )}
          {paused && (
            <Button size="compact" onClick={resume} disabled={busy}>
              이어서 진행
            </Button>
          )}
        </Card>

        <Card className={styles.section}>
          <button
            type="button"
            className={styles.toggle}
            aria-expanded={showProblem}
            onClick={() => setShowProblem((v) => !v)}
          >
            실기 문제 {showProblem ? '접기' : '다시 보기'}
            {showProblem ? <ChevronUp size={20} aria-hidden /> : <ChevronDown size={20} aria-hidden />}
          </button>
          {showProblem && <ExamProblem exam={exam} onZoom={setZoom} />}
        </Card>

        {stages.map((stage, i) => {
          const photos = stagePhotos(artwork.photos, stage.id)
          const isFinal = stage.id === finalStage?.id
          const stageBusy = busyStage === stage.id
          return (
            <section
              key={stage.id}
              className={tabStyles.card}
              style={{ '--tab': tabColor(i + 1) }}
              aria-label={`${stage.name} 단계 사진`}
            >
              <h2 className={tabStyles.tab}>
                {tabLabel(i + 1, `${stage.name} ${isFinal ? '(필수)' : '(선택)'}`)}
              </h2>
              <StagePhotos
                artworkId={artwork.id}
                photos={photos}
                index={indexes[stage.id] ?? 0}
                onIndexChange={(n) => setIndexes((x) => ({ ...x, [stage.id]: n }))}
                stageLabel={stage.name}
                locked={false}
                busy={stageBusy}
                onReplace={(photo, file) => replacePhoto(stage, photo, file)}
                onDelete={(photo) => removePhoto(stage, photo)}
                onOpen={setViewing}
              />
              <label className={styles.addPhoto} aria-disabled={stageBusy}>
                <input
                  type="file"
                  accept={IMAGE_ACCEPT}
                  multiple
                  className={styles.fileInput}
                  disabled={stageBusy}
                  aria-label={`${stage.name} 사진 올리기`}
                  onChange={(e) => {
                    const files = [...(e.target.files ?? [])]
                    e.target.value = ''
                    if (files.length) addPhotos(stage, files)
                  }}
                />
                <ImagePlus size={20} aria-hidden />
                {stageBusy ? '올리는 중…' : photos.length ? '사진 더 올리기' : '사진 올리기'}
              </label>
              {stageErrors[stage.id] && (
                <p className={styles.error} role="alert">
                  {stageErrors[stage.id]}
                </p>
              )}
              {isFinal && photos.length > 1 && (
                <div className={styles.section}>
                  <span className={styles.stepLabel}>합격작 비교에 쓸 최종 완성작</span>
                  <ul className={styles.finalPick}>
                    {photos.map((p, n) => (
                      <li key={p.id}>
                        <button
                          type="button"
                          aria-pressed={p.id === finalId}
                          aria-label={`완성 사진 ${n + 1}을 최종 완성작으로`}
                          onClick={() => setPicked(p.id)}
                        >
                          <ArtworkPhoto artworkId={artwork.id} photoId={p.id} url={p.url} alt="" />
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {!photos.length && (
                <p className={styles.small}>
                  {isFinal
                    ? '제출하려면 완성작 사진이 필요해요.'
                    : '필요하면 올려요. 건너뛰어도 돼요.'}{' '}
                  {IMAGE_FORMATS_LABEL}
                </p>
              )}
            </section>
          )
        })}

        {actionError && (
          <p className={styles.error} role="alert">
            {actionError}
          </p>
        )}
        <div className={styles.actions}>
          <Button size="compact" withArrow onClick={submit} disabled={busy || !finalId}>
            완성작 제출하기
          </Button>
          {!finalId && <p className={styles.small}>완성 단계 사진을 올리면 제출할 수 있어요.</p>}
          <div className={styles.textActions}>
            <button type="button" onClick={saveAndLeave} disabled={busy}>
              임시 저장하고 나가기
            </button>
            <button type="button" className={styles.danger} onClick={cancel} disabled={busy}>
              모의고사 취소
            </button>
          </div>
          <p className={styles.small}>
            총 작업 시간 {formatDurationSeconds(elapsed)} · 사진은 올리는 즉시 저장돼요.
          </p>
        </div>
      </main>
      <ImageLightbox image={zoom} onClose={() => setZoom(null)} />
      <PhotoViewer
        artworkId={artwork.id}
        photo={viewing}
        alt="작품 사진"
        onClose={() => setViewing(null)}
      />
    </>
  )
}
