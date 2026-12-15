// Satisfaction stars. `value` comes from the server (SPEC 18.3); this only draws it.
export default function Stars({ value, max, size = 'md' }: { value: number; max: number; size?: 'md' | 'lg' }) {
  const filled = Math.round(value)
  return (
    <span className={`stars stars-${size}`} aria-label={`만족도 별 ${value} / ${max}`}>
      {Array.from({ length: max }, (_, i) => (
        <span key={i} className={i < filled ? 'star on' : 'star'} aria-hidden="true">★</span>
      ))}
    </span>
  )
}
