import { useCallback, useState } from 'react'
import { useConfirm } from '../../../app/providers/ConfirmContext'
import { ChevronRight, Plus, PencilLine, RotateCcw, Share2 } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import FullScreenStatus from '../../../components/layout/FullScreenStatus'
import TopBar from '../../../components/layout/TopBar'
import Highlight from '../../../components/decor/Highlight'
import PaintSplash from '../../../components/decor/PaintSplash'
import MascotCheer from '../../../components/mascot/MascotCheer'
import { Button } from '../../../components/ui'
import { useAsync } from '../../../hooks/useAsync'
import { useOptions } from '../../../hooks/useOptions'
import { labelOf } from '../../../lib/options'
import { toErrorMessage } from '../../../utils/errorMessages'
import {
  completeArtwork,
  deleteArtwork,
  deletePhoto,
  getArtwork,
  listReferencePhotos,
  reopenArtwork,
  uploadStagePhoto,
} from '../api'
import ArtworkMockExamCard from '../../mockExams/components/ArtworkMockExamCard'
import ArtworkPhoto from '../components/ArtworkPhoto'
import PhotoViewer from '../components/PhotoViewer'
import ReferenceCompare from '../components/ReferenceCompare'
import StageHeader from '../components/StageHeader'
import StagePhotos from '../components/StagePhotos'
import { hasFinalPhoto, isCompleted, stagePhotos, stagesWithPhotos } from '../stages'
import { formatMinutes } from '../exam'
import { artworkConditions, EXPRESSION_METHODS } from '../referencePhotos'
import styles from './ArtworkPage.module.css'
import ui from './ArtworkDetailPage.module.css'

/**
 * 작품 상세 (아카이브) — 정보 카드 하나 → 단계 칸(가로) → 고른 단계 사진 크게 → 피드백 카드 → 버튼.
 * 정보 카드: 실기 모의고사 알약 · 주제 · 제시물(원본 사진) · 걸린 시간/제한 · 나머지 조건(자세히).
 * 단계 칸을 누르면 그 단계 사진(넘겨 보기·교체·삭제·추가)과 그 단계 피드백 줄이 바뀐다.
 * 피드백 내용은 여기 늘어놓지 않고 피드백 보기 화면(/artworks/:id/feedback)에서 본다.
 * renderFeedback({ artworkId, stage, stageIds }): 피드백 카드 (features끼리 직접 import하지 않도록 라우터에서 주입)
 */
/** 사진 오류가 화면 아래쪽에 생겨도 바로 보이게 */
const showAlert = (el) => el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })

export default function ArtworkDetailPage({ renderFeedback }) {
  const confirm = useConfirm()
  const { artworkId } = useParams()
  const navigate = useNavigate()
  const load = useCallback(() => getArtwork(artworkId), [artworkId])
  const { data: artwork, error, reload } = useAsync(load)
  // 사진 작업 중인 단계 { stage: 단계 key, upload: 사진 추가 중인지 }
  const [busy, setBusy] = useState(null)
  // 사진 추가·교체·삭제 실패: 그 단계 바로 아래에 보여 줌 { stage: 단계 key, message }
  const [photoError, setPhotoError] = useState(null)
  const [photoIndex, setPhotoIndex] = useState({}) // 단계 key → 슬라이드에서 보는 사진 순서
  const [picked, setPicked] = useState(null) // 고른 단계 key (없으면 사진이 있는 마지막 단계)
  const [viewer, setViewer] = useState(null) // 크게 보는 사진 { photo, alt }
  const closeViewer = useCallback(() => setViewer(null), [])
  const [actionError, setActionError] = useState('')
  const [deleting, setDeleting] = useState(false)
  const [statusBusy, setStatusBusy] = useState(false)
  const options = useOptions()

  if (error) {
    return (
      <FullScreenStatus title="작품을 불러오지 못했어요" description={toErrorMessage(error)}>
        <Button onClick={reload}>다시 시도</Button>
      </FullScreenStatus>
    )
  }
  if (!artwork) return <FullScreenStatus />

  const stages = stagesWithPhotos(artwork)
  const completed = isCompleted(artwork)
  const finalPhoto = hasFinalPhoto(artwork)
  // VER.2 P0: 커뮤니티 공유는 단계 사진 1장만 있어도 가능 (공유할 사진은 글쓰기에서 고름)
  const hasAnyPhoto = (artwork.photos?.length ?? 0) > 0

  // 예전 응답(단계 id 없음)은 예전 고정 단계 값으로 묶음
  const photosOf = (stage) =>
    stage.id
      ? stagePhotos(artwork, stage.id)
      : stagePhotos(artwork, null).filter((p) => p.stage === stage.legacy)
  const withPhotos = stages.filter((s) => photosOf(s).length > 0)
  const selected = stages.find((s) => s.key === picked) ?? withPhotos.at(-1) ?? stages[0] ?? null

  // 사진 올리기·교체·삭제 (한 번에 하나)
  async function run(stage, action, { upload = false, then } = {}) {
    if (busy) return
    setBusy({ stage: stage.key, upload })
    setPhotoError(null)
    try {
      await action()
      then?.()
      reload()
    } catch (err) {
      setPhotoError({ stage: stage.key, message: toErrorMessage(err) })
    } finally {
      setBusy(null)
    }
  }

  // 단계 id가 없으면 예전 고정 단계 값
  const stageValue = (stage) => stage.id ?? stage.legacy
  const indexOf = (stage, count) => Math.min(photoIndex[stage.key] ?? 0, Math.max(count - 1, 0))
  const showPhoto = (stage, i) => setPhotoIndex((prev) => ({ ...prev, [stage.key]: i }))

  // 새 사진은 단계 슬라이드 끝에 붙고, 올린 사진을 바로 보여 줌
  const handleUpload = (stage, file, count) =>
    run(stage, () => uploadStagePhoto(artwork.id, stageValue(stage), file), {
      upload: true,
      then: () => showPhoto(stage, count),
    })

  // 교체: 지금 보는 사진 자리에 (등록 순서·단계·대표 여부 그대로. 교체 전 사진을 본 피드백은 그대로)
  async function handleReplace(stage, photo, file) {
    const ok = await confirm({
      title: '사진을 교체할까요?',
      message:
        '지금 보는 사진을 새로 고른 사진으로 바꿔요. 이 사진을 보고 받은 피드백은 교체 전 사진을 그대로 기억해요.',
      confirmLabel: '교체하기',
    })
    if (!ok) return
    run(stage, () =>
      uploadStagePhoto(artwork.id, stageValue(stage), file, { replacesPhotoId: photo.id }),
    )
  }

  async function handleDeletePhoto(stage, photo) {
    const ok = await confirm({
      title: '이 사진을 삭제할까요?',
      message: '이 사진을 기준으로 한 피드백 기록은 남아요.',
      confirmLabel: '삭제하기',
      danger: true,
    })
    if (!ok) return
    run(stage, () => deletePhoto(artwork.id, photo.id))
  }

  /** 작품 완성 / 작업 다시 시작 */
  async function setStatus(action) {
    setStatusBusy(true)
    setActionError('')
    try {
      await action(artwork.id)
      reload()
    } catch (err) {
      setActionError(toErrorMessage(err))
    } finally {
      setStatusBusy(false)
    }
  }

  async function handleDeleteArtwork() {
    const ok = await confirm({
      title: '작품을 삭제할까요?',
      message: '사진과 녹음도 모두 삭제되고 되돌릴 수 없어요.',
      confirmLabel: '삭제하기',
      danger: true,
    })
    if (!ok) return
    setDeleting(true)
    setActionError('')
    try {
      await deleteArtwork(artwork.id)
      navigate('/archive', { replace: true })
    } catch (err) {
      setActionError(toErrorMessage(err))
      setDeleting(false)
    }
  }

  const selectedPhotos = selected ? photosOf(selected) : []
  const selectedIndex = selected ? indexOf(selected, selectedPhotos.length) : 0
  const selectedBusy = busy?.stage === selected?.key
  // 실기 모의고사 작품은 긴 자동 제목 대신 실기 주제로
  const title =
    artwork.work_category === 'MOCK_EXAM' && artwork.topic ? artwork.topic : artwork.title

  return (
    <>
      <TopBar
        title={title}
        belowHeader
        right={
          <span className={`${styles.status} ${completed ? styles.statusDone : ''}`}>
            {completed ? '완성' : '진행 중'}
          </span>
        }
      />
      <main className={styles.body}>
        {/* 서 있는 고양이: 진행 상황에 맞춘 한마디 */}
        <MascotCheer
          pose={completed ? 'happy' : finalPhoto ? 'check' : hasAnyPhoto ? 'artist' : 'curious'}
        >
          {completed ? (
            <>
              <Highlight>작품 완성!</Highlight> 정말 수고했어요
            </>
          ) : finalPhoto ? (
            <>
              마지막 사진까지 올렸어요! <Highlight>완료해 볼까요?</Highlight>
            </>
          ) : hasAnyPhoto ? (
            <>
              오늘도 <Highlight>한 단계씩</Highlight> 기록해 봐요
            </>
          ) : (
            <>
              <Highlight>첫 단계 사진</Highlight>부터 올려 볼까요?
            </>
          )}
          <PaintSplash />
        </MascotCheer>

        <ArtworkInfo artwork={artwork} options={options} />
        <ReferenceCompare key={artwork.updated_at} artwork={artwork} hideHint />

        {/* 단계 칸: 누르면 아래 사진·피드백이 그 단계로 */}
        <section aria-labelledby="stages-title">
          <h2 id="stages-title" className={ui.heading}>
            단계별 사진
          </h2>
          <ul className={ui.cells}>
            {stages.map((stage) => {
              const photos = photosOf(stage)
              const on = stage.key === selected?.key
              return (
                <li key={stage.key}>
                  <button
                    type="button"
                    className={`${ui.cell} ${on ? ui.cellOn : ''}`}
                    aria-pressed={on}
                    onClick={() => setPicked(stage.key)}
                  >
                    <span className={ui.thumb}>
                      {stage.photo ? (
                        <ArtworkPhoto
                          artworkId={artwork.id}
                          photoId={stage.photo.id}
                          url={stage.photo.url}
                          alt=""
                        />
                      ) : (
                        <Plus size={20} aria-hidden />
                      )}
                    </span>
                    <span className={ui.cellName}>{stage.label}</span>
                    <span className={ui.cellMeta}>
                      {photos.length ? `사진 ${photos.length}` : '사진 없음'}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        </section>

        {selected && (
          <section className={ui.stage} aria-label={`${selected.label} 사진`}>
            <StageHeader
              stage={selected}
              index={stages.indexOf(selected)}
              photoCount={selectedPhotos.length}
              busy={selectedBusy && busy.upload}
              locked={completed}
              onSelectFile={(file) => handleUpload(selected, file, selectedPhotos.length)}
            />
            <StagePhotos
              artworkId={artwork.id}
              photos={selectedPhotos}
              index={selectedIndex}
              onIndexChange={(i) => showPhoto(selected, i)}
              stageLabel={selected.label}
              locked={completed}
              busy={selectedBusy}
              onReplace={(photo, file) => handleReplace(selected, photo, file)}
              onDelete={(photo) => handleDeletePhoto(selected, photo)}
              onOpen={(photo) => setViewer({ photo, alt: `${selected.label} 사진` })}
            />
            {photoError?.stage === selected.key && (
              <p className={styles.error} role="alert" ref={showAlert}>
                {photoError.message}
              </p>
            )}
          </section>
        )}

        {renderFeedback?.({
          artworkId: artwork.id,
          stageIds: stages.map((s) => s.id),
          stage: selected
            ? {
                stageId: selected.id,
                title: selected.label,
                photoId: selectedPhotos[selectedIndex]?.id, // 새 피드백의 기본 기준 사진
              }
            : null,
        })}

        <PhotoViewer
          artworkId={artwork.id}
          photo={viewer?.photo}
          alt={viewer?.alt}
          onClose={closeViewer}
        />
        {actionError && <p className={styles.error}>{actionError}</p>}

        {!completed && (
          <>
            <Button
              size="compact"
              onClick={() => setStatus(completeArtwork)}
              disabled={!finalPhoto || statusBusy}
            >
              {statusBusy ? '저장하는 중…' : '작품 완성!'}
            </Button>
            {!finalPhoto && (
              <p className={styles.hint}>
                마지막 단계({stages.at(-1)?.label}) 사진을 올리면 작품을 완성할 수 있어요.
              </p>
            )}
          </>
        )}
        {/* 같은 모양의 작은 알약 버튼 한 줄 */}
        <div className={ui.pills}>
          {completed && (
            <button
              type="button"
              className={ui.pill}
              onClick={() => setStatus(reopenArtwork)}
              disabled={statusBusy}
            >
              <RotateCcw size={15} aria-hidden />
              {statusBusy ? '준비하는 중…' : '작업 다시 시작'}
            </button>
          )}
          <button
            type="button"
            className={ui.pill}
            onClick={() => navigate(`/artworks/${artwork.id}/edit`)}
          >
            <PencilLine size={15} aria-hidden />
            수정
          </button>
          {hasAnyPhoto && (
            <button
              type="button"
              className={ui.pill}
              onClick={() => navigate(`/community/write?artwork=${artwork.id}`)}
            >
              <Share2 size={15} aria-hidden />
              커뮤니티에 공유
            </button>
          )}
        </div>
        {completed && (
          <p className={styles.hint}>
            완성한 작품은 사진을 바꿀 수 없어요. 녹음과 첨삭은 계속 남길 수 있어요.
          </p>
        )}
        <button
          type="button"
          className={ui.delete}
          onClick={handleDeleteArtwork}
          disabled={deleting}
        >
          {deleting ? '삭제하는 중…' : '작품 삭제'}
        </button>
      </main>
    </>
  )
}

/**
 * 작품 정보 카드 하나: 실기 모의고사 알약 · 주제 · 제시물(원본 사진 + 추가 링크) · 시간·분류 칩 ·
 * 나머지 조건(화지·표현 방식 등)은 '자세히'로.
 */
function ArtworkInfo({ artwork, options }) {
  const [open, setOpen] = useState(false)
  const loadRefs = useCallback(() => listReferencePhotos(artwork.id), [artwork.id])
  const { data: refs } = useAsync(loadRefs)
  const label = (list, code) => (code && options ? labelOf(options[list], code) : null)
  const methodLabel = (code) =>
    labelOf(
      options?.expression_methods?.length ? options.expression_methods : EXPRESSION_METHODS,
      code,
    )
  const mockExam = artwork.work_category === 'MOCK_EXAM'
  const topic = artwork.topic || artwork.description
  const chips = [
    artwork.actual_minutes && ['걸린 시간', formatMinutes(artwork.actual_minutes)],
    artwork.time_limit_minutes && ['제한', formatMinutes(artwork.time_limit_minutes)],
    !mockExam &&
      label('practical_types', artwork.practical_type) && [
        null,
        label('practical_types', artwork.practical_type),
      ],
    !mockExam &&
      label('work_categories', artwork.work_category) && [
        null,
        label('work_categories', artwork.work_category),
      ],
    artwork.work_method && [null, artwork.work_method],
  ].filter(Boolean)
  // 주제·제시물·시간은 위에서 보여 주므로 나머지 조건만 '자세히'
  const shown = new Set(['실기 주제', '시험 시간', '제시물'])
  const more = artworkConditions(artwork, methodLabel).filter(
    (r) => !shown.has(r.label) && !(r.label === '메모' && !artwork.topic),
  )
  const refItems = refs?.items ?? []

  return (
    <section className={ui.info} aria-label="작품 정보">
      {mockExam && (
        <ArtworkMockExamCard artworkId={artwork.id} chip>
          <Link
            to={`/artworks/${artwork.id}/${artwork.actual_minutes ? 'exam/result' : 'exam'}`}
            className={ui.examLink}
          >
            {artwork.actual_minutes ? '시험 결과 보기' : '시험 이어서 하기'}
            <ChevronRight size={14} strokeWidth={2.6} aria-hidden />
          </Link>
        </ArtworkMockExamCard>
      )}
      {topic && (
        <div className={ui.topic}>
          <span className={ui.small}>{artwork.topic ? '주제' : '메모'}</span>
          <span className={ui.topicText}>{topic}</span>
        </div>
      )}
      {(artwork.exam_materials || refItems.length > 0 || mockExam) && (
        <div className={ui.materials}>
          {refItems.length > 0 && (
            <span className={ui.refs}>
              {refItems.slice(0, 3).map((r) => (
                <span key={r.id} className={ui.ref}>
                  {r.url && <img src={r.url} alt="" />}
                </span>
              ))}
            </span>
          )}
          <span className={ui.materialText}>
            {artwork.exam_materials && (
              <span>
                <span className={ui.small}>제시물 </span>
                {artwork.exam_materials}
              </span>
            )}
            {refItems.length === 0 && (
              <Link to={`/artworks/${artwork.id}/edit`} className={ui.addRef}>
                원본 사진 추가 ›
              </Link>
            )}
          </span>
        </div>
      )}
      {chips.length > 0 && (
        <span className={ui.chips}>
          {chips.map(([k, v]) => (
            <span key={`${k}-${v}`} className={ui.chip}>
              {k && <span className={ui.small}>{k} </span>}
              <b>{v}</b>
            </span>
          ))}
        </span>
      )}
      {more.length > 0 && (
        <>
          <button
            type="button"
            className={ui.moreToggle}
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? '조건 접기' : `시험 조건 ${more.length}개 더 보기`}
          </button>
          {open && (
            <dl className={ui.conditions}>
              {more.map((r) => (
                <div key={r.label} className={ui.condition}>
                  <dt>{r.label}</dt>
                  <dd>{r.value}</dd>
                </div>
              ))}
            </dl>
          )}
        </>
      )}
    </section>
  )
}
