import { useEffect, useState } from 'react'
import { Check, ChevronDown, ChevronRight, ChevronUp, LoaderCircle } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { MASCOT_POSES } from '../../../components/mascot/poses'
import { toErrorMessage } from '../../../utils/errorMessages'
import { AI_DISCLOSURE } from '../../aiSafety/messages'
import talk from '../../feedback/pages/FeedbackReviewTalk.module.css'
import { splitSentences } from '../../growth/insightsView'
import { requestAnalysis } from '../api'
import { analysisView, highlightTerms } from '../view'
import ui from './ComparisonPanel.module.css'

const POLL_MS = 4000
const PREVIEW_SENTENCES = 2

/**
 * 합격작 비교 분석 (v1.5) — 1 → 2 → 3 단계 + 단계마다 다른 고양이 말풍선 (카드 상자 없이).
 * 1 합격작 특징(선생님) · 2 잘한 점(엄지) · 3 더 좋아지려면(계단). 점수·수치 없음.
 * v1.7 말풍선은 핵심 키워드 + 항목(소제목·짧은 설명), '자세히 보기'로 원래 글 전체 (기존 결과는 두 문장 → 나머지).
 * '전문 보기'를 누르면 세 단계를 한 번에 글 전체로. 분석 중에는 진행 상태를 보여 주고 주기적으로 다시 불러온다.
 * 결과가 없으면 가짜 피드백을 보여 주지 않는다.
 */
export default function ComparisonPanel({ attempt, onChanged }) {
  const location = useLocation()
  const view = analysisView(attempt.comparison)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!view.polling) return undefined
    const id = setInterval(onChanged, POLL_MS)
    return () => clearInterval(id)
  }, [view.polling, onChanged])

  async function request() {
    setBusy(true)
    setError('')
    try {
      await requestAnalysis(attempt.id)
      onChanged()
    } catch (err) {
      setError(toErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const fb = attempt.feedback
  return (
    <section className={ui.panel} aria-labelledby="compare-title" aria-busy={view.polling}>
      <h2 id="compare-title" className={ui.title}>
        합격작 비교
      </h2>

      {view.tone === 'ready' && fb ? (
        <Steps feedback={fb} />
      ) : (
        <div className={ui.talk}>
          <img
            className={ui.cat}
            src={view.tone === 'error' ? MASCOT_POSES.worried : MASCOT_POSES.teacher}
            alt=""
          />
          <div className={`${ui.bubble} ${ui.bubbleInfo}`}>
            {view.tone === 'progress' ? (
              <p className={ui.progress} role="status">
                <LoaderCircle size={16} className={ui.spin} aria-hidden />
                {view.text}
              </p>
            ) : (
              <p
                className={view.tone === 'error' ? ui.errorText : ui.text}
                role={view.tone === 'error' ? 'alert' : undefined}
              >
                {view.text}
              </p>
            )}
            {view.action === 'request' && (
              <button type="button" className={ui.action} onClick={request} disabled={busy}>
                {busy
                  ? '요청 중…'
                  : attempt.comparison.status === 'FAILED'
                    ? '다시 분석하기'
                    : '합격작 비교 분석 받기'}
                {!busy && <ChevronRight size={16} strokeWidth={2.6} aria-hidden />}
              </button>
            )}
            {view.action === 'consent' && (
              <Link
                to="/ai-consent?purpose=MOCK_EXAM_COMPARISON"
                state={{ from: location.pathname }}
                className={ui.action}
              >
                동의하고 분석 받기 <ChevronRight size={16} strokeWidth={2.6} aria-hidden />
              </Link>
            )}
          </div>
        </div>
      )}

      {error && (
        <p className={ui.errorText} role="alert">
          {error}
        </p>
      )}
    </section>
  )
}

/**
 * 1 → 2 → 3 단계: 누른 단계의 고양이가 말풍선으로 (읽은 단계는 연한 주황으로 남음).
 * v1.7 말풍선 안: 핵심 키워드 칩 → 항목(굵은 소제목 + 짧은 설명) → '자세히 보기'로 원래 글 전체.
 * 새 결과는 서버의 단계별 요약(sections), 기존 결과는 키워드만 있고 글을 문장 단위로 나눠 보여 준다.
 */
function Steps({ feedback: fb }) {
  const sec = fb.sections
  const steps = [
    {
      label: '합격작 특징',
      pose: 'teacher',
      say: '합격작들은 이랬어요',
      tone: ui.toneTeacher,
      kind: 'traits',
      section: sec?.traits,
      text: fb.common_traits,
    },
    {
      label: '잘한 점',
      pose: 'good',
      say: '내 그림도 잘했어요',
      tone: ui.toneGood,
      kind: 'strengths',
      section: sec?.strengths,
      text: fb.similarities,
    },
    {
      label: '더 좋아지려면',
      pose: 'growth',
      say: '이것만 더 해 보면',
      tone: ui.toneGrowth,
      kind: 'improve',
      section: sec?.improve,
      differences: fb.differences,
      suggestions: fb.suggestions,
    },
  ]
  const [current, setCurrent] = useState(0)
  const [seen, setSeen] = useState(() => new Set([0]))
  const [open, setOpen] = useState(false)
  const [notesOpen, setNotesOpen] = useState(false)
  const [full, setFull] = useState(false) // 전문 보기: 세 단계를 한 번에, 글 전체

  function go(i) {
    setCurrent(i)
    setOpen(false)
    setSeen((s) => new Set(s).add(i))
  }

  const step = steps[current]
  const hasMore = stepHasMore(step)

  const viewToggle = (
    <div className={ui.viewRow}>
      <button
        type="button"
        className={ui.viewToggle}
        aria-pressed={full}
        onClick={() => setFull((v) => !v)}
      >
        {full ? '단계별로 보기' : '전문 보기'}
      </button>
    </div>
  )

  if (full) {
    return (
      <>
        {viewToggle}
        <div className={ui.fullList}>
          {steps.map((s, i) => (
            <section key={s.label} className={ui.talk} aria-label={s.label}>
              <img
                className={`${ui.cat} ${s.pose === 'growth' ? ui.multiply : ''}`}
                src={MASCOT_POSES[s.pose]}
                alt=""
              />
              <div className={`${ui.bubble} ${s.tone}`}>
                <p className={ui.fullLabel}>
                  {i + 1}. {s.label}
                </p>
                <p className={ui.say}>{s.say}</p>
                <StepBody step={s} open />
              </div>
            </section>
          ))}
        </div>
        <Notes fb={fb} open={notesOpen} onToggle={() => setNotesOpen((v) => !v)} />
      </>
    )
  }

  return (
    <>
      {viewToggle}
      <ol className={ui.steps} aria-label="합격작 비교 단계">
        {steps.map((s, i) => (
          <li key={s.label} className={ui.stepItem}>
            {i > 0 && <span className={ui.line} aria-hidden />}
            <button
              type="button"
              className={`${ui.step} ${i === current ? ui.stepOn : seen.has(i) ? ui.stepSeen : ''}`}
              aria-current={i === current ? 'step' : undefined}
              onClick={() => go(i)}
            >
              <span className={ui.dot}>{i + 1}</span>
              {s.label}
            </button>
          </li>
        ))}
      </ol>

      <div className={ui.talk} aria-live="polite">
        <img
          className={`${ui.cat} ${step.pose === 'growth' ? ui.multiply : ''}`}
          src={MASCOT_POSES[step.pose]}
          alt=""
        />
        <div className={`${ui.bubble} ${step.tone}`}>
          <p className={ui.say}>{step.say}</p>
          <StepBody step={step} open={open} />
          <span className={ui.bubbleFoot}>
            {hasMore && (
              <button
                type="button"
                className={ui.more}
                aria-expanded={open}
                onClick={() => setOpen((v) => !v)}
              >
                {open ? '접기' : '자세히 보기'}
                {open ? (
                  <ChevronUp size={14} strokeWidth={2.6} aria-hidden />
                ) : (
                  <ChevronDown size={14} strokeWidth={2.6} aria-hidden />
                )}
              </button>
            )}
            {current < steps.length - 1 && (
              <button type="button" className={ui.next} onClick={() => go(current + 1)}>
                다음 <ChevronRight size={14} strokeWidth={2.6} aria-hidden />
              </button>
            )}
          </span>
        </div>
      </div>

      <Notes fb={fb} open={notesOpen} onToggle={() => setNotesOpen((v) => !v)} />
    </>
  )
}

/** '자세히 보기'를 보여 줄지: 요약 항목이 있으면 원래 글 전체, 없으면 미리보기보다 문장이 많을 때 */
function stepHasMore(step) {
  if (step.section?.items?.length) return true
  if (step.kind === 'improve') {
    return (
      splitSentences(step.differences).length > PREVIEW_SENTENCES ||
      splitSentences(step.suggestions).length > PREVIEW_SENTENCES
    )
  }
  return splitSentences(step.text).length > PREVIEW_SENTENCES
}

/** 말풍선 본문: 키워드 → 항목(요약) 또는 문장(기존 결과) → 펼치면 원래 글 */
export function StepBody({ step, open }) {
  const section = step.section
  const structured = section?.items?.length > 0
  return (
    <>
      <Keywords words={section?.keywords} />
      {structured ? <StructuredItems step={step} /> : <LegacyText step={step} open={open} />}
      {structured && open && (
        <div className={ui.detail}>
          <p className={ui.blockLabel}>자세한 설명</p>
          {(step.kind === 'improve'
            ? [...splitSentences(step.differences), ...splitSentences(step.suggestions)]
            : splitSentences(step.text)
          ).map((line) => (
            <Line key={line} text={line} />
          ))}
        </div>
      )}
    </>
  )
}

/** 핵심 키워드 칩 (아트메이트 정리 화면의 칩, 말풍선 색으로) */
function Keywords({ words }) {
  if (!words?.length) return null
  return (
    <ul className={`${talk.chips} ${ui.keywords}`} aria-label="핵심 키워드">
      {words.map((w) => (
        <li key={w} className={talk.chip}>
          {w}
        </li>
      ))}
    </ul>
  )
}

/** 새 결과: 단계별 항목 (소제목만 굵게, 설명은 짧게) */
function StructuredItems({ step }) {
  const { items, strengths_to_keep: keep = [] } = step.section
  if (step.kind === 'traits') {
    return (
      <ul className={`${talk.items} ${ui.points}`}>
        {items.map((it) => (
          <li key={it.title} className={talk.item}>
            <p className={ui.pointTitle}>{it.title}</p>
            {it.description && <Line text={it.description} />}
          </li>
        ))}
      </ul>
    )
  }
  if (step.kind === 'strengths') {
    return (
      <ul className={`${talk.items} ${ui.points}`}>
        {items.map((it) => (
          <li key={it.title} className={talk.item}>
            <p className={ui.pointTitle}>
              <Check size={15} strokeWidth={3} className={ui.check} aria-hidden />
              {it.title}
            </p>
            {it.observation && <Line text={it.observation} />}
            {it.common_point && <p className={ui.subText}>{it.common_point}</p>}
          </li>
        ))}
      </ul>
    )
  }
  return (
    <>
      <p className={ui.blockLabel}>보완할 부분</p>
      <ul className={`${talk.items} ${ui.points}`}>
        {items.map((it) => (
          <li key={it.title} className={talk.item}>
            <p className={ui.pointTitle}>{it.title}</p>
            {it.observation && <Line text={it.observation} />}
          </li>
        ))}
      </ul>
      <FixBox
        groups={items
          .filter((it) => it.actions?.length)
          .map((it) => ({ title: items.length > 1 ? it.title : null, lines: it.actions }))}
      />
      {keep.length > 0 && (
        <>
          <p className={ui.blockLabel}>유지하면 좋은 강점</p>
          <ul className={`${talk.items} ${ui.points}`}>
            {keep.map((it) => (
              <li key={it.title} className={talk.item}>
                <p className={ui.pointTitle}>{it.title}</p>
                {it.description && <Line text={it.description} />}
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  )
}

/** '이렇게 개선해 보세요' 흰 상자 (아트메이트 정리 화면과 같은 상자), 행동은 점 목록 */
function FixBox({ groups }) {
  if (!groups.length) return null
  return (
    <div className={talk.fixBox}>
      <span className={talk.fixLabel}>이렇게 개선해 보세요</span>
      {groups.map((g, i) => (
        <div key={g.title ?? i} className={ui.fixGroup}>
          {g.title && <p className={ui.fixTitle}>{g.title}</p>}
          <ul className={ui.actions}>
            {g.lines.map((line) => (
              <li key={line}>
                <Line text={line} />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

/** 기존 결과(요약 없음): 글을 문장 단위로. 3단계는 차이점·개선 방향을 나눠서 */
function LegacyText({ step, open }) {
  const cut = (text) => {
    const lines = splitSentences(text ?? '')
    return open ? lines : lines.slice(0, PREVIEW_SENTENCES)
  }
  if (step.kind !== 'improve') {
    return cut(step.text).map((line) => <Line key={line} text={line} />)
  }
  const differences = cut(step.differences)
  const suggestions = cut(step.suggestions)
  return (
    <>
      {differences.length > 0 && (
        <>
          <p className={ui.blockLabel}>보완할 부분</p>
          {differences.map((line) => (
            <Line key={line} text={line} />
          ))}
        </>
      )}
      <FixBox groups={suggestions.length ? [{ title: null, lines: suggestions }] : []} />
    </>
  )
}

/** AI 안내 한 줄 + '안내'로 근거·참고 문구·AI 고지 펼치기 */
function Notes({ fb, open, onToggle }) {
  return (
    <div className={ui.notes}>
      <p className={ui.notesRow}>
        <span>AI 분석이라 틀릴 수 있어요.</span>
        <button type="button" className={ui.notesToggle} aria-expanded={open} onClick={onToggle}>
          {open ? '접기' : '안내'}
        </button>
      </p>
      {open && (
        <>
          {fb.basis && <p className={ui.notesMore}>{fb.basis}</p>}
          <p className={ui.notesMore}>
            합격작과 다르다고 잘못된 표현은 아니니 참고용으로 봐 주세요.
          </p>
          <p className={ui.notesMore}>{AI_DISCLOSURE}</p>
        </>
      )}
    </div>
  )
}

/** 한 문장: 미술 용어 두 개까지 형광펜 (말풍선 색 계열) */
function Line({ text }) {
  return (
    <p className={ui.text}>
      {highlightTerms(text).map((part, i) =>
        part.hl ? (
          <mark key={i} className={ui.hl}>
            {part.text}
          </mark>
        ) : (
          part.text
        ),
      )}
    </p>
  )
}
