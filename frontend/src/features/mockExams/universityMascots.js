// 대학별 고양이 (응시 화면 위 대학 카드). 키 = 대학 slug (API university.slug)
// 그림에 대학 이름·상징이 들어가므로 로고(universityLogos.js)처럼 사용 허락을 받은 대학만 넣는다.
// tint: 카드 바탕 색 (대학 색을 아주 옅게), ink: 고양이 한마디 글자 색, say: 고양이 한마디
import konkuk from '../../assets/mascot/mascot-konkuk.webp'

export const UNIVERSITY_MASCOTS = {
  konkuk: { src: konkuk, tint: '#eef5ef', ink: '#2f5d44', say: '건국대 실기, 같이 가 보자!' },
}

/** 이 대학 고양이 (없으면 null → 고양이 없이 대학 정보만) */
export const universityMascot = (university) =>
  (university?.slug && UNIVERSITY_MASCOTS[university.slug]) || null
