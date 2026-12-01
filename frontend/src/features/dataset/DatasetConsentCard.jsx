import { useState } from 'react'
import { useConfirm } from '../../app/providers/ConfirmContext'
import { Button, Card, Checkbox, Input } from '../../components/ui'
import { useAsync } from '../../hooks/useAsync'
import { toErrorMessage } from '../../utils/errorMessages'
import { getDatasetConsent, grantDatasetConsent, revokeDatasetConsent } from './api'
import styles from './DatasetConsentCard.module.css'

const thisMonth = () => new Date().toISOString().slice(0, 7)

/**
 * AI 첨삭 학습 활용 동의 (v0.9.8). AI 정리 동의와 별개이고 선택 사항이다.
 * 동의하면: 기준 사진이 확인된 선생님 피드백과 그 작품 사진을 가명 처리해 AI 첨삭 연구·학습에 쓸 수 있다.
 * 만 14세 미만은 보호자 동의 절차가 준비되기 전까지 동의할 수 없다.
 */
export default function DatasetConsentCard() {
  const confirm = useConfirm()
  const { data: consent, reload } = useAsync(getDatasetConsent)
  const [birth, setBirth] = useState('')
  const [agreed, setAgreed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function run(action) {
    setBusy(true)
    setError('')
    try {
      await action()
      reload()
    } catch (err) {
      setError(toErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const grant = () =>
    run(() =>
      grantDatasetConsent({ policyVersion: consent.required_version, birthYearMonth: birth }),
    )
  const revoke = async () => {
    const ok = await confirm({
      title: '학습 활용 동의를 철회할까요?',
      message: '이후 학습 데이터에서 바로 빠져요.',
      confirmLabel: '철회하기',
      danger: true,
    })
    if (!ok) return
    run(revokeDatasetConsent)
  }

  if (!consent) return null

  return (
    <Card className={styles.card}>
      <p className={styles.text}>
        선생님 피드백과 작품 사진을 이름을 가린 채 AI 첨삭 연구·학습에 써요.
        <span className={styles.fine}>
          선택 사항이에요. 사진이 확인된 피드백만 쓰고, 내 메모는 쓰지 않아요.
        </span>
      </p>
      {consent.is_valid ? (
        <div className={styles.row}>
          <span className={styles.status}>
            동의함 · {new Date(consent.granted_at).toLocaleDateString('ko-KR')}
          </span>
          <button type="button" className={styles.revoke} onClick={revoke} disabled={busy}>
            {busy ? '철회하는 중…' : '철회'}
          </button>
        </div>
      ) : (
        <div className={styles.form}>
          <Input
            className={styles.birth}
            label="태어난 연월 (나이 확인용, 저장하지 않아요)"
            type="month"
            max={thisMonth()}
            value={birth}
            onChange={(e) => setBirth(e.target.value)}
          />
          <Checkbox checked={agreed} onChange={setAgreed}>
            위 내용에 동의합니다 (선택)
          </Checkbox>
          <Button
            size="md"
            className={styles.grant}
            onClick={grant}
            disabled={!agreed || !birth || busy}
          >
            {busy ? '저장하는 중…' : '학습 활용 동의하기'}
          </Button>
        </div>
      )}
      {error && <p className={styles.error}>{error}</p>}
    </Card>
  )
}
