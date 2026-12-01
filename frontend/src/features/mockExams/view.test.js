import { describe, expect, it } from 'vitest'
import {
  TREND_PREPARING,
  dataStatusBadge,
  examTracks,
  examYears,
  examsFor,
  liveElapsed,
  resolveChoice,
  resolveFinalPhoto,
  stagePhotos,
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
