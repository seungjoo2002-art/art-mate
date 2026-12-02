import { useCallback, useState } from 'react'
import { useAsync } from '../../hooks/useAsync'
import { listSafetyReports, updateSafetyReport } from './api'
import styles from './SafetyReportsPage.module.css'

const STATUS = { OPEN: '접수', IN_REVIEW: '검토 중', RESOLVED: '처리 완료' }
const REASON = {
  SELF_HARM_RISK: '자해 위험 신호 (자동)',
  AUTO_FLAGGED: '부적절한 AI 출력 (자동)',
  INAPPROPRIATE: '부적절·불편한 내용',
  HARMFUL: '위험·해로운 내용',
  WRONG: '작품·내용과 맞지 않음',
  OTHER: '기타',
}
const TARGET = {
  JOB: 'AI 작업',
  FEEDBACK_SUMMARY: '첨삭 AI 정리',
  GROWTH: '성장 리포트·맞춤 과제',
  AI_REVISION: 'AI 수정본',
  MOCK_EXAM: '합격작 비교 분석',
}
const FILTERS = [
  ['', '전체'],
  ['OPEN', '접수'],
  ['IN_REVIEW', '검토 중'],
  ['RESOLVED', '처리 완료'],
]

const fmt = (iso) => (iso ? new Date(iso).toLocaleString('ko-KR') : '-')

/** v1.6.2 운영자: AI 안전 신고 목록·상세·상태 변경. 내용 원문은 저장하지 않는다 (분류·대상 id만) */
export default function SafetyReportsPage() {
  const [filter, setFilter] = useState('OPEN')
  const [selected, setSelected] = useState(null)
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => listSafetyReports(filter), [filter])
  const { data, error: loadError, reload } = useAsync(load)

  const change = async (status) => {
    if (!selected) return
    setBusy(true)
    try {
      const next = await updateSafetyReport(selected.id, {
        status,
        resolution_note: note.trim() || null,
      })
      setSelected(next)
      reload()
    } catch {
      setError('상태를 바꾸지 못했어요.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className={styles.page}>
      <h1 className={styles.title}>AI 안전 신고</h1>
      <p className={styles.help}>
        자해 위험 신호는 접수 즉시 확인하세요 (운영 절차: docs/ai-safety-operations.md). 신고에는 AI
        글 원문이 저장되지 않으며, 분류와 대상만 남아요.
      </p>
      <div className={styles.filters} role="tablist" aria-label="상태">
        {FILTERS.map(([value, label]) => (
          <button
            key={value || 'all'}
            type="button"
            role="tab"
            aria-selected={filter === value}
            className={filter === value ? styles.filterOn : styles.filter}
            onClick={() => {
              setFilter(value)
              setSelected(null)
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {loadError && (
        <p className={styles.error} role="alert">
          목록을 불러오지 못했어요.
        </p>
      )}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
      <div className={styles.layout}>
        <ul className={styles.list} aria-label="신고 목록">
          {data?.items?.length === 0 && <li className={styles.empty}>신고가 없어요.</li>}
          {data?.items?.map((r) => {
            const cls = [
              styles.item,
              r.reason === 'SELF_HARM_RISK' ? styles.high : '',
              selected?.id === r.id ? styles.active : '',
            ].join(' ')
            return (
              <li key={r.id}>
                <button
                  type="button"
                  className={cls}
                  onClick={() => {
                    setSelected(r)
                    setNote(r.resolution_note ?? '')
                  }}
                >
                  <span className={styles.badge}>{STATUS[r.status]}</span>
                  <strong>{REASON[r.reason] ?? r.reason}</strong>
                  <span className={styles.meta}>
                    {TARGET[r.target_type]} · {r.source === 'AUTO' ? '자동 감지' : '학생 신고'} ·{' '}
                    {fmt(r.created_at)}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
        {selected && (
          <section className={styles.detail} aria-label="신고 상세">
            <h2>{REASON[selected.reason] ?? selected.reason}</h2>
            <dl>
              <dt>상태</dt>
              <dd>{STATUS[selected.status]}</dd>
              <dt>대상</dt>
              <dd>
                {TARGET[selected.target_type]} {selected.target_id ?? ''}
              </dd>
              <dt>작업</dt>
              <dd>{selected.job_id ?? '-'}</dd>
              <dt>학생 계정</dt>
              <dd>{selected.user_id}</dd>
              <dt>감지 분류</dt>
              <dd>{selected.categories?.length ? selected.categories.join(', ') : '-'}</dd>
              <dt>학생 설명</dt>
              <dd>{selected.note ?? '-'}</dd>
              <dt>접수</dt>
              <dd>{fmt(selected.created_at)}</dd>
              <dt>처리 완료</dt>
              <dd>{fmt(selected.resolved_at)}</dd>
            </dl>
            <label className={styles.noteLabel}>
              처리 메모
              <textarea
                maxLength={500}
                rows={3}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
            </label>
            <div className={styles.actions}>
              <button type="button" disabled={busy} onClick={() => change('IN_REVIEW')}>
                검토 중으로
              </button>
              <button
                type="button"
                disabled={busy}
                className={styles.primary}
                onClick={() => change('RESOLVED')}
              >
                처리 완료
              </button>
              <button type="button" disabled={busy} onClick={() => change('OPEN')}>
                접수로 되돌리기
              </button>
            </div>
          </section>
        )}
      </div>
    </main>
  )
}
