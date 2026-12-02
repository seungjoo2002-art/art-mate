import { useState } from "react";
import { reportAiResult } from "./api";
import { AI_DISCLOSURE } from "./messages";
import styles from "./ReportAiButton.module.css";

const REASONS = [
  ["INAPPROPRIATE", "부적절하거나 불편한 내용"],
  ["HARMFUL", "위험하거나 해로운 내용"],
  ["WRONG", "작품·내용과 맞지 않음"],
  ["OTHER", "기타"],
];

/** AI 결과 아래: AI 고지 + 신고 (OpenAI Under-18 guidance: disclosure·reporting) */
export function ReportAiButton({ targetType, targetId }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("INAPPROPRIATE");
  const [note, setNote] = useState("");
  const [state, setState] = useState("idle"); // idle | sending | done | error

  const submit = async (e) => {
    e.preventDefault();
    setState("sending");
    try {
      await reportAiResult({
        target_type: targetType,
        target_id: targetId,
        reason,
        note: note.trim() || null,
      });
      setState("done");
    } catch {
      setState("error");
    }
  };

  return (
    <div className={styles.box}>
      <p className={styles.disclosure}>{AI_DISCLOSURE}</p>
      {state === "done" ? (
        <p className={styles.done} role="status">
          신고가 접수됐어요. 운영자가 확인할게요.
        </p>
      ) : !open ? (
        <button
          type="button"
          className={styles.link}
          onClick={() => setOpen(true)}
        >
          AI 결과 신고
        </button>
      ) : (
        <form onSubmit={submit} className={styles.form}>
          <fieldset className={styles.reasons}>
            <legend>신고 이유</legend>
            {REASONS.map(([value, label]) => (
              <label key={value}>
                <input
                  type="radio"
                  name="ai-report-reason"
                  value={value}
                  checked={reason === value}
                  onChange={() => setReason(value)}
                />
                {label}
              </label>
            ))}
          </fieldset>
          <textarea
            className={styles.note}
            maxLength={500}
            rows={2}
            placeholder="자세한 내용 (선택)"
            aria-label="자세한 내용"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          {state === "error" && (
            <p className={styles.error}>
              신고를 보내지 못했어요. 다시 시도해 주세요.
            </p>
          )}
          <div className={styles.actions}>
            <button
              type="button"
              className={styles.link}
              onClick={() => setOpen(false)}
            >
              취소
            </button>
            <button
              type="submit"
              className={styles.submit}
              disabled={state === "sending"}
            >
              {state === "sending" ? "보내는 중…" : "신고하기"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
