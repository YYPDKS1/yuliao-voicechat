interface LogoProps {
  size?: number;
  className?: string;
}

export function Logo({ size = 24, className }: LogoProps) {
  return (
    <span className={`logo ${className || ''}`} style={{ width: size, height: size }} aria-hidden="true">
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none">
        <rect x="3.2" y="9.8" width="2.6" height="4.4" rx="1.3" fill="currentColor" />
        <rect x="7.6" y="6.2" width="2.6" height="11.6" rx="1.3" fill="currentColor" />
        <rect x="12" y="3.6" width="2.6" height="16.8" rx="1.3" fill="currentColor" />
        <rect x="16.4" y="7.6" width="2.6" height="8.8" rx="1.3" fill="currentColor" />
      </svg>
    </span>
  );
}