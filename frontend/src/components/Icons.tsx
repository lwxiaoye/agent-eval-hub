export function BrandMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden="true">
      <rect x="2" y="2" width="6" height="6" rx="1.6" fill="currentColor" opacity="0.45" />
      <rect x="10" y="2" width="6" height="6" rx="1.6" fill="currentColor" />
      <rect x="2" y="10" width="6" height="6" rx="1.6" fill="currentColor" />
      <circle cx="13" cy="13" r="2.8" fill="currentColor" opacity="0.72" />
    </svg>
  );
}

export function OverviewIcon() {
  return (
    <svg className="kb-ico t-indigo" viewBox="0 0 16 16">
      <rect className="body" x="1.5" y="1.5" width="13" height="13" rx="3" />
      <rect className="accent bar-1" x="4" y="8.5" width="2" height="4" rx="0.8" />
      <rect className="accent bar-2" x="7" y="5.5" width="2" height="7" rx="0.8" />
      <rect className="accent bar-3" x="10" y="7" width="2" height="5.5" rx="0.8" />
    </svg>
  );
}

export function DatasetsIcon() {
  return (
    <svg className="kb-ico t-jade" viewBox="0 0 16 16">
      <path className="body" d="M2 4.5C2 3.1 4.7 2 8 2s6 1.1 6 2.5v7C14 12.9 11.3 14 8 14s-6-1.1-6-2.5v-7z" />
      <ellipse className="accent pop-up" cx="8" cy="4.5" rx="4.6" ry="1.6" />
    </svg>
  );
}

export function CompareIcon() {
  return (
    <svg className="kb-ico t-iris" viewBox="0 0 16 16">
      <rect className="body" x="2" y="2.5" width="12" height="11" rx="2.5" />
      <path className="accent slide-r" d="M4.5 6.2h7a.7.7 0 0 1 0 1.4h-7a.7.7 0 0 1 0-1.4z" />
      <path className="accent slide-r2" d="M4.5 9.4h4.6a.7.7 0 0 1 0 1.4H4.5a.7.7 0 0 1 0-1.4z" />
    </svg>
  );
}

export function TracesIcon() {
  return (
    <svg className="kb-ico" viewBox="0 0 16 16">
      <circle className="body" cx="8" cy="8" r="6.2" />
      <path className="accent spin-hand" d="M8 4.4a.75.75 0 0 1 .75.75v2.75l2 1.2a.75.75 0 1 1-.76 1.3L7.6 9a.75.75 0 0 1-.35-.64V5.15A.75.75 0 0 1 8 4.4z" />
    </svg>
  );
}

export function AgentsIcon() {
  return (
    <svg className="kb-ico t-indigo" viewBox="0 0 16 16">
      <rect className="body" x="2" y="2" width="12" height="12" rx="3.2" />
      <circle className="accent pulse-core" cx="8" cy="8" r="2.5" />
    </svg>
  );
}

export function CheckSvg() {
  return (
    <svg width="12" height="12" viewBox="0 0 16 16" fill="none">
      <path d="M3.5 8.2L6.6 11.3L12.5 5.2" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
