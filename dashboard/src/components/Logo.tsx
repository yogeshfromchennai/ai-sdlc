/** The dashboard's mark: the SDLC loop with an AI spark at its centre. Takes the current text colour. */
export function Logo({ size = 22 }: { size?: number }) {
  return (
    <svg className="logo" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <path d="M16 4a12 12 0 1 1-11.3 8" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" />
      <path d="M2.5 7.5l2.2 4.8 4.8-2" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round"
        strokeLinejoin="round" />
      <path d="M16 10.5l1.6 3.9 3.9 1.6-3.9 1.6-1.6 3.9-1.6-3.9-3.9-1.6 3.9-1.6z" fill="currentColor" />
    </svg>
  );
}
