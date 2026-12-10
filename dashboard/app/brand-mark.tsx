// Awaaz Setu's own mark: a bridge ("setu") inside a saffron ring. Deliberately not a
// state emblem or department logo.
export default function BrandMark({ className = "h-12 w-12" }: { className?: string }) {
  return (
    <svg viewBox="0 0 48 48" className={className} aria-hidden focusable="false">
      <circle cx="24" cy="24" r="23" fill="#15366a" />
      <circle cx="24" cy="24" r="19.5" fill="none" stroke="#ff9933" strokeWidth="1.5" />
      <path d="M11 31 Q24 13 37 31" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" />
      <path d="M9.5 31 H38.5" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" />
      <path d="M17.5 31 V25 M24 31 V22 M30.5 31 V25" stroke="#fff" strokeWidth="1.6" strokeLinecap="round" />
      <path d="M14 35.5 H34" stroke="#3bb143" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}
