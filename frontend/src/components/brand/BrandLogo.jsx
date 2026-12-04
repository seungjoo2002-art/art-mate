import logo from '../../assets/brand/artmate-logo.png'

/**
 * ART MATE 서비스 로고 (주황 둥근 사각형 + 고양이가 매달린 흰 A, 워드마크 없음).
 * 원본: 운영자가 준 SVG → backend/scripts/prepare_brand_icons.py로 만든 사본 한 곳만 쓴다
 * (favicon·홈 화면 아이콘도 같은 스크립트). 정사각형 비율 그대로, 장식이면 alt 없음.
 */
export default function BrandLogo({ size, className, alt = '' }) {
  return (
    <img
      className={className}
      src={logo}
      width={size}
      height={size}
      alt={alt}
      draggable={false}
      decoding="async"
    />
  )
}
