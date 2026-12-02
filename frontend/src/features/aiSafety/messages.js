// v1.6.1 청소년 안전장치 (OpenAI Under-18 API guidance): Moderation으로 막힌 AI 결과 안내
export const HELPLINES = '자살예방상담전화 109, 청소년상담전화 1388(24시간), 문자 #1388'

export const SAFETY_MESSAGES = {
  AI_CONTENT_FLAGGED:
    'AI 결과에서 부적절할 수 있는 표현이 감지되어 보여 드리지 않아요.',
  AI_SELF_HARM_RISK: `AI 처리를 멈췄어요. 혹시 힘든 마음이 있다면 혼자 견디지 말고 ${HELPLINES}로 이야기해 보세요.`,
  MODERATION_UNAVAILABLE: 'AI 결과의 안전 확인을 하지 못했어요. 잠시 후 다시 시도해 주세요.',
}

export const AI_DISCLOSURE =
  'AI가 만든 결과예요. 사람이 쓴 글이 아니며 틀릴 수 있어요. 이상하거나 불편한 내용이 있으면 선생님이나 학원에 알려 주세요.'
