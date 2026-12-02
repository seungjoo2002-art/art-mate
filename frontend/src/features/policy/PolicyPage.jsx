import TopBar from '../../components/layout/TopBar'
import bodyStyles from '../feedback/pages/FeedbackRecordPage.module.css'
import formStyles from '../feedback/components/ConsentForm.module.css'

// 개인정보 처리방침·AI 처리 안내 (v1.6, 로그인 없이 읽기). 가입 화면에서 연결.
// 근거: 개인정보 보호법 제22조의2(만 14세 미만 법정대리인 동의), 제28조의8(국외 이전 고지),
// OpenAI Services Agreement §3.3(c)(미성년자 보호자 동의, v1.6.3 민법 성년 만 19세 적용), Gemini API·Google Cloud 약관(18세 미만 이용 서비스 금지).

const SECTIONS = [
  [
    '수집하는 정보',
    '이메일·이름(닉네임)·역할(학생·강사)·학원 연결 정보, 작품 사진과 작업 기록, 녹음·대본·피드백, 실기 모의고사 응시 기록. AI 기능에 처음 동의할 때 생년월(연·월)만 저장해 나이 구간(만 14세 미만 / 만 14~18세 / 만 19세 이상)을 확인해요. 저장한 생년월은 바꿀 수 없고 AI 이용 연령 확인에만 써요.',
  ],
  ['이용 목적', '작품 아카이브, 강사 피드백, 성장 분석, 실기 모의고사, 선택한 AI 기능 제공.'],
  [
    '외부 AI 처리 (국외 이전)',
    'AI 첨삭 정리·성장 코칭·AI 수정본·실기 모의고사 합격작 비교를 직접 요청할 때만, 기능별로 따로 동의한 뒤 필요한 내용(확정된 첨삭 문장, 통계, 선택한 작품 사진)을 OpenAI, L.L.C.(미국)로 인터넷을 통해 보내요. 이름·학원·계정 정보는 보내지 않아요. OpenAI는 API로 받은 내용을 모델 학습에 쓰지 않고, 오남용 감시 기록을 최대 30일 보관할 수 있어요. 동의는 마이페이지 > 설정에서 언제든 철회할 수 있어요.',
  ],
  [
    '미성년자 보호',
    'ART MATE는 만 14세 이상만 가입할 수 있어요. 만 19세 미만(민법상 미성년자)의 외부 AI 기능은 부모 또는 법정대리인의 동의가 필요하며, AI 동의 화면에서 학생 본인이 보호자 동의를 받았음을 확인한 기록을 남겨요(보호자 본인 확인은 아니에요). 보호자 동의 확인 방식이 갖춰질 때까지 만 19세 미만의 외부 AI 기능은 이용할 수 없어요. AI 없이 쓰는 기능(작품 기록·사진·선생님 피드백·녹음·서버 음성 변환·아카이브·실기 모의고사 응시와 제출)은 그대로 이용할 수 있어요.',
  ],
  [
    'Google Gemini 미사용',
    'Google Gemini API와 Vertex AI 이용 약관은 만 18세 미만이 이용할 수 있는 서비스에서의 사용을 금지해요. 그래서 ART MATE 운영 서비스는 학생 데이터를 Google Gemini로 보내지 않아요.',
  ],
  [
    'AI 결과 안전',
    'AI가 만든 글과 사용자가 보낸 사진은 OpenAI 안전 검사(Moderation)를 거쳐, 부적절한 내용이 감지되면 결과를 보여 주지 않아요. 자해 등 위험 신호가 감지되면 AI 처리를 멈추고 상담 전화(109, 1388)를 안내해요. AI 결과에 이상하거나 불편한 내용이 있으면 선생님이나 소속 학원을 통해 알려 주세요.',
  ],
  [
    '보관과 삭제',
    '작품·기록·AI 결과는 직접 삭제할 때까지 비공개로 보관하고, 작품을 삭제하면 관련 사진과 AI 결과도 함께 지워요.',
  ],
  [
    '실기 모의고사 합격작 자료',
    '합격작 비교에 쓰는 합격작은 이용 권한을 확인한 재현작만 쓰며, 학생에게는 원본 이미지 대신 분석 요약만 보여 줘요. 대학의 공식 평가 기준이 아니에요.',
  ],
  ['권리', '마이페이지에서 내 정보를 고치고, 작품·기록을 삭제하고, AI 처리 동의를 철회할 수 있어요. 계정 삭제 등 그 밖의 요청은 소속 학원(강사)을 통해 운영자에게 전달해 주세요.'],
]

export default function PolicyPage() {
  return (
    <>
      <TopBar title="개인정보 처리방침" />
      <main className={`${bodyStyles.body} ${bodyStyles.left}`}>
        <div className={formStyles.form}>
          <div>
            <h2 className={formStyles.title}>개인정보 처리방침 · AI 처리 안내</h2>
            <p className={formStyles.sub}>2026년 12월 기준</p>
          </div>
          <dl className={formStyles.items}>
            {SECTIONS.map(([title, text]) => (
              <div key={title} className={formStyles.item}>
                <dt>{title}</dt>
                <dd>{text}</dd>
              </div>
            ))}
          </dl>
        </div>
      </main>
    </>
  )
}
