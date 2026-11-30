import LandingTitle from '../../features/auth/components/LandingTitle'
import styles from './BootSplash.module.css'

/**
 * 로그인 상태로 앱을 열 때(정보 불러오는 동안) 보이는 화면.
 * 동그라미 스피너 대신 랜딩 화면의 ART MATE 영상을 그대로 재생
 * (붓 탄 고양이가 날아와 주황 줄을 칠하고 로고가 나타남. 재생이 안 되면 마지막 장면 그림).
 * 1.5배속(약 3.4초). 앱을 막 열었을 때는 영상이 끝날 때까지 보여 줌 (ProtectedRoute, onDone)
 */
export default function BootSplash({ onDone }) {
  return (
    <main className={styles.screen} role="status" aria-label="ART MATE 불러오는 중">
      <LandingTitle rate={1.5} onDone={onDone} />
    </main>
  )
}
