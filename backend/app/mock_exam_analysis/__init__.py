"""실기 모의고사 합격작 비교 분석 엔진 (v1.5): OpenCV 전처리·정량 지표 + Gemini 특징 + 자체 통계.

- imaging: 이미지 검사·전처리(합격작과 학생 작품 공통)
- metrics: OpenCV 정량 지표 (내부 전용, 점수 아님)
- taxonomy: 표준 미술적 특징 분류
- gemini_vision: Gemini 멀티모달 호출 (구조화 JSON, 사용량)
- prompts: 프롬프트·응답 스키마·검증
- aggregate: 학년도별 공통 특징·두 학년도 공통 경향 (빈도는 Python이 계산)
- compare: 학생 작품과 같은 실기고사 합격작 비교

이미지 분석은 CPU만 쓴다 (GPU·대형 로컬 모델 없음). 원본은 바꾸지 않는다.
"""
