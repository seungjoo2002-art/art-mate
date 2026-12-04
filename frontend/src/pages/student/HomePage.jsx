import { useCallback } from 'react'
import {
  ChevronRight,
  ClipboardPen,
  Clock,
  GraduationCap,
  Palette,
  PenLine,
  Timer,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../app/providers/AuthContext'
import Highlight from '../../components/decor/Highlight'
import PaintSplash from '../../components/decor/PaintSplash'
import PawPrints from '../../components/decor/PawPrints'
import MascotCheer from '../../components/mascot/MascotCheer'
import { listArtworks } from '../../features/artworks/api'
import GalleryStrip from '../../features/artworks/components/GalleryStrip'
import { tabColor } from '../../features/artworks/sectionTabs'
import tabStyles from '../../features/artworks/SectionTabs.module.css'
import { getWeaknesses, listRecommendations } from '../../features/growth/api'
import BriefingCard from '../../features/growth/components/BriefingCard'
import { mockExamCount, pickNextPractice } from '../../features/growth/nextPractice'
import { MOCK_EXAM_PAINT } from '../../features/mockExams/view'
import { useAsync } from '../../hooks/useAsync'
import { useOptions } from '../../hooks/useOptions'
import { labelOf } from '../../lib/options'
import { formatToday } from '../../utils/date'
import styles from './HomePage.module.css'

async function loadHome() {
  const [analysis, recommendations, recent] = await Promise.all([
    getWeaknesses(),
    listRecommendations().catch(() => ({ items: [] })),
    listArtworks({ limit: 4 }),
  ])
  return { analysis, recommendations: recommendations.items, recent: recent.items }
}

/** 홈 (VER.2): 고양이 인사 · 바로 시작 · 브리핑 · 학습 현황 · 오늘의 추천 연습 · 최근 작품 */
export default function HomePage() {
  const { profile } = useAuth()
  const load = useCallback(() => loadHome(), [])
  const { data } = useAsync(load)

  return (
    <>
      <MascotCheer as="h1" size="lg" pose="artist" eyebrow={formatToday()}>
        {profile.display_name}님, 오늘도 <Highlight>그려 볼까요?</Highlight>
        <PaintSplash />
      </MascotCheer>
      <QuickStart />
      {/* v1.2 오늘의 브리핑: 자체 조회·오류 처리 (다른 카드가 실패해도 보이게) */}
      <BriefingCard userId={profile.id} />

      {data && (
        <>
          <Stats analysis={data.analysis} />
          <TodayPractice analysis={data.analysis} recommendations={data.recommendations} />
          <RecentArtworks artworks={data.recent} />
          <p className={styles.footnote}>
            브리핑과 추천 연습은 확정된 첨삭 기록을 기준으로 정리합니다. 작품 사진으로 실력을 평가한
            결과가 아닙니다.
          </p>
        </>
      )}
    </>
  )
}

/**
 * 바로 시작: 모눈 도화지 타일 세 개 (연습 탭과 같은 곳·같은 색으로).
 * 실기 모의고사는 대학 선택 화면으로 바로 (실기시험 연습과 다른 기능)
 */
const QUICK_TILES = [
  {
    to: '/artworks/new',
    paint: 'var(--color-primary)',
    icon: PenLine,
    title: '새 작품 기록',
    description: '단계별로 기록해요',
  },
  {
    to: '/artworks/new?mode=exam',
    paint: tabColor(2),
    icon: Timer,
    title: '실기시험 연습',
    description: '시간 재며 그려요',
  },
  {
    to: '/mock-exams/universities',
    paint: MOCK_EXAM_PAINT,
    icon: GraduationCap,
    title: '실기 모의고사',
    description: '대학별 기출 연습',
  },
]

function QuickStart() {
  return (
    <nav className={styles.quick} aria-label="바로 시작">
      {QUICK_TILES.map(({ to, paint, icon: Icon, title, description }) => (
        <Link key={to} to={to} className={styles.quickTile} style={{ '--paint': paint }}>
          <span className={styles.quickIcon}>
            <Icon size={22} aria-hidden />
          </span>
          <strong>{title}</strong>
          <small>{description}</small>
        </Link>
      ))}
    </nav>
  )
}

/** 학습 현황: 물감 점 타일 세 개 */

function Stats({ analysis }) {
  const minutes = analysis.time_stats?.total_minutes ?? 0
  const time =
    minutes > 0 && minutes < 60 ? [minutes, '분'] : [Math.round((minutes / 60) * 10) / 10, '시간']
  return (
    <section className={styles.section}>
      <SectionHeader title="학습 현황" to="/archive" action="아카이브 보기" />
      <div className={styles.stats}>
        <Stat label="작품" value={analysis.totals.artwork_count} unit="점" icon={Palette} />
        <Stat label="시험 기록" value={mockExamCount(analysis)} unit="회" icon={ClipboardPen} />
        <Stat label="기록 시간" value={time[0]} unit={time[1]} icon={Clock} />
      </div>
    </section>
  )
}

function TodayPractice({ analysis, recommendations }) {
  const options = useOptions()
  const card = pickNextPractice(analysis, recommendations)
  const chip = card.category
    ? options
      ? labelOf(options.weakness_categories, card.category)
      : null
    : '첫 작품 기록'

  return (
    <section className={tabStyles.card} style={{ '--tab': tabColor(1) }}>
      <h2 className={tabStyles.tab}>오늘의 추천 연습</h2>
      {chip && <small className={tabStyles.cardMeta}>{chip}</small>}
      <span className={styles.practiceLabel}>{card.label}</span>
      <p className={styles.cardTitle}>{card.title}</p>
      {card.method && <p className={styles.muted}>{card.method}</p>}
      <Link to={card.to} className={styles.cta}>
        {card.action} <ChevronRight size={18} aria-hidden />
      </Link>
    </section>
  )
}

function RecentArtworks({ artworks }) {
  return (
    <section className={styles.section}>
      <SectionHeader title="최근 작품" to="/archive" action="전체 보기" paws />
      {artworks.length ? (
        <GalleryStrip artworks={artworks} />
      ) : (
        <p className={styles.muted}>아직 기록한 작품이 없어요.</p>
      )}
    </section>
  )
}

function SectionHeader({ title, to, action, paws = false }) {
  return (
    <div className={styles.sectionHeader}>
      <h2 className={styles.heading}>
        {title}
        {paws && <PawPrints />}
      </h2>
      {to && (
        <Link to={to} className={styles.more}>
          {action} <ChevronRight size={18} aria-hidden />
        </Link>
      )}
    </div>
  )
}

/** 학습 현황 타일: 항목 아이콘(주황) · 숫자 · 단위 · 이름 */
function Stat({ label, value, unit, icon: Icon }) {
  return (
    <div className={styles.stat}>
      <Icon className={styles.statIcon} size={18} strokeWidth={2} aria-hidden />
      <span>
        <strong className={styles.statValue}>{value}</strong>
        <span className={styles.unit}>{unit}</span>
      </span>
      <span className={styles.small}>{label}</span>
    </div>
  )
}
