import { describe, expect, it } from 'vitest'
import { UNIVERSITY_LOGOS, universityLogoSrc } from './universityLogos'

const NINE = ['konkuk', 'khu', 'kookmin', 'dankook-jukjeon', 'seoultech', 'snu', 'sookmyung', 'ewha', 'cau']

describe('v1.6.3 대학 로고 매핑', () => {
  it('9개 대학 모두 한 곳에서 매핑된다', () => {
    expect(Object.keys(UNIVERSITY_LOGOS).sort()).toEqual([...NINE].sort())
  })
  it('사용 허락된 9개 대학은 운영에서도 로고 사본 경로 (2026-12-03 운영자 확인)', () => {
    for (const slug of NINE) {
      expect(UNIVERSITY_LOGOS[slug].rightsConfirmed).toBe(true)
      expect(universityLogoSrc({ slug, logo_url: null }, { allowPreview: false })).toBe(
        `/university-logos/${slug}.png`,
      )
    }
  })
  it('로컬 미리보기에서는 로고 사본 경로', () => {
    expect(universityLogoSrc({ slug: 'konkuk' }, { allowPreview: true })).toBe(
      '/university-logos/konkuk.png',
    )
  })
  it('매핑이 없으면 기존 logo_url, 그것도 없으면 null', () => {
    expect(universityLogoSrc({ slug: 'unknown', logo_url: null }, { allowPreview: true })).toBeNull()
    expect(universityLogoSrc({ slug: 'unknown', logo_url: '/x.png' })).toBe('/x.png')
  })
})
