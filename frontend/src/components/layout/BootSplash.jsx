import { useCallback, useState } from 'react'
import LandingTitle from '../../features/auth/components/LandingTitle'
import styles from './BootSplash.module.css'

// 앱을 연 동안 영상은 한 번만: 한 번 재생(또는 그림으로 대신)한 뒤에는 다시 그려져도 마지막 장면 그림만
let introPlayed = false

/**
 * 로그인 상태로 앱을 열 때(정보 불러오는 동안) 보이는 화면.
 * 동그라미 스피너 대신 랜딩 화면의 ART MATE 영상을 1.5배속(약 3.4초)으로 한 번 재생.
 * 앱을 막 열었을 때는 영상이 끝날 때까지 보여 줌 (ProtectedRoute, onDone).
 * 그 뒤 잠깐 다시 불러오는 일이 있어도(토큰 갱신 등) 영상은 다시 틀지 않고 그림만 보여 줌
 */
export default function BootSplash({ onDone }) {
  const [still] = useState(() => introPlayed)
  const done = useCallback(() => {
    introPlayed = true
    onDone?.()
  }, [onDone])

  return (
    <main className={styles.screen} role="status" aria-label="ART MATE 불러오는 중">
      <LandingTitle rate={1.5} still={still} onDone={done} />
    </main>
  )
}
