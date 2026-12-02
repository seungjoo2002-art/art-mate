// v1.6.3 대학 로고 매핑 (한 곳에서 관리). 키 = 대학 slug (API university.slug)
//
// 파일: frontend/public/university-logos/<slug>.png — 원본(campus-logo/)에서
// backend/scripts/prepare_university_logos.py로 만든 112px 정사각 사본 (Git·운영 배포 제외).
//
// rightsConfirmed: 대학 UI(교표)는 상표·사용 승인 대상이다. 해당 대학의 사용 승인을 확인한 경우에만 true.
// false면 운영에서 기본 대학 아이콘을 쓴다 (로컬 디자인 확인은 VITE_UNIVERSITY_LOGO_PREVIEW=true).
// 로고는 대학 식별용이며 제휴·인증을 뜻하지 않는다.
export const UNIVERSITY_LOGOS = {
  konkuk: { file: 'konkuk.png', rightsConfirmed: false },
  khu: { file: 'khu.png', rightsConfirmed: false },
  kookmin: { file: 'kookmin.png', rightsConfirmed: false },
  'dankook-jukjeon': { file: 'dankook-jukjeon.png', rightsConfirmed: false },
  seoultech: { file: 'seoultech.png', rightsConfirmed: false },
  snu: { file: 'snu.png', rightsConfirmed: false },
  sookmyung: { file: 'sookmyung.png', rightsConfirmed: false },
  ewha: { file: 'ewha.png', rightsConfirmed: false },
  cau: { file: 'cau.png', rightsConfirmed: false },
}

const preview = () => import.meta.env.VITE_UNIVERSITY_LOGO_PREVIEW === 'true'

/** 화면에 쓸 로고 주소. 사용 승인 전(운영)이나 매핑이 없으면 null → 기본 아이콘 */
export function universityLogoSrc(university, { allowPreview = preview() } = {}) {
  const entry = university?.slug ? UNIVERSITY_LOGOS[university.slug] : null
  if (entry && (entry.rightsConfirmed || allowPreview)) return `/university-logos/${entry.file}`
  return university?.logo_url || null
}
