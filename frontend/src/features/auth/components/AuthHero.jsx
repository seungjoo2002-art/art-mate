import BrandLogo from '../../../components/brand/BrandLogo'
import styles from './AuthHero.module.css'

/** 가입 마무리 등 상단: 서비스 로고(visual을 주면 대신 표시, null이면 없음) + 제목 + 설명 (가운데 정렬) */
export default function AuthHero({ title, description, large = false, visual }) {
  return (
    <div className={styles.hero}>
      {visual === undefined ? (
        <BrandLogo size={72} className={styles.logo} />
      ) : (
        visual
      )}
      <h1 className={`${styles.title} ${large ? styles.large : ''}`}>{title}</h1>
      {description && <p className={styles.description}>{description}</p>}
    </div>
  )
}
