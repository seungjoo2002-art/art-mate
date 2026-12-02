import { Navigate, Outlet } from 'react-router-dom'
import FullScreenStatus from '../../components/layout/FullScreenStatus'
import { useAuth } from '../../app/providers/AuthContext'

/** 운영자(ADMIN) 전용 화면. 서버도 ADMIN만 허용한다 (화면 막기는 편의용) */
export default function AdminRoute() {
  const { status, profile } = useAuth()
  if (status === 'signedOut') return <Navigate to="/login" replace />
  if (status === 'loading') {
    return <FullScreenStatus title="불러오는 중…" description="" />
  }
  if (status !== 'ready' || profile?.user_type !== 'ADMIN') {
    return (
      <FullScreenStatus
        title="운영자만 볼 수 있어요"
        description="이 화면은 ART MATE 운영자 계정으로만 열 수 있어요."
      />
    )
  }
  return <Outlet />
}
