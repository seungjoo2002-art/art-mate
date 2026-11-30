import { Button } from '../components/ui'
import BootSplash from '../components/layout/BootSplash'
import FullScreenStatus from '../components/layout/FullScreenStatus'
import { toErrorMessage } from '../utils/errorMessages'
import { useAuth } from './providers/AuthContext'

/** status가 loading / error / misconfigured일 때 공통으로 보여 주는 화면 */
export default function AuthStatusScreen() {
  const { status, error, retry, signOut } = useAuth()

  if (status === 'misconfigured') {
    return (
      <FullScreenStatus
        title="환경 설정이 필요해요"
        description={'frontend/.env.example을 복사해 .env.local을 만들고\nSupabase 값을 채운 뒤 개발 서버를 다시 실행해 주세요.'}
      />
    )
  }

  if (status === 'offline') {
    return (
      <FullScreenStatus
        title="연결이 불안정해요"
        description={'로그인 정보는 그대로 있어요.\n인터넷 연결을 확인한 뒤 다시 시도해 주세요.'}
      >
        <Button onClick={retry}>다시 시도</Button>
      </FullScreenStatus>
    )
  }

  if (status === 'error') {
    return (
      <FullScreenStatus title="정보를 불러오지 못했어요" description={toErrorMessage(error)}>
        <Button onClick={retry}>다시 시도</Button>
        <Button variant="soft" onClick={signOut}>
          로그아웃
        </Button>
      </FullScreenStatus>
    )
  }

  // 로그인 상태로 앱을 열 때 정보 불러오는 동안: 스피너 대신 랜딩 고양이 + 로고
  return <BootSplash />
}
