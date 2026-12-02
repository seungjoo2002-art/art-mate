import { useCallback, useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import BootSplash from '../components/layout/BootSplash'
import FullScreenStatus from '../components/layout/FullScreenStatus'
import { Button } from '../components/ui'
import AuthStatusScreen from './AuthStatusScreen'
import { useAuth } from './providers/AuthContext'
import { rememberReturnPath } from './returnPath'

// 영상이 끝났다는 신호가 안 오면(예: 브라우저가 재생을 멈춤) 이 시간 뒤에는 넘어감
const MAX_SPLASH_MS = 8000

/** 로그인 + 프로필이 있어야 들어갈 수 있는 화면. 학생 전용 서비스 */
export default function ProtectedRoute() {
  const { status, profile, signOut, signedOutBy } = useAuth()
  const { pathname, search } = useLocation()
  // 앱을 막 열어서 정보를 불러오는 중이었다면 첫 화면(랜딩 영상)을 끝까지 보여 줌
  // (이미 불러온 뒤 들어오면 기다리지 않음)
  const [holdSplash, setHoldSplash] = useState(() => status === 'loading')
  const endSplash = useCallback(() => setHoldSplash(false), [])
  useEffect(() => {
    if (!holdSplash) return undefined
    const timer = setTimeout(endSplash, MAX_SPLASH_MS)
    return () => clearTimeout(timer)
  }, [holdSplash, endSplash])

  if (status === 'signedOut') {
    // 다시 로그인하면 보던 화면으로 돌아오게 (이전에는 항상 홈으로 이동)
    if (signedOutBy !== 'user') rememberReturnPath(pathname + search)
    return <Navigate to="/" replace />
  }
  if (status === 'needsProfile') return <Navigate to="/onboarding" replace />
  // 불러오는 중이거나 첫 영상이 아직 안 끝났으면 같은 자리의 BootSplash 하나로 (영상이 다시 시작되지 않게)
  if (status === 'loading' || (holdSplash && status === 'ready')) {
    return <BootSplash onDone={endSplash} />
  }
  if (status !== 'ready') return <AuthStatusScreen />

  // v1.6.2 운영자는 안전 신고 검토 화면으로
  if (profile.user_type === 'ADMIN') return <Navigate to="/admin/ai-safety" replace />
  // 예전에 강사로 가입한 계정
  if (profile.user_type !== 'STUDENT') {
    return (
      <FullScreenStatus
        title="학생 계정으로 이용해 주세요"
        description="ART MATE는 학생 계정으로만 이용할 수 있어요."
      >
        <Button variant="soft" onClick={signOut}>
          로그아웃
        </Button>
      </FullScreenStatus>
    )
  }
  // 학습 정보(실기 유형)를 아직 안 정했으면 먼저 설정 (v0.9 F-1)
  if (!profile.practical_type && pathname !== '/setup') return <Navigate to="/setup" replace />
  return <Outlet />
}
