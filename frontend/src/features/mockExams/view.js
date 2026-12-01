// 실기 모의고사 화면 계산 (순수 함수, view.test.js)

export const TREND_PREPARING = '합격작 경향 분석 준비 중'

export const UNIT_KIND_LABELS = {
  DEPARTMENT: '학과별 실기',
  GROUP: '공동 실기 그룹',
  COLLEGE: '학부 단위 실기',
  UNIFIED: '통합 실기',
}

/** 데이터 상태 배지 (VERIFIED는 배지 없음) */
export function dataStatusBadge(status) {
  if (status === 'DEMO') return '시연용 임시 데이터'
  if (status === 'UNVERIFIED') return '공식 확인 전'
  return null
}

/** 대학 카드의 경향 문구: 태그 + 문장, 없으면 준비 중 */
export function universityTrend(card) {
  if (card.trend) return { tags: card.trend.tags, summary: card.trend.summary, note: null }
  if (card.selection === 'UNITS' && card.unit_trends_available) {
    return { tags: [], summary: null, note: '학과를 고르면 학과별 합격작 경향을 볼 수 있어요' }
  }
  return { tags: [], summary: null, note: TREND_PREPARING }
}

/** 실기 문제 목록의 학년도 (최신 먼저) */
export function examYears(exams) {
  return [...new Set(exams.map((e) => e.admission_year))].sort((a, b) => b - a)
}

const TRACK_ORDER = ['EARLY', 'REGULAR']

/** 그 학년도의 전형 (수시 먼저) */
export function examTracks(exams, year) {
  const tracks = new Map()
  for (const e of exams) if (e.admission_year === year) tracks.set(e.track, e.track_label)
  return TRACK_ORDER.filter((t) => tracks.has(t)).map((t) => ({ key: t, label: tracks.get(t) }))
}

export const examsFor = (exams, year, track) =>
  exams.filter((e) => e.admission_year === year && e.track === track)

/** 고른 값이 목록에 없으면: 선택지가 하나뿐이면 그것 (불필요한 단계 줄이기), 아니면 null */
export function resolveChoice(value, options) {
  if (value != null && options.includes(value)) return value
  return options.length === 1 ? options[0] : null
}

/** 서버 타이머 → 지금 경과 초 (RUNNING이면 server_time 이후 흐른 시간을 더함). offsetMs = 서버 − 기기 */
export function liveElapsed(timer, nowMs, offsetMs = 0) {
  if (!timer) return 0
  let elapsed = timer.elapsed_seconds ?? 0
  if (timer.state === 'RUNNING') {
    elapsed += Math.max(0, Math.floor((nowMs + offsetMs - Date.parse(timer.server_time)) / 1000))
  }
  return elapsed
}

const shownAt = (p) => Date.parse(p.uploaded_at ?? p.created_at)

/** 이 단계의 업로드 완료 사진 (대표 먼저, 그다음 올린 순서) */
export function stagePhotos(photos, stageId) {
  return photos
    .filter((p) => p.stage_id === stageId && p.status === 'ACTIVE')
    .sort(
      (a, b) =>
        Number(b.is_representative) - Number(a.is_representative) || shownAt(a) - shownAt(b),
    )
}

/** 최종 완성작: 고른 사진이 아직 완성 단계에 있으면 그것, 아니면 완성 단계 대표(첫) 사진 */
export function resolveFinalPhoto(selectedId, finalPhotos) {
  if (selectedId && finalPhotos.some((p) => p.id === selectedId)) return selectedId
  return finalPhotos[0]?.id ?? null
}

/** "2026학년도 정시" */
export const examYearTrack = (e) => `${e.admission_year}학년도 ${e.track_label}`

/** "건국대학교 (서울캠퍼스)" */
export const universityName = (u) => (u.campus ? `${u.name} (${u.campus})` : u.name)

/** 240 → "4시간" */
export function formatLimit(minutes) {
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  if (!h) return `${m}분`
  return m ? `${h}시간 ${m}분` : `${h}시간`
}
