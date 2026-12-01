import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { ConfirmContext } from './ConfirmContext'
import styles from './ConfirmProvider.module.css'

/**
 * 확인창 하나를 앱 전체가 같이 쓴다 (한 번에 하나).
 * confirm({ title, message, confirmLabel, cancelLabel, danger }) → Promise<boolean>
 * 바깥(어두운 곳)을 누르거나 Esc를 누르면 취소.
 */
export default function ConfirmProvider({ children }) {
  const [request, setRequest] = useState(null)

  const confirm = useCallback(
    (options) =>
      new Promise((resolve) => {
        setRequest((prev) => {
          prev?.resolve(false) // 이미 열린 창이 있으면 그건 취소로
          return { ...options, resolve }
        })
      }),
    [],
  )

  const close = useCallback((result) => {
    setRequest((prev) => {
      prev?.resolve(result)
      return null
    })
  }, [])

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {request && <ConfirmDialog request={request} onClose={close} />}
    </ConfirmContext.Provider>
  )
}

function ConfirmDialog({ request, onClose }) {
  const { title, message, confirmLabel = '확인', cancelLabel = '취소', danger = false } = request
  const titleId = useId()
  const messageId = useId()
  const cancelRef = useRef(null)
  const confirmRef = useRef(null)

  useEffect(() => {
    // 되돌릴 수 없는 일은 '취소'에 먼저 초점 (실수로 Enter를 눌러도 안전하게)
    const target = danger ? cancelRef.current : confirmRef.current
    target?.focus()
    const onKey = (e) => {
      if (e.key === 'Escape') onClose(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [danger, onClose])

  return (
    <div className={styles.backdrop} onClick={() => onClose(false)}>
      <div
        className={styles.dialog}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={message ? messageId : undefined}
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id={titleId} className={styles.title}>
          {title}
        </h2>
        {message && (
          <p id={messageId} className={styles.message}>
            {message}
          </p>
        )}
        <div className={styles.actions}>
          <button
            ref={cancelRef}
            type="button"
            className={`${styles.button} ${styles.cancel}`}
            onClick={() => onClose(false)}
          >
            {cancelLabel}
          </button>
          <button
            ref={confirmRef}
            type="button"
            className={`${styles.button} ${danger ? styles.danger : styles.primary}`}
            onClick={() => onClose(true)}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}
