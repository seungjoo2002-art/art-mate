import { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronRight, ChevronUp, DoorOpen, Plus, X } from 'lucide-react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { useConfirm } from '../../../app/providers/ConfirmContext'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import { Button } from '../../../components/ui'
import { deletePhoto, getArtwork, sendTimerEvent, uploadStagePhoto } from '../../artworks/api'
import ArtworkPhoto from '../../artworks/components/ArtworkPhoto'
import PhotoViewer from '../../artworks/components/PhotoViewer'
import StagePhotos from '../../artworks/components/StagePhotos'
import { formatClock, formatDurationSeconds } from '../../artworks/exam'
import { useAsync } from '../../../hooks/useAsync'
import { IMAGE_ACCEPT } from '../../../lib/imageFile'
import { toErrorMessage } from '../../../utils/errorMessages'
import { abandonAttempt, getAttempt, submitAttempt } from '../api'
import { universityMascot } from '../universityMascots'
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
import ui from './AttemptPage.module.css'

async function loadAttempt(attemptId) {
  const attempt = await getAttempt(attemptId)
  // 서버 시각 − 기기 시각 (기기 시계가 틀려도 시험 시간은 서버 기준)
  const offset = Date.parse(attempt.timer.server_time) - Date.now()
  const artwork = await getArtwork(attempt.artwork_id)
  return { attempt, artwork, offset }
}

/**
 * 실기 모의고사 진행 (/mock-exams/attempts/:attemptId) — 시험장 시계 + 답안지.
 * 위: 대학 한 줄 · 큰 시계 카드 (스크롤해 지나가면 위에 작은 시계 띠가 붙음) · 접힌 실기 문제
 * 가운데: 단계별 답안지 칸 (빈 칸은 바로 사진 올리기, 사진 있는 칸은 눌러서 넘겨 보기·교체·삭제)
 * 시간은 서버 타이머 기준 → 새로고침·다른 기기에서 열어도 시작 시각부터 이어서 계산.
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

/** 큰 시계 숫자가 화면 위(헤더 아래)로 가려졌는지 */
function useScrolledPast(ref) {
  const [past, setPast] = useState(false)
  useEffect(() => {
    const el = ref.current
    if (!el || typeof IntersectionObserver === 'undefined') return undefined
    // 로고 헤더 + 페이지 제목(각 64px) 아래로 가려지면 지나간 것
    const observer = new IntersectionObserver(
      // 숫자가 조금이라도 가려지면(완전히 보이지 않으면) 띠를 보여 줌
      ([entry]) => setPast(entry.intersectionRatio < 1 && entry.boundingClientRect.top < 128),
      { rootMargin: '-128px 0px 0px 0px', threshold: [0, 1] },
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [ref])
  return past
}

function Attempt({ attempt, artwork, offset, reload }) {
  const navigate = useNavigate()
  const confirm = useConfirm()
  const { exam, timer } = attempt
  const elapsed = useClock(timer, offset)
  const limitSeconds = (attempt.time_limit_minutes ?? 0) * 60
  const remaining = limitSeconds - elapsed
  const over = limitSeconds > 0 && remaining < 0
  const paused = timer.state === 'PAUSED'
  const clockRef = useRef(null)
  const showBand = useScrolledPast(clockRef)

  const [showProblem, setShowProblem] = useState(false)
  const [zoom, setZoom] = useState(null)
  const [viewing, setViewing] = useState(null) // 크게 보는 작품 사진
  const [openStage, setOpenStage] = useState(null) // 사진을 넘겨 보는 답안지 칸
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
  const opened = stages.find((s) => s.id === openStage) ?? null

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

  async function removePhoto(stage, photo) {
    const ok = await confirm({
      title: '이 사진을 삭제할까요?',
      confirmLabel: '삭제하기',
      danger: true,
    })
    if (!ok) return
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

  // 일시정지 ↔ 이어서 진행
  const toggleTimer = () =>
    run(async () => {
      await sendTimerEvent(artwork.id, paused ? 'RESUME' : 'PAUSE')
      setBusy(false)
      reload()
    })

  async function submit() {
    if (!finalId) return
    const ok = await confirm({
      title: over ? '제한 시간을 넘겼어요. 지금 제출할까요?' : '이 완성작으로 제출할까요?',
      message: '제출하면 사진을 바꿀 수 없어요.',
      confirmLabel: '제출하기',
    })
    if (!ok) return
    run(async () => {
      await submitAttempt(attempt.id, finalId)
      navigate(`/mock-exams/attempts/${attempt.id}/result`, { replace: true })
    })
  }

  async function cancel() {
    const ok = await confirm({
      title: '모의고사를 취소할까요?',
      message: '올린 사진과 기록이 모두 삭제돼요.',
      confirmLabel: '모의고사 취소',
      danger: true,
    })
    if (!ok) return
    run(async () => {
      await abandonAttempt(attempt.id)
      navigate('/mock-exams', { replace: true })
    })
  }

  const clockLabel = limitSeconds ? (over ? '초과 시간' : '남은 시간') : '경과 시간'
  const clockText = limitSeconds
    ? `${over ? '+' : ''}${formatClock(remaining)}`
    : formatClock(elapsed)
  const progress = limitSeconds ? Math.min(100, (elapsed / limitSeconds) * 100) : 0

  return (
    <>
      <TopBar title="실기 모의고사" belowHeader />

      {/* 큰 시계가 위로 지나가면 붙는 작은 시계 띠 */}
      <div className={`${ui.band} ${showBand ? ui.bandOn : ''}`} aria-hidden={!showBand}>
        <span className={ui.bandLabel}>{clockLabel}</span>
        <span className={`${ui.bandTime} ${over ? ui.overText : ''}`}>{clockText}</span>
        {limitSeconds > 0 ? (
          <span className={ui.bandBar}>
            <i className={over ? ui.overBar : undefined} style={{ width: `${progress}%` }} />
          </span>
        ) : (
          <span className={ui.bandSpacer} />
        )}
        <button
          type="button"
          className={ui.bandButton}
          onClick={toggleTimer}
          disabled={busy}
          tabIndex={showBand ? 0 : -1}
        >
          {paused ? '이어서' : '일시정지'}
        </button>
      </div>

      <main className={styles.body}>
        <UniversityCard attempt={attempt} />

        <section className={ui.clock} aria-label="시험 시간">
          <span className={ui.clockHead}>
            <span>{clockLabel}</span>
            {limitSeconds > 0 && <span>제한 {formatLimit(attempt.time_limit_minutes)}</span>}
          </span>
          <span
            ref={clockRef}
            className={`${ui.clockTime} ${over ? ui.overText : ''}`}
            role="timer"
          >
            {clockText}
          </span>
          {limitSeconds > 0 && (
            <span className={ui.clockBar} aria-hidden>
              <i className={over ? ui.overBar : undefined} style={{ width: `${progress}%` }} />
            </span>
          )}
          <span className={ui.clockFoot}>
            <span>
              경과 {formatDurationSeconds(elapsed)}
              {paused && ' · 일시정지됨'}
            </span>
            <button type="button" className={ui.clockButton} onClick={toggleTimer} disabled={busy}>
              {paused ? '이어서 진행' : '일시정지'}
            </button>
          </span>
          {over && (
            <p className={ui.clockNote}>
              제한 시간이 지났어요. 작품은 계속 올리고 제출할 수 있어요.
            </p>
          )}
        </section>

        <ProblemCard
          attempt={attempt}
          exam={exam}
          open={showProblem}
          onToggle={() => setShowProblem((v) => !v)}
          onZoom={setZoom}
        />

        <section className={ui.sheet} aria-labelledby="sheet-title">
          <h2 id="sheet-title" className={styles.heading}>
            답안지
          </h2>
          <ul className={ui.cells}>
            {stages.map((stage) => {
              const photos = stagePhotos(artwork.photos, stage.id)
              const isFinal = stage.id === finalStage?.id
              const stageBusy = busyStage === stage.id
              const cover =
                isFinal && finalId ? (photos.find((p) => p.id === finalId) ?? photos[0]) : photos[0]
              return (
                <li key={stage.id} className={ui.cell}>
                  <span className={ui.cellHead}>
                    <span className={ui.cellName}>{stage.name}</span>
                    <span className={isFinal ? ui.required : ui.optional}>
                      {isFinal ? '필수' : '선택'}
                    </span>
                  </span>
                  {photos.length ? (
                    <button
                      type="button"
                      className={`${ui.slot} ${ui.filled} ${openStage === stage.id ? ui.selected : ''}`}
                      aria-expanded={openStage === stage.id}
                      aria-label={`${stage.name} 사진 ${photos.length}장 보기`}
                      onClick={() => setOpenStage((id) => (id === stage.id ? null : stage.id))}
                    >
                      <ArtworkPhoto
                        artworkId={artwork.id}
                        photoId={cover.id}
                        url={cover.url}
                        alt=""
                      />
                      {photos.length > 1 && <span className={ui.count}>{photos.length}장</span>}
                    </button>
                  ) : (
                    <label
                      className={`${ui.slot} ${isFinal ? ui.need : ''}`}
                      aria-disabled={stageBusy}
                    >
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
                      {stageBusy ? (
                        '올리는 중…'
                      ) : (
                        <>
                          <Plus size={16} aria-hidden /> 사진
                        </>
                      )}
                    </label>
                  )}
                  {stageErrors[stage.id] && (
                    <p className={styles.error} role="alert">
                      {stageErrors[stage.id]}
                    </p>
                  )}
                </li>
              )
            })}
          </ul>

          {opened && (
            <StagePanel
              key={opened.id}
              stage={opened}
              artwork={artwork}
              isFinal={opened.id === finalStage?.id}
              busy={busyStage === opened.id}
              index={indexes[opened.id] ?? 0}
              onIndexChange={(n) => setIndexes((x) => ({ ...x, [opened.id]: n }))}
              finalId={finalId}
              onPick={setPicked}
              onAdd={(files) => addPhotos(opened, files)}
              onReplace={(photo, file) => replacePhoto(opened, photo, file)}
              onDelete={(photo) => removePhoto(opened, photo)}
              onOpen={setViewing}
            />
          )}
        </section>

        {actionError && (
          <p className={styles.error} role="alert">
            {actionError}
          </p>
        )}
        <div className={ui.footer}>
          <div className={ui.submitRow}>
            <span className={ui.submitHint}>
              {finalId ? '사진은 올리는 즉시 저장돼요.' : '완성 사진을 올리면 제출할 수 있어요.'}
            </span>
            <button
              type="button"
              className={ui.submit}
              onClick={submit}
              disabled={busy || !finalId}
            >
              완성작 제출 <ChevronRight size={16} strokeWidth={2.6} aria-hidden />
            </button>
          </div>
          <div className={ui.subActions}>
            <button type="button" className={ui.leave} onClick={saveAndLeave} disabled={busy}>
              <DoorOpen size={16} aria-hidden /> 임시 저장하고 나가기
            </button>
            <button type="button" className={ui.quit} onClick={cancel} disabled={busy}>
              <X size={16} strokeWidth={2.4} aria-hidden /> 모의고사 취소
            </button>
          </div>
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

/** 맨 위 대학 정보. 대학 고양이가 있으면 옅은 대학 색 카드 + 오른쪽 고양이 + 한마디 */
function UniversityCard({ attempt }) {
  const mascot = universityMascot(attempt.university)
  const info = (
    <>
      <span className={ui.uniName}>
        {universityName(attempt.university)} · {attempt.department_name ?? attempt.unit_name}
      </span>
      <span className={ui.uniSub}>
        {examYearTrack(attempt)}
        {attempt.time_limit_minutes ? ` · 제한 ${formatLimit(attempt.time_limit_minutes)}` : ''}
      </span>
    </>
  )
  if (!mascot) {
    return (
      <div className={ui.uni}>
        <UniversityLogo university={attempt.university} size={36} />
        <span className={ui.uniText}>{info}</span>
        <StatusBadge status={attempt.exam_data_status} />
      </div>
    )
  }
  return (
    <div className={ui.uniCard} style={{ '--tint': mascot.tint, '--ink': mascot.ink }}>
      <span className={ui.uniCardText}>
        <span className={ui.uniCardTop}>
          <UniversityLogo university={attempt.university} size={36} />
          <StatusBadge status={attempt.exam_data_status} />
        </span>
        {info}
        <span className={ui.say}>{mascot.say}</span>
      </span>
      <img className={ui.uniCat} src={mascot.src} alt="" />
    </div>
  )
}

/** 실기 문제: 접혀 있을 때는 제목 + 주제물 사진만, 펼치면 문제 전체 */
function ProblemCard({ attempt, exam, open, onToggle, onZoom }) {
  const thumbs = exam.materials.length
    ? exam.materials.map((m, i) => ({
        id: m.id,
        url: m.image_url,
        alt: m.caption || `주제물 이미지 ${i + 1}`,
        caption: m.caption,
      }))
    : exam.problem_image_url
      ? [{ id: 'problem', url: exam.problem_image_url, alt: '실기 문제 이미지', caption: null }]
      : []
  return (
    <section className={ui.problem} aria-labelledby="problem-title">
      <span className={ui.problemHead}>
        <h2 id="problem-title" className={ui.problemTitle}>
          {exam.topic || attempt.exam_title}
        </h2>
        <button type="button" className={ui.problemToggle} aria-expanded={open} onClick={onToggle}>
          {open ? '문제 접기' : '문제 보기'}
          {open ? <ChevronUp size={16} aria-hidden /> : <ChevronDown size={16} aria-hidden />}
        </button>
      </span>
      {open ? (
        <ExamProblem exam={exam} onZoom={onZoom} showTitle={false} />
      ) : thumbs.length ? (
        <ul className={ui.thumbs}>
          {thumbs.map((t) => (
            <li key={t.id}>
              <button
                type="button"
                className={ui.thumb}
                onClick={() => onZoom(t)}
                aria-label={`${t.alt} 크게 보기`}
              >
                <img src={t.url} alt="" loading="lazy" />
              </button>
            </li>
          ))}
        </ul>
      ) : (
        exam.prompt_text && <p className={ui.problemPrompt}>{exam.prompt_text}</p>
      )}
    </section>
  )
}

/** 사진이 있는 답안지 칸을 눌렀을 때: 넘겨 보기 · 교체 · 삭제 · 더 올리기 (+ 완성: 제출할 사진 고르기) */
function StagePanel({
  stage,
  artwork,
  isFinal,
  busy,
  index,
  onIndexChange,
  finalId,
  onPick,
  onAdd,
  onReplace,
  onDelete,
  onOpen,
}) {
  const photos = stagePhotos(artwork.photos, stage.id)
  if (!photos.length) return null
  return (
    <div className={ui.panel}>
      <span className={ui.panelTitle}>{stage.name} 사진</span>
      <StagePhotos
        artworkId={artwork.id}
        photos={photos}
        index={index}
        onIndexChange={onIndexChange}
        stageLabel={stage.name}
        locked={false}
        busy={busy}
        onReplace={onReplace}
        onDelete={onDelete}
        onOpen={onOpen}
      />
      <label className={styles.addPhoto} aria-disabled={busy}>
        <input
          type="file"
          accept={IMAGE_ACCEPT}
          multiple
          className={styles.fileInput}
          disabled={busy}
          aria-label={`${stage.name} 사진 더 올리기`}
          onChange={(e) => {
            const files = [...(e.target.files ?? [])]
            e.target.value = ''
            if (files.length) onAdd(files)
          }}
        />
        <Plus size={18} aria-hidden />
        {busy ? '올리는 중…' : '사진 더 올리기'}
      </label>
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
                  onClick={() => onPick(p.id)}
                >
                  <ArtworkPhoto artworkId={artwork.id} photoId={p.id} url={p.url} alt="" />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
