import { api } from "../../lib/api";

/** AI 결과 신고 (v1.6.1). target_type: FEEDBACK_SUMMARY | GROWTH | AI_REVISION | MOCK_EXAM */
export const reportAiResult = (body) =>
  api("/ai-safety-reports", { method: "POST", body });
