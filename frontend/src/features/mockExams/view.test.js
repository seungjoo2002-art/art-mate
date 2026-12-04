import { describe, expect, it } from 'vitest'
import {
  TREND_PREPARING,
  analysisView,
  canEnterUniversity,
  dataStatusBadge,
  departmentsForYear,
  examTracks,
  examYears,
  examsFor,
  liveElapsed,
  offeringFor,
  resolveChoice,
  resolveFinalPhoto,
  stagePhotos,
  tracksFor,
  universityTrend,
} from './view'

const exam = (id, year, track) => ({
  id,
  admission_year: year,
  track,
  track_label: track === 'EARLY' ? '수시' : '정시',
})

const photo = (id, stageId, status, rep, at) => ({
  id,
  stage_id: stageId,
  status,
  is_representative: rep,
  uploaded_at: at,
  created_at: '2026-01-01T00:00:00Z',
})

describe('mock exam view', () => {
  it('shows trend text, unit hint or preparing', () => {
    expect(universityTrend({ trend: { tags: ['a'], summary: 's' } })).toEqual({
      tags: ['a'],
      summary: 's',
      note: null,
    })
    const hint = universityTrend({ trend: null, selection: 'UNITS', unit_trends_available: true })
    expect(hint.note).toContain('학과별')
    expect(universityTrend({ trend: null, selection: 'UNIFIED' }).note).toBe(TREND_PREPARING)
  })

  it('labels data status', () => {
    expect(dataStatusBadge('DEMO')).toBe('시연용 임시 데이터')
    expect(dataStatusBadge('UNVERIFIED')).toBe('공식 확인 전')
    expect(dataStatusBadge('VERIFIED')).toBeNull()
  })

  it('groups exams by year and track', () => {
    const exams = [
      exam(1, 2025, 'EARLY'),
      exam(2, 2026, 'REGULAR'),
      exam(3, 2026, 'EARLY'),
      exam(4, 2026, 'REGULAR'),
    ]
    expect(examYears(exams)).toEqual([2026, 2025])
    expect(examTracks(exams, 2026)).toEqual([
      { key: 'EARLY', label: '수시' },
      { key: 'REGULAR', label: '정시' },
    ])
    expect(examsFor(exams, 2026, 'REGULAR').map((e) => e.id)).toEqual([2, 4])
  })

  it('auto-selects a single option only', () => {
    expect(resolveChoice(null, [2026])).toBe(2026)
    expect(resolveChoice(null, [2026, 2025])).toBeNull()
    expect(resolveChoice(2025, [2026, 2025])).toBe(2025)
    expect(resolveChoice(2024, [2026, 2025])).toBeNull()
  })

  it('computes live elapsed from server time (refresh-safe)', () => {
    const t = { state: 'RUNNING', elapsed_seconds: 100, server_time: '2026-12-01T00:00:00Z' }
    const now = Date.parse('2026-12-01T00:00:30Z')
    expect(liveElapsed(t, now)).toBe(130)
    expect(liveElapsed(t, now, 10_000)).toBe(140) // 기기 시계가 10초 느림
    expect(liveElapsed({ ...t, state: 'PAUSED' }, now)).toBe(100)
    expect(liveElapsed(null, now)).toBe(0)
  })

  it('orders stage photos and resolves the final photo', () => {
    const photos = [
      photo('a', 's', 'ACTIVE', false, '2026-01-01T00:00:01Z'),
      photo('b', 's', 'ACTIVE', true, '2026-01-01T00:00:02Z'),
      photo('c', 's', 'PENDING', false, null),
      photo('d', 'x', 'ACTIVE', true, '2026-01-01T00:00:00Z'),
    ]
    const finals = stagePhotos(photos, 's')
    expect(finals.map((p) => p.id)).toEqual(['b', 'a'])
    expect(resolveFinalPhoto(null, finals)).toBe('b')
    expect(resolveFinalPhoto('a', finals)).toBe('a')
    expect(resolveFinalPhoto('gone', finals)).toBe('b')
    expect(resolveFinalPhoto(null, [])).toBeNull()
  })
})

// ---------------------------------------------------------------------------- v1.5

const SEL = {
  years: [2025, 2024],
  tracks: ['EARLY', 'REGULAR'],
  departments: [
    { id: 'comm', name: '커뮤니케이션디자인학과', years: [] },
    { id: 'ind', name: '산업디자인학과', years: [2025, 2024] },
    { id: 'fine', name: '조형예술학과', years: [2025] },
  ],
  offerings: [
    { department_id: 'ind', admission_year: 2024, track: 'EARLY', demo_mapping: false, exams: [{ id: 'e24' }] },
    { department_id: 'ind', admission_year: 2025, track: 'EARLY', demo_mapping: true, exams: [{ id: 'e25' }] },
    { department_id: 'fine', admission_year: 2025, track: 'EARLY', demo_mapping: false, exams: [{ id: 'e25' }] },
  ],
}

describe('v1.5 학년도 → 학과 → 수시·정시', () => {
  it('학과는 모두 보이고 그 학년도 실기고사가 없으면 준비 중', () => {
    const d24 = departmentsForYear(SEL, 2024)
    expect(d24.map((d) => [d.name, d.available])).toEqual([
      ['커뮤니케이션디자인학과', false],
      ['산업디자인학과', true],
      ['조형예술학과', false],
    ])
    expect(departmentsForYear(SEL, null).every((d) => !d.available)).toBe(true)
  })

  it('공통 실기 학과는 같은 실기고사로 연결되고 학년도별로 다르다', () => {
    expect(offeringFor(SEL, 'ind', 2025, 'EARLY').exams[0].id).toBe('e25')
    expect(offeringFor(SEL, 'fine', 2025, 'EARLY').exams[0].id).toBe('e25')
    expect(offeringFor(SEL, 'ind', 2024, 'EARLY').exams[0].id).toBe('e24')
    expect(offeringFor(SEL, 'comm', 2024, 'EARLY')).toBeNull()
  })

  it('수시·정시 둘 다 보여 주고 데이터 없는 정시는 준비 중', () => {
    expect(tracksFor(SEL, 'ind', 2024)).toEqual([
      { key: 'EARLY', label: '수시', available: true },
      { key: 'REGULAR', label: '정시', available: false },
    ])
  })

  it('준비 중 대학은 들어갈 수 없다', () => {
    expect(canEnterUniversity({ exam_data: 'AVAILABLE' })).toBe(true)
    expect(canEnterUniversity({ exam_data: 'PREPARING' })).toBe(false)
  })
})

describe('v1.5 합격작 비교 분석 상태', () => {
  const st = (status, extra = {}) => ({ enabled: true, status, reason: null, can_request: false, ...extra })

  it('요청 가능·동의 필요·분석 중·실패·완료', () => {
    expect(analysisView(st('NOT_REQUESTED', { can_request: true })).action).toBe('request')
    expect(analysisView(st('CONSENT_REQUIRED', { reason: 'NOT_CONSENTED' })).action).toBe('consent')
    const minor = analysisView(st('CONSENT_REQUIRED', { reason: 'PROVIDER_AGE_RESTRICTED' }))
    expect(minor.action).toBeNull()
    expect(minor.text).toContain('만 18세 미만')
    expect(analysisView(st('RUNNING')).polling).toBe(true)
    expect(analysisView(st('QUEUED')).tone).toBe('progress')
    const failed = analysisView(st('FAILED', { reason: 'IMAGE_QUALITY', can_request: true }))
    expect(failed.tone).toBe('error')
    expect(failed.action).toBe('request')
    expect(failed.text).toContain('사진')
    expect(analysisView(st('READY')).tone).toBe('ready')
    expect(analysisView(st('STALE', { reason: 'FINAL_PHOTO_CHANGED' })).text).toContain('바뀌어')
    // 무료 시연 환경: 학생 작품은 보내지 않음 / 할당량 소진
    expect(analysisView(st('FAILED', { reason: 'FREE_TIER_STUDENT_BLOCKED' })).text).toContain('보내지 않아요')
    expect(analysisView(st('FAILED', { reason: 'AI_QUOTA_EXHAUSTED', can_request: true })).text).toContain('내일')
  })

  it('학생 화면 문구에 점수·수치가 없다', () => {
    for (const s of ['PREPARING', 'UNAVAILABLE', 'NOT_SUBMITTED', 'NOT_REQUESTED', 'QUEUED', 'FAILED', 'STALE']) {
      const { text } = analysisView(st(s))
      expect(text).not.toMatch(/점수|%|유사도|합격 가능|순위/)
    }
  })
})

describe('합격작 비교 글 하이라이트', () => {
  it('긴 용어를 먼저 맞추고 문장마다 두 개까지만 칠한다', async () => {
    const { highlightTerms } = await import('./view')
    const parts = highlightTerms('명암 대비가 강하고 대각선 구도로 배치해 광택을 살렸어요.')
    expect(parts.filter((p) => p.hl).map((p) => p.text)).toEqual(['명암 대비', '대각선 구도'])
    expect(parts.map((p) => p.text).join('')).toBe(
      '명암 대비가 강하고 대각선 구도로 배치해 광택을 살렸어요.',
    )
  })

  it('같은 용어는 한 번만, 용어가 없으면 문장 그대로', async () => {
    const { highlightTerms } = await import('./view')
    expect(highlightTerms('광택과 광택').filter((p) => p.hl)).toHaveLength(1)
    expect(highlightTerms('잘 그렸어요.')).toEqual([{ text: '잘 그렸어요.', hl: false }])
  })
})
