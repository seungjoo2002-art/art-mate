// Supabase Auth 오류 (error.code)
const AUTH_MESSAGES = {
  invalid_credentials: '이메일 또는 비밀번호가 올바르지 않아요.',
  email_not_confirmed: '이메일 인증을 먼저 완료해 주세요. 받은 메일함을 확인해 보세요.',
  user_already_exists: '이미 가입된 이메일이에요. 로그인해 주세요.',
  email_exists: '이미 가입된 이메일이에요. 로그인해 주세요.',
  weak_password: '비밀번호가 너무 단순해요. 다른 비밀번호를 입력해 주세요.',
  email_address_invalid: '사용할 수 없는 이메일 주소예요.',
  over_email_send_rate_limit: '메일 발송 한도를 넘었어요. 잠시 후 다시 시도해 주세요.',
  over_request_rate_limit: '요청이 너무 많아요. 잠시 후 다시 시도해 주세요.',
}

// ART MATE API 오류 (docs/frontend-integration.md §8)
const API_MESSAGES = {
  NETWORK_ERROR: '서버에 연결할 수 없어요. 인터넷 연결이나 백엔드 서버 상태를 확인해 주세요.',
  ACCOUNT_DISABLED: '이용이 중지된 계정이에요. 운영자에게 문의해 주세요.',
  AUTH_NOT_CONFIGURED: '서버 인증 설정이 필요해요. 백엔드 담당자에게 문의해 주세요.',
  DATABASE_UNAVAILABLE: '서버가 잠시 불안정해요. 잠시 후 다시 시도해 주세요.',
  AUTH_PROVIDER_UNAVAILABLE: '서버가 잠시 불안정해요. 잠시 후 다시 시도해 주세요.',
  VALIDATION_ERROR: '입력한 내용을 다시 확인해 주세요.',
  NOT_FOUND: '찾을 수 없거나 볼 수 없는 항목이에요.',
  FORBIDDEN: '이 기능을 사용할 권한이 없어요.',

  // v1.4 실기 모의고사
  MOCK_EXAM_NOT_IN_PROGRESS: '이미 제출했거나 취소한 모의고사예요.',
  MOCK_EXAM_FINAL_PHOTO_INVALID: '완성 단계에 올린 사진만 최종 완성작으로 제출할 수 있어요.',
  MOCK_EXAM_DEPARTMENT_INVALID: '선택한 학과는 이 학년도 실기고사와 연결되어 있지 않아요.',
  MOCK_EXAM_ANALYSIS_UNAVAILABLE: '이 실기고사는 합격작 비교 분석을 아직 준비 중이에요.',
  MOCK_EXAM_NOT_SUBMITTED: '완성작을 제출한 뒤에 합격작 비교 분석을 받을 수 있어요.',
  MOCK_EXAM_LIMIT_REACHED: '합격작 비교 분석 요청 한도(하루·한 달)에 도달했어요. 나중에 다시 시도해 주세요.',
  GUARDIAN_SELF_CONFIRM: '학생 본인 계정으로는 보호자 확인을 할 수 없어요. 보호자가 직접 링크를 열어 주세요.',
  AI_AGE_LOCKED: 'AI 이용 연령 확인을 위한 생년월은 처음 입력한 뒤 바꿀 수 없어요. 잘못 입력했다면 소속 학원(강사)을 통해 문의해 주세요.',
  AI_MINOR_ATTESTATION_REQUIRED: '만 19세 미만은 보호자 동의 확인과 안내 확인 항목을 모두 선택해야 해요.',
  MOCK_EXAM_BUDGET_REACHED: '이번 달 AI 분석 운영 한도에 도달해 지금은 분석할 수 없어요. 다음 달에 다시 시도해 주세요.',

  // 작품 사진 (docs/frontend-integration-v0.4.md §7)
  UNSUPPORTED_FILE_TYPE: 'JPG·JPEG·PNG·WEBP·HEIC·HEIF 사진만 올릴 수 있어요.',
  FILE_TOO_LARGE: '파일이 너무 커요. 사진은 10MB, 녹음은 25MB 이하만 올릴 수 있어요.',
  INVALID_IMAGE: '사진 파일이 손상됐거나 실제 사진이 아니에요. 다른 사진을 선택해 주세요.',
  PHOTO_LIMIT_REACHED: '이 단계에 올릴 수 있는 사진 수를 넘었어요.',
  DUPLICATE_PHOTO: '이미 올린 사진이에요.',
  UPLOAD_EXPIRED: '업로드 시간이 지났어요. 다시 올려 주세요.',
  UPLOAD_NOT_FOUND: '업로드가 끝나지 않았어요. 다시 올려 주세요.',
  STORAGE_UNAVAILABLE: '사진 저장소가 잠시 불안정해요. 잠시 후 다시 시도해 주세요.',
  // 피드백 녹음 (docs/frontend-integration-v0.5.md §3)
  RECORDING_CONSENT_REQUIRED: '녹음 동의가 필요해요. 화면을 새로고침해 주세요.',
  AUDIO_TOO_LONG: '20분 이하로 나눠서 녹음해 주세요.',
  INVALID_AUDIO: '녹음 파일을 읽을 수 없어요. 다시 녹음해 주세요.',
  DUPLICATE_RECORDING: '이미 올린 녹음이에요.',
  RECORDING_LIMIT_REACHED: '작품당 녹음은 20개까지 올릴 수 있어요.',
  // AI 첨삭 (docs/frontend-integration-v0.6.md §7)
  AI_CONSENT_REQUIRED: 'AI 정리 동의가 필요해요.',
  DATASET_CONSENT_UNAVAILABLE: '만 14세 미만은 아직 학습 활용 동의를 할 수 없어요.',
  TRANSCRIPT_NOT_READY: '녹음을 글로 바꾸는 중이에요. 끝난 뒤 다시 시도해 주세요.',
  JOB_NOT_RETRYABLE: '지금은 다시 시도할 수 없어요. 화면을 새로고침해 주세요.',
  FEEDBACK_ALREADY_APPROVED: '이미 확정된 정리예요. 확정을 취소한 뒤 수정해 주세요.',
  FEEDBACK_INVALID_STATE: '지금 상태에서는 할 수 없는 작업이에요. 새로고침해 주세요.',
  FEEDBACK_VERSION_CONFLICT: '다른 곳에서 먼저 수정됐어요. 최신 내용을 다시 불러왔어요.',
  FEEDBACK_NOT_APPROVED: '선생님이 확인 중인 정리예요.',
  FEEDBACK_NOTE_LOCKED:
    '확정된 AI 정리가 있어서 수정할 수 없어요. 정리 결과에서 확정을 취소한 뒤 수정해 주세요.',
  FEEDBACK_NOTE_LIMIT: '작품 하나에 글 첨삭은 50개까지 남길 수 있어요.',
  TRANSCRIPT_LOCKED:
    '확정된 AI 정리가 있어서 원문을 고칠 수 없어요. 정리 결과에서 확정을 취소한 뒤 수정해 주세요.',
  RECORDING_TOO_LONG: '녹음이 너무 길어서 아트메이트가 정리할 수 없어요.',
  RECORDING_AUDIO_EXPIRED: '보관 기간이 지나 음성 파일이 삭제된 녹음이에요.',
  // 서버 설정이 꺼진 경우: 녹음·대본은 그대로 남아 있고, 설정 후 다시 요청할 수 있음
  STT_NOT_CONFIGURED:
    '서버 음성 변환을 지금은 쓸 수 없어요. 이 기기에서 글로 바꾸거나 글 첨삭으로 남겨 주세요.',
  AI_NOT_CONFIGURED: 'AI 서비스 설정이 필요해요. 녹음 대본은 지금도 볼 수 있어요.',
  RATE_LIMITED: '요청이 너무 많아요. 잠시 후 다시 시도해 주세요.',
  // 커뮤니티 (docs/frontend-integration-v0.8.md, v0.9.md §8)
  SHARING_CONSENT_REQUIRED: '커뮤니티 공유 동의가 필요해요.',
  PHOTO_SELECTION_REQUIRED: '공유할 사진을 골라 주세요.',
  FINAL_PHOTO_REQUIRED: '완성 사진을 먼저 올려 주세요.',
  POST_ALREADY_EXISTS: '이미 커뮤니티에 올린 작품이에요.',
  SHARING_SCOPE_INVALID: '이 작품은 선택한 범위로 공유할 수 없어요.',
  COMMENT_NOT_FEEDBACK: '작품 피드백 댓글만 채택할 수 있어요.',
  COMMENT_ALREADY_ADOPTED: '이미 채택한 피드백이에요.',
  // 작품 타이머 (docs/frontend-integration-v0.9.md §2.1)
  EXAM_PLAN_REQUIRED: '시험 단계 목표가 없어요. 시험을 다시 준비해 주세요.',
  EXAM_NOT_RUNNING: '시험이 진행 중일 때만 다음 단계로 넘어갈 수 있어요.',
  EXAM_STAGE_CONFLICT: '다른 화면에서 이미 다음 단계로 넘어갔어요. 최신 단계로 맞췄어요.',
  EXAM_LAST_STAGE: '마지막 단계예요. 시험 완료하기를 눌러 주세요.',
  EXAM_ALREADY_STARTED: '시작한 시험은 단계 구성을 바꿀 수 없어요. 목표 시간만 바꿀 수 있어요.',
  TIMER_INVALID_TRANSITION: '타이머 상태가 바뀌었어요. 화면을 새로고침해 주세요.',
  TIMER_INVALID_TIME: '기기 시간이 맞지 않아요. 시간 설정을 확인해 주세요.',
  TIMER_TOO_LONG: '24시간을 넘긴 시험은 이어서 기록할 수 없어요.',
  ARTWORK_COMPLETED: '완성한 작품은 사진을 바꿀 수 없어요. 작업 다시 시작!을 누른 뒤 해 보세요.',
  STORAGE_NOT_CONFIGURED: '서버 사진 저장소 설정이 필요해요. 백엔드 담당자에게 문의해 주세요.',
  // v1.3 AI 수정본
  AI_REVISION_DISABLED: 'AI 수정본 기능은 아직 준비 중이에요. 피드백과 사진은 그대로 볼 수 있어요.',
  AI_REVISION_NO_IMPROVEMENTS: '수정에 반영할 개선사항을 하나 이상 골라 주세요.',
  AI_REVISION_CANDIDATES_CHANGED: '피드백이 바뀌었어요. 개선사항을 다시 불러왔어요.',
  AI_REVISION_LIMIT_REACHED:
    'AI 수정본을 만들 수 있는 횟수를 모두 썼어요. 다음에 다시 만들어 주세요.',
}

export function toErrorMessage(error) {
  if (error?.userMessage) return error.userMessage // 프론트에서 직접 만든 안내
  return (
    AUTH_MESSAGES[error?.code] ??
    API_MESSAGES[error?.code] ??
    '문제가 발생했어요. 잠시 후 다시 시도해 주세요.'
  )
}
