import { describe, expect, it } from 'vitest'
import { revisionErrorMessage } from '../artworks/aiRevisions/revisionView'
import { HELPLINES, SAFETY_MESSAGES } from './messages'

describe('v1.6.1 AI 안전 안내', () => {
  it('자해 위험 차단에는 상담 전화 안내가 있다', () => {
    expect(SAFETY_MESSAGES.AI_SELF_HARM_RISK).toContain('109')
    expect(SAFETY_MESSAGES.AI_SELF_HARM_RISK).toContain(HELPLINES)
  })
  it('부적절 표현 차단은 결과를 보여 주지 않는다고 안내한다', () => {
    expect(revisionErrorMessage('AI_CONTENT_FLAGGED')).toBe(SAFETY_MESSAGES.AI_CONTENT_FLAGGED)
  })
})
