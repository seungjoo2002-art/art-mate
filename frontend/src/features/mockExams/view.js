import { SAFETY_MESSAGES } from '../aiSafety/messages'
// 실기 모의고사 화면 계산 (순수 함수, view.test.js)

/** 실기 모의고사 바로가기 색 (연습 탭·홈 바로 시작 카드가 같이 씀) */
export const MOCK_EXAM_PAINT = '#6aaa82'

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
  if (card.trend) return { ...card.trend, note: null }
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
export const universityName = (u) => (u.campus ? `${u.name}(${u.campus})` : u.name)

/** 240 → "4시간" */
export function formatLimit(minutes) {
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  if (!h) return `${m}분`
  return m ? `${h}시간 ${m}분` : `${h}시간`
}

// ---------------------------------------------------------------------------- v1.5 선택 순서

const TRACK_LABELS = { EARLY: '수시', REGULAR: '정시' }

/** 그 학년도·학과(통합 실기면 null)·전형의 실기 문제 묶음 */
export function offeringFor(selection, departmentId, year, track) {
  return (
    selection.offerings.find(
      (o) =>
        (o.department_id ?? null) === (departmentId ?? null) &&
        o.admission_year === year &&
        o.track === track,
    ) ?? null
  )
}

/** 학년도를 고른 뒤 학과 목록: 모든 학과를 보여 주고 그 학년도 실기고사가 없으면 준비 중 */
export function departmentsForYear(selection, year) {
  return selection.departments.map((d) => ({
    ...d,
    available: year != null && d.years.includes(year),
  }))
}

/** 학과 카드의 수시·정시 버튼: 둘 다 보여 주고 데이터가 없는 전형은 준비 중(선택 불가) */
export function tracksFor(selection, departmentId, year) {
  return TRACK_ORDER.map((t) => ({
    key: t,
    label: TRACK_LABELS[t],
    available: Boolean(offeringFor(selection, departmentId, year, t)),
  }))
}

/** 대학 카드에서 바로 실기고사로 갈 수 있는지 (준비 중 대학은 안내만) */
export const canEnterUniversity = (card) => card.exam_data === 'AVAILABLE'

// ---------------------------------------------------------------------------- v1.5 비교 분석 상태

const REASON_TEXT = {
  ...SAFETY_MESSAGES,
  NOT_CONSENTED: '합격작 비교 분석을 받으려면 외부 AI(OpenAI) 이미지 전송 동의가 필요해요.',
  PROVIDER_AGE_RESTRICTED:
    'AI 서비스 이용 조건에 따라 만 18세 미만은 지금은 합격작 비교 분석을 이용할 수 없어요.',
  TEEN_NOT_ENABLED: '만 19세 미만 학생의 외부 AI 기능은 보호자 동의 확인 방식을 준비 중이라 잠시 쉬고 있어요. 응시·제출·아카이브는 그대로 쓸 수 있어요.',
  UNDER_14_BLOCKED: '만 14세 미만은 지금은 이용할 수 없어요.',
  GUARDIAN_PENDING: '보호자 확인을 기다리고 있어요.',
  FINAL_PHOTO_CHANGED: '제출한 완성작 사진이 바뀌어 이전 분석 결과를 보여 주지 않아요.',
  AI_BUDGET_EXCEEDED: '이번 달 AI 분석 운영 한도에 도달해 지금은 분석할 수 없어요. 다음 달에 다시 시도해 주세요.',
  IMAGE_QUALITY: '사진이 흐리거나 너무 어둡거나 밝아요. 작품 전체를 밝은 곳에서 다시 찍어 올려 주세요.',
  SOURCE_URL_EXPIRED: '사진을 가져오지 못했어요. 다시 요청해 주세요.',
  FREE_TIER_STUDENT_BLOCKED:
    '지금은 시연 환경(무료 AI)이라 학생 작품을 외부 AI로 보내지 않아요. 정식 서비스가 열리면 분석을 받을 수 있어요.',
  AI_QUOTA_EXHAUSTED: '오늘 사용할 수 있는 AI 분석량을 모두 썼어요. 내일 다시 시도해 주세요.',
}

/**
 * 비교 분석 영역 표시 (점수·수치 없음)
 * → { tone: 'info'|'progress'|'error'|'ready', text, action: 'request'|'consent'|null, polling }
 */
export function analysisView(comparison) {
  const { status, reason, can_request: canRequest } = comparison
  switch (status) {
    case 'PREPARING':
      return { tone: 'info', text: '합격작 비교 분석은 준비 중이에요.', action: null, polling: false }
    case 'UNAVAILABLE':
      return {
        tone: 'info',
        text: '이 실기고사는 합격작 분석 데이터를 준비 중이에요.',
        action: null,
        polling: false,
      }
    case 'NOT_SUBMITTED':
      return {
        tone: 'info',
        text: '완성작을 제출하면 합격작과 비교한 피드백을 받을 수 있어요.',
        action: null,
        polling: false,
      }
    case 'CONSENT_REQUIRED':
      return {
        tone: 'info',
        text: REASON_TEXT[reason] ?? REASON_TEXT.NOT_CONSENTED,
        action: reason === 'NOT_CONSENTED' || !reason ? 'consent' : null,
        polling: false,
      }
    case 'NOT_REQUESTED':
      return {
        tone: 'info',
        text: '같은 실기고사 합격작들과 내 완성작을 비교해 공통점·차이점·개선 방향을 글로 알려 드려요.',
        action: 'request',
        polling: false,
      }
    case 'QUEUED':
      // v1.6.2 단계 표시: 대기(분석 서버 준비) → 분석 중. 화면을 나가도 서버에서 계속되고 끝나면 알림
      return {
        tone: 'progress',
        step: 1,
        text: '합격작과 비교하고 있어요 · 1/2 분석 준비 중. 보통 1분 안팎 걸려요. 이 화면을 나가도 분석은 계속되고, 끝나면 알림으로 알려 드려요.',
        action: null,
        polling: true,
      }
    case 'RUNNING':
      return {
        tone: 'progress',
        step: 2,
        text: '합격작과 비교하고 있어요 · 2/2 작품을 살펴보는 중. 이 화면을 나가도 분석은 계속되고, 끝나면 알림으로 알려 드려요.',
        action: null,
        polling: true,
      }
    case 'FAILED':
      return {
        tone: 'error',
        text: REASON_TEXT[reason] ?? '분석을 완료하지 못했어요. 다시 시도해 주세요.',
        action: canRequest ? 'request' : null,
        polling: false,
      }
    case 'STALE':
      return {
        tone: 'info',
        text: REASON_TEXT[reason] ?? '완성작이 바뀌었어요. 다시 분석을 요청해 주세요.',
        action: canRequest ? 'request' : null,
        polling: false,
      }
    case 'READY':
      return { tone: 'ready', text: null, action: null, polling: false }
    default:
      return { tone: 'info', text: '합격작 비교 분석은 준비 중이에요.', action: null, polling: false }
  }
}

// ---------------------------------------------------------------------------- 합격작 비교 글 하이라이트

/** 비교 글에서 칠할 미술 용어 (긴 말부터 맞춤). 출제 소재 이름은 넣지 않는다 */
export const ART_TERMS = [
  '명암 대비',
  '보색 대비',
  '한난 대비',
  '색상 대비',
  '대각선 구도',
  '대각선',
  '구도',
  '명암',
  '보색',
  '원근',
  '공간감',
  '양감',
  '질감',
  '광택',
  '반사광',
  '반사',
  '하이라이트',
  '금속',
  '무채색',
  '유채색',
  '채도',
  '배색',
  '주조색',
  '비대칭',
  '확장',
  '리듬',
  '흐름',
  '움직임',
  '시선',
  '여백',
  '주제부',
  '비례',
  '겹침',
  '단면',
  '나선',
  '물방울',
  '튀김',
]

const TERM_RE = new RegExp(`(${[...ART_TERMS].sort((a, b) => b.length - a.length).join('|')})`, 'g')

/**
 * 문장 → [{ text, hl }] 조각. 미술 용어를 문장마다 앞에서부터 최대 limit개만 칠한다
 * (너무 많이 칠하면 강조가 안 되므로). 같은 용어가 다시 나오면 두 번 칠하지 않는다.
 */
export function highlightTerms(sentence, limit = 2) {
  const parts = []
  const used = new Set()
  let last = 0
  for (const m of sentence.matchAll(TERM_RE)) {
    if (used.size >= limit) break
    if (used.has(m[0])) continue
    used.add(m[0])
    if (m.index > last) parts.push({ text: sentence.slice(last, m.index), hl: false })
    parts.push({ text: m[0], hl: true })
    last = m.index + m[0].length
  }
  if (last < sentence.length) parts.push({ text: sentence.slice(last), hl: false })
  return parts
}
