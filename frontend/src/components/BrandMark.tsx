/** The Cutline mark: a disc sliced on a rising diagonal, the halves slid apart. */
export function BrandMark({ size = 24 }: { size?: number }) {
  return (
    <svg
      className="brand-mark"
      viewBox="96 96 320 320"
      width={size}
      height={size}
      aria-hidden
    >
      <path
        d="M126.2 296.6L403.6 184.5A150 150 0 0 0 126.2 296.6Z"
        fill="currentColor"
      />
      <path
        d="M108.4 327.5L385.8 215.4A150 150 0 0 1 108.4 327.5Z"
        fill="var(--accent)"
      />
    </svg>
  );
}
