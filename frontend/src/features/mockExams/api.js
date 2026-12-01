import { api } from '../../lib/api'

// v1.4 실기 모의고사 (docs/mock-exam-v1.4.md). 응답에는 글·입시 정보만 있다 (점수·수치 없음)

export const listUniversities = (q) =>
  api(`/mock-exams/universities${q?.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`)

export const getUniversity = (universityId) => api(`/mock-exams/universities/${universityId}`)

export const listUnitExams = (unitId) => api(`/mock-exams/units/${unitId}/practical-exams`)

/** v1.5 대학 → 학년도 → 학과 → 수시·정시 → 실기 문제 (학과마다 독립, 공통 실기는 같은 실기고사 ID) */
export const getSelection = (universityId) =>
  api(`/mock-exams/universities/${universityId}/selection`)

/** departmentId: 고른 학과 (이 실기고사와 연결된 학과만) */
export const getExam = (examId, departmentId) =>
  api(
    `/mock-exams/practical-exams/${examId}${departmentId ? `?department_id=${departmentId}` : ''}`,
  )

/** 응시 시작. 같은 실기고사를 진행 중이면 그 응시를 그대로 돌려줌 (이어서 진행) */
export const startAttempt = (examId, departmentId) =>
  api('/mock-exams/attempts', {
    method: 'POST',
    body: { exam_id: examId, department_id: departmentId ?? null },
  })

/** status: IN_PROGRESS | SUBMITTED (없으면 전체) */
export const listAttempts = (status) =>
  api(`/mock-exams/attempts${status ? `?status=${status}` : ''}`)

export const getAttempt = (attemptId) => api(`/mock-exams/attempts/${attemptId}`)

export const submitAttempt = (attemptId, finalPhotoId) =>
  api(`/mock-exams/attempts/${attemptId}/submit`, {
    method: 'POST',
    body: { final_photo_id: finalPhotoId },
  })

/** 진행 중 응시 취소 (작품·사진 삭제) */
export const abandonAttempt = (attemptId) =>
  api(`/mock-exams/attempts/${attemptId}`, { method: 'DELETE' })

/** v1.5 합격작 비교 분석 요청 (같은 사진으로 진행 중·완료면 현재 상태만 돌려줌) */
export const requestAnalysis = (attemptId) =>
  api(`/mock-exams/attempts/${attemptId}/analysis`, { method: 'POST' })

/** 아카이브 작품 → 연결된 실기 모의고사 (아니면 404) */
export const getArtworkMockExam = (artworkId) => api(`/mock-exams/artworks/${artworkId}`)
