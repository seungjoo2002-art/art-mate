import { api } from '../../lib/api'

// v1.6.2 운영자(ADMIN) AI 안전 신고 검토
export const listSafetyReports = (status) =>
  api(`/admin/ai-safety-reports?limit=100${status ? `&status=${status}` : ''}`)
export const getSafetyReport = (id) => api(`/admin/ai-safety-reports/${id}`)
export const updateSafetyReport = (id, body) =>
  api(`/admin/ai-safety-reports/${id}`, { method: 'PATCH', body })
