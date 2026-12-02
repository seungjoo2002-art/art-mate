import { AI_DISCLOSURE } from './messages'
import styles from './AiDisclosure.module.css'

/** AI 결과 아래 고지 (OpenAI Under-18 guidance: AI임을 알림). v1.6.3 신고 버튼은 운영 범위에서 제외 */
export function AiDisclosure() {
  return <p className={styles.disclosure}>{AI_DISCLOSURE}</p>
}
