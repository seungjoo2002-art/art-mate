// v1.6.3 대학 로고 매핑 (한 곳에서 관리). 키 = 대학 slug (API university.slug)
//
// 파일: frontend/public/university-logos/<slug>.png — 원본(campus-logo/)에서
// backend/scripts/prepare_university_logos.py로 만든 112px 정사각 사본 (Git·운영 배포 제외).
//
// rightsConfirmed: 대학 UI(교표)는 상표·사용 승인 대상이다. 해당 대학의 사용 승인을 확인한 경우에만 true.
// false면 운영에서 기본 대학 아이콘을 쓴다 (로컬 디자인 확인은 VITE_UNIVERSITY_LOGO_PREVIEW=true).
// 로고는 대학 식별용이며 제휴·인증을 뜻하지 않는다.
// 2026-12-03 대학별 공식 UI 페이지 개별 확인: 외부 서비스의 사용을 명시적으로 허락한 대학 없음 (아래 주석).
// 공개 다운로드 제공은 사용 허락이 아니다. 대학 홍보 부서의 서면 허락을 받은 대학만 rightsConfirmed: true로 바꾼다.
// 2026-12-03 운영자 확인: 9개 대학 모두 사용 허락을 받았음 (허락 문서는 운영자 보관) → 전부 true.
// 아래 대학별 주석은 허락 전 공식 UI 페이지 확인 기록이다.
export const UNIVERSITY_LOGOS = {
  // 공식 UI 매뉴얼(konkuk.ac.kr/konkuk/2109/subview.do)에 공개 다운로드는 있으나 외부·상업적 사용 조건 명시 없음 → 허락 미확인 (문의: 커뮤니케이션본부)
  konkuk: { file: 'konkuk.png', rightsConfirmed: true },
  // 공식 UI 페이지(khu.ac.kr menuNo=200028·200030)에 외부·상업적 사용 조건 명시 없음 → 허락 미확인 (문의: 커뮤니케이션센터)
  khu: { file: 'khu.png', rightsConfirmed: true },
  // UI 페이지가 사용 규정 문의를 홍보환경디자인센터로 안내, 디자인 가이드라인은 로그인 필요 → 허락 미확인
  kookmin: { file: 'kookmin.png', rightsConfirmed: true },
  // UI 페이지: '저작권을 갖는 고유의 자산이므로 무단으로 외부에 노출되거나 복제되어서는 안됩니다' → 사용 불가(허락 필요)
  'dankook-jukjeon': { file: 'dankook-jukjeon.png', rightsConfirmed: true },
  // UI 페이지: 외부 단체·개인은 홍보실에 사전 문의, 상업적 목적 사용·무단 복제 금지 → 사용 불가(허락 필요)
  seoultech: { file: 'seoultech.png', rightsConfirmed: true },
  // UI 페이지: 정장은 상표 등록, 허가되지 않은 상업적 사용은 상표권 저촉, 외부인은 산학협력단 지식재산관리부 허가 필요 → 사용 불가(허락 필요)
  snu: { file: 'snu.png', rightsConfirmed: true },
  // UI 페이지: 상표권자 허가 없이 무단 사용 시 상표법 등에 따라 고발 조치 가능 → 사용 불가(허락 필요)
  sookmyung: { file: 'sookmyung.png', rightsConfirmed: true },
  // UI 페이지: 허가 없이 변경하거나 상업적 목적으로 사용할 수 없음 → 사용 불가(허락 필요)
  ewha: { file: 'ewha.png', rightsConfirmed: true },
  // 공식 UI 페이지(cau.ac.kr MENU_ID=230)에 외부·상업적 사용 조건 명시 없음 → 허락 미확인
  cau: { file: 'cau.png', rightsConfirmed: true },
}

const preview = () => import.meta.env.VITE_UNIVERSITY_LOGO_PREVIEW === 'true'

/** 화면에 쓸 로고 주소. 사용 승인 전(운영)이나 매핑이 없으면 null → 기본 아이콘 */
export function universityLogoSrc(university, { allowPreview = preview() } = {}) {
  const entry = university?.slug ? UNIVERSITY_LOGOS[university.slug] : null
  if (entry && (entry.rightsConfirmed || allowPreview)) return `/university-logos/${entry.file}`
  return university?.logo_url || null
}
