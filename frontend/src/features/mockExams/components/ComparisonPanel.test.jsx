import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import ComparisonPanel, { StepBody } from './ComparisonPanel'

// v1.7 합격작 비교 말풍선: 키워드 · 항목 · 자세히 보기. 새 결과(sections 항목)와 기존 결과(글만) 모두
const TEXT = {
  common_traits: '합격작들은 보색 대비를 썼습니다. 금속 재질을 살렸습니다. 사선 구도가 많습니다.',
  similarities: '내 작품도 주황과 파랑이 맞닿아 있습니다. 사선 배치가 보입니다. 명암도 뚜렷합니다.',
  differences: '금속의 명암 대비가 약합니다. 반사광이 적습니다. 그림자가 흐립니다.',
  suggestions: '반사광을 밝게 그려 보세요. 그림자를 진하게 해 보세요. 주제부를 키워 보세요.',
  basis: '같은 실기고사의 합격작과 비교했어요.',
}

const SECTIONS = {
  traits: {
    keywords: ['보색 대비', '금속 재질감', '대각선 구도'],
    items: [
      { title: '색상 대비', description: '주황과 청색으로 난색·한색 대비를 강조했어요.', actions: [] },
      { title: '재질 표현', description: '금속 광택과 유채색 소재를 구분했어요.', actions: [] },
    ],
  },
  strengths: {
    keywords: ['난색·한색 대비'],
    items: [
      {
        title: '선명한 색상 대비',
        observation: '주황 원통과 파란 형태가 맞닿아 있어요.',
        common_point: '합격작과 비슷한 색상 대비예요.',
        actions: [],
      },
    ],
  },
  improve: {
    keywords: ['명암 대비 강화', '반사광 강조'],
    items: [
      {
        title: '금속 명암',
        observation: '금속의 명암 대비가 덜 두드러져요.',
        actions: ['반사광과 그림자를 분명하게 표현해 보세요.', '중앙 주제물의 명암을 강조해 보세요.'],
      },
    ],
    strengths_to_keep: [
      { title: '회전 흐름', description: '초록 띠와 곡선의 흐름은 유지해도 좋아요.', actions: [] },
    ],
  },
}

const step = (kind, section, extra = {}) => ({ kind, section, ...extra })
// 형광펜(<mark>)이 미술 용어를 감싸므로 글자만 비교할 때는 태그를 걷어 낸다
const plain = (html) => html.replace(/<[^>]+>/g, '')
const body = (s, open = false) => renderToStaticMarkup(<StepBody step={s} open={open} />)

describe('합격작 비교 단계별 본문', () => {
  it('1단계 새 결과: 키워드 칩과 굵은 소제목 + 짧은 설명, 원래 글은 자세히 보기에서만', () => {
    const s = step('traits', SECTIONS.traits, { text: TEXT.common_traits })
    const out = body(s)
    expect(out).toContain('aria-label="핵심 키워드"')
    for (const k of SECTIONS.traits.keywords) expect(out).toContain(k)
    expect(out).toContain('색상 대비')
    expect(plain(out)).not.toContain('금속 재질을 살렸습니다')
    const opened = plain(body(s, true))
    expect(opened).toContain('자세한 설명')
    expect(opened).toContain('금속 재질을 살렸습니다')
  })

  it('2단계: 체크 소제목 · 학생 작품 근거 · 합격작과 닮은 점', () => {
    const out = body(step('strengths', SECTIONS.strengths, { text: TEXT.similarities }))
    expect(out).toContain('선명한 색상 대비')
    expect(plain(out)).toContain('주황 원통과 파란 형태가 맞닿아 있어요.')
    expect(out).toContain('합격작과 비슷한 색상 대비예요.')
  })

  it('3단계: 보완할 부분 → 이렇게 개선해 보세요(행동 목록) → 유지하면 좋은 강점', () => {
    const out = body(
      step('improve', SECTIONS.improve, {
        differences: TEXT.differences,
        suggestions: TEXT.suggestions,
      }),
    )
    const order = ['보완할 부분', '이렇게 개선해 보세요', '유지하면 좋은 강점'].map((t) =>
      out.indexOf(t),
    )
    expect(order.every((i) => i >= 0)).toBe(true)
    expect([...order].sort((a, b) => a - b)).toEqual(order)
    expect(out.match(/<li>/g)).toHaveLength(2) // 개선 행동 2개
    expect(out).toContain('회전 흐름')
  })

  it('기존 결과(키워드만, 항목 없음): 원래 글을 두 문장씩, 펼치면 전체 · 키워드는 분석된 이름만', () => {
    const legacy = { keywords: ['강한 명암 대비'], items: [] }
    const s = step('traits', legacy, { text: TEXT.common_traits })
    const out = body(s)
    expect(out).toContain('강한 명암 대비')
    expect(out).toContain('합격작들은')
    expect(plain(out)).not.toContain('사선 구도가 많습니다')
    expect(plain(body(s, true))).toContain('사선 구도가 많습니다')
    expect(out).not.toContain('자세한 설명')
  })

  it('기존 결과 3단계: 차이점은 보완할 부분, 개선 방향은 흰 상자 목록 (새 소제목을 꾸며내지 않음)', () => {
    const out = body(
      step('improve', null, { differences: TEXT.differences, suggestions: TEXT.suggestions }),
    )
    expect(out).toContain('보완할 부분')
    expect(out).toContain('이렇게 개선해 보세요')
    expect(out).not.toContain('유지하면 좋은 강점')
    expect(out).not.toContain('aria-label="핵심 키워드"') // 근거 키워드가 없으면 칩 없음
  })

  it('잘한 점 항목이 없으면(공통점 확인 안 됨) 기존 글 그대로', () => {
    const out = body(step('strengths', { keywords: [], items: [] }, { text: TEXT.similarities }))
    expect(plain(out)).toContain('내 작품도 주황과 파랑이')
    expect(out).not.toContain('<svg') // 체크 소제목 없음
  })
})

describe('합격작 비교 패널', () => {
  const attempt = (feedback) => ({
    id: 'a1',
    comparison: { enabled: true, status: 'READY', reason: null, can_request: false },
    feedback,
  })
  const panel = (fb) =>
    renderToStaticMarkup(
      <MemoryRouter>
        <ComparisonPanel attempt={attempt(fb)} onChanged={() => {}} />
      </MemoryRouter>,
    )

  it('세 단계 진행 표시·첫 단계 고양이 말풍선·자세히 보기·다음·전문 보기·AI 안내 유지', () => {
    const out = panel({ ...TEXT, sections: SECTIONS })
    for (const t of ['합격작 특징', '잘한 점', '더 좋아지려면', '합격작들은 이랬어요']) {
      expect(out).toContain(t)
    }
    expect(out).toContain('자세히 보기')
    expect(out).toContain('다음')
    expect(out).toContain('전문 보기')
    expect(out).toContain('AI 분석이라 틀릴 수 있어요.')
  })

  it('sections가 없는 예전 응답도 그대로 보인다', () => {
    const out = panel({ ...TEXT })
    expect(plain(out)).toContain('합격작들은 보색 대비를 썼습니다.')
    expect(out).toContain('자세히 보기')
  })

  it('학생 화면에 점수·수치 표현이 없다', () => {
    const out = panel({ ...TEXT, sections: SECTIONS })
    expect(out).not.toMatch(/점수|백분위|합격\s*확률|유사도|gpt|openai/i)
  })
})
