import { createContext, useContext } from 'react'

export const ConfirmContext = createContext(null)

/**
 * 앱 스타일 확인창 (브라우저 기본 confirm 대신).
 * const confirm = useConfirm()
 * if (!(await confirm({ title, message, confirmLabel, danger }))) return
 */
export function useConfirm() {
  const confirm = useContext(ConfirmContext)
  if (!confirm) throw new Error('useConfirm은 ConfirmProvider 안에서만 쓸 수 있어요.')
  return confirm
}
