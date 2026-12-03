import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { ExamProblem, TrendText } from './parts'

const EXAM_2025 = {
  prompt_text: '제시된 이미지를 활용하여 비대칭과 확장을 표현하시오.',
  topic: '비대칭과 확장',
  materials_text: '락킹플라이어, 당근, 삽',
  time_limit_minutes: 240,
  student_notice: '※ 실제 출제된 이미지와 다를 수 있습니다. 문제 문구와 주제물 사진은 재현 자료예요.',
  problem_image_url: null,
  materials: [
    { id: 'm1', image_url: '/mock-exam-materials/konkuk/2025/locking-pliers.webp', caption: '락킹플라이어' },
    { id: 'm2', image_url: '/mock-exam-materials/konkuk/2025/carrot.webp', caption: '당근' },
    { id: 'm3', image_url: '/mock-exam-materials/konkuk/2025/shovel.webp', caption: '삽' },
  ],
}

const html = (exam) => renderToStaticMarkup(<ExamProblem exam={exam} onZoom={() => {}} />)

describe('실기 문제 (주제물)', () => {
  it('문제 제목·문구, 주제물 3장과 이름(같은 순서), 크게 보기 버튼, 안내 문구', () => {
    const out = html(EXAM_2025)
    expect(out).toContain('비대칭과 확장')
    expect(out).toContain(EXAM_2025.prompt_text)
    const imgs = [...out.matchAll(/<img src="([^"]+)" alt="([^"]+)"/g)].map((m) => [m[1], m[2]])
    expect(imgs).toEqual(EXAM_2025.materials.map((m) => [m.image_url, m.caption]))
    expect(out.match(/aria-label="[^"]+ 크게 보기"/g)).toHaveLength(3)
    expect(out).toContain('실제 출제된 이미지와 다를 수 있습니다.')
    expect(out).toContain('제한 시간')
    // 사진이 있으면 '제시 소재' 줄과 '출제 주제' 줄은 겹치므로 빼고, 문구는 사진 아래 이름으로
    expect(out).not.toContain('제시 소재')
    expect(out).not.toContain('출제 주제')
  })

  it('주제물 사진이 없으면 기존처럼 제시 소재·원문 미등록 안내', () => {
    const out = html({ ...EXAM_2025, prompt_text: null, materials: [] })
    expect(out).toContain('실기 문제 원문이 아직 등록되지 않았어요.')
    expect(out).toContain('제시 소재')
    expect(out).not.toContain('aria-label="주제물"')
  })
})

describe('학과 카드 경향', () => {
  const trend = { tags: ['광택·반사', '보색 대비'], summary: '합격작에서는 반복적으로 관찰됩니다.' }
  it('tagsOnly면 갈색 키워드만 (회색 설명 문구 없음)', () => {
    const out = renderToStaticMarkup(<TrendText trend={trend} note="" tagsOnly />)
    expect(out).toContain('광택·반사 · 보색 대비')
    expect(out).not.toContain('반복적으로 관찰됩니다')
  })
  it('대학 상단 카드는 설명 문구 유지', () => {
    expect(renderToStaticMarkup(<TrendText trend={trend} note="" />)).toContain(
      '반복적으로 관찰됩니다',
    )
  })
})
