import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { ImageOff, School, X } from 'lucide-react'
import { dataStatusBadge, formatLimit, universityTrend } from '../view'
import styles from '../MockExam.module.css'
import { universityLogoSrc } from '../universityLogos'

/**
 * 대학 로고 (v1.6.3): 사용 승인된 로고만 표시, 없거나 못 불러오면 기본 대학 아이콘 (가짜 로고 없음).
 * 로고마다 여백이 달라 정사각 사본을 같은 크기 상자 안에 맞춘다 (찌그러뜨리지 않음, 원본 색 그대로).
 */
export function UniversityLogo({ university, size = 44 }) {
  const [failed, setFailed] = useState(false)
  const box = { width: size, height: size }
  const src = universityLogoSrc(university)
  if (!src || failed) {
    return (
      <span className={styles.logo} style={box} aria-hidden>
        <School size={Math.round(size * 0.55)} />
      </span>
    )
  }
  return (
    <img
      className={`${styles.logo} ${styles.logoImage}`}
      style={box}
      src={src}
      alt=""
      aria-hidden
      loading="lazy"
      decoding="async"
      onError={() => setFailed(true)}
    />
  )
}

/** 시연용·공식 확인 전 표시 (공식 확인된 데이터는 표시 없음) */
export function StatusBadge({ status }) {
  const label = dataStatusBadge(status)
  if (!label) return null
  return (
    <span className={`${styles.status} ${status === 'DEMO' ? styles.demo : ''}`}>{label}</span>
  )
}

/**
 * 합격작 경향: 태그 · 태그 + 한두 문장 (수치·그래프 없음).
 * v1.5: 시연용 예시 문구는 작은 '시연용 예시' 표시, 실제 분석은 근거(예: 글로컬캠퍼스 수시 합격작 기준)
 */
export function TrendText({ trend, note, showBasis = false, tagsOnly = false }) {
  if (!trend) return <p className={styles.trendNote}>{note}</p>
  return (
    <div className={styles.trend}>
      {trend.tags?.length > 0 && (
        <p className={styles.trendTags}>
          {trend.tags.join(' · ')}
          {trend.is_demo && <span className={styles.demoTag}>시연용 예시</span>}
        </p>
      )}
      {!tagsOnly && trend.summary && <p className={styles.trendSummary}>{trend.summary}</p>}
      {showBasis && trend.basis && !trend.is_demo && (
        <p className={styles.sourceNote}>{trend.basis} 기준</p>
      )}
    </div>
  )
}

export function UniversityTrend({ card, showBasis = false }) {
  const t = universityTrend(card)
  return <TrendText trend={t.note ? null : t} note={t.note} showBasis={showBasis} />
}

/** 제시 소재·문제 이미지 크게 보기 (공개 이미지 주소). 바탕·닫기·Esc로 닫음 */
export function ImageLightbox({ image, onClose }) {
  useEffect(() => {
    if (!image) return undefined
    const onKey = (e) => e.key === 'Escape' && onClose()
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = overflow
      window.removeEventListener('keydown', onKey)
    }
  }, [image, onClose])
  if (!image) return null
  return createPortal(
    <div
      className={styles.lightbox}
      role="dialog"
      aria-modal="true"
      aria-label={image.alt}
      onClick={onClose}
    >
      <button type="button" className={styles.lightboxClose} onClick={onClose} aria-label="닫기" autoFocus>
        <X size={24} aria-hidden />
      </button>
      <img src={image.url} alt={image.alt} className={styles.lightboxImage} />
      {image.caption && <p className={styles.lightboxCaption}>{image.caption}</p>}
    </div>,
    document.body,
  )
}

/** 긴 안내 문구: 첫 문장 한 줄 + '자세히'로 나머지 펼치기 (한 문장이면 그대로) */
function FoldedNotice({ text }) {
  const [open, setOpen] = useState(false)
  const clean = text.replace(/^[※*\s]+/, '')
  const cut = clean.search(/[.!?](\s|$)/)
  const first = cut >= 0 ? clean.slice(0, cut + 1) : clean
  const rest = clean.slice(first.length).trim()
  return (
    <p className={styles.sourceNote}>
      {first}
      {rest && open && ` ${rest}`}
      {rest && (
        <button
          type="button"
          className={styles.noticeToggle}
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? '접기' : '자세히'}
        </button>
      )}
    </p>
  )
}

/** 주제물 사진 한 장: 비율 유지(contain), 못 불러오면 이름만 남김 */
function MaterialFigure({ img, onZoom }) {
  const [failed, setFailed] = useState(false)
  return (
    <li className={styles.material}>
      {failed ? (
        <span
          className={styles.materialBox}
          role="img"
          aria-label={`${img.alt} (이미지를 불러오지 못했어요)`}
        >
          <ImageOff size={22} aria-hidden />
        </span>
      ) : (
        <button
          type="button"
          className={styles.materialBox}
          onClick={() => onZoom(img)}
          aria-label={`${img.alt} 크게 보기`}
        >
          <img src={img.url} alt={img.alt} loading="lazy" onError={() => setFailed(true)} />
        </button>
      )}
      {img.caption && <span className={styles.materialName}>{img.caption}</span>}
    </li>
  )
}

/**
 * 실기 문제 내용 (상세 화면·응시 중 다시 보기 공용). 확인된 항목만 보여 줌.
 * hideTime: 제한 시간을 위에서 이미 보여 줄 때 (문제 상세).
 * showTitle=false: 바깥 카드가 이미 제목을 보여 줄 때 (응시 화면) 제목 반복 안 함.
 * 주제물은 가로 3열로 나란히 (모바일 포함), 누르면 이름과 함께 크게 보기. 안내 문구는 사진 아래.
 */
export function ExamProblem({ exam, onZoom, showTitle = true, hideTime = false }) {
  const materials = exam.materials.map((m, i) => ({
    id: m.id,
    url: m.image_url,
    alt: m.caption || `주제물 이미지 ${i + 1}`,
    caption: m.caption,
  }))
  const rows = [
    ['출제 주제', exam.topic && !exam.prompt_text ? exam.topic : null],
    ['제시 소재', materials.length ? null : exam.materials_text],
    ['출제 조건', exam.conditions],
    ['제한 시간', !hideTime && exam.time_limit_minutes ? formatLimit(exam.time_limit_minutes) : null],
    ['사용 가능 재료', exam.allowed_materials],
    ['용지 규격', exam.paper_size],
  ].filter(([, v]) => v)
  return (
    <div className={styles.problem}>
      {showTitle && exam.topic && exam.prompt_text && (
        <p className={styles.problemTitle}>{exam.topic}</p>
      )}
      {exam.prompt_text ? (
        <p className={styles.prompt}>{exam.prompt_text}</p>
      ) : (
        <p className={styles.muted}>실기 문제 원문이 아직 등록되지 않았어요.</p>
      )}
      {exam.problem_image_url && (
        <button
          type="button"
          className={styles.imageButton}
          onClick={() =>
            onZoom({ url: exam.problem_image_url, alt: '실기 문제 이미지', caption: null })
          }
          aria-label="실기 문제 이미지 크게 보기"
        >
          <img src={exam.problem_image_url} alt="실기 문제 이미지" loading="lazy" />
        </button>
      )}
      {materials.length > 0 && (
        <ul className={styles.materials} aria-label="주제물">
          {materials.map((img) => (
            <MaterialFigure key={img.id} img={img} onZoom={onZoom} />
          ))}
        </ul>
      )}
      {exam.student_notice && <FoldedNotice text={exam.student_notice} />}
      {rows.length > 0 && (
        <dl className={styles.facts}>
          {rows.map(([k, v]) => (
            <div key={k} className={styles.fact}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  )
}
