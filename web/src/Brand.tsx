import "./brand.css";

/** The Tavan mark: a solid T with the accent block that stands for the graph. */
export function BrandMark({ size = 32 }: { size?: number }) {
  return (
    <span className="brand-mark" aria-hidden="true">
      <svg
        viewBox="0 0 32 32"
        width={size}
        height={size}
        fill="none"
        aria-hidden="true"
      >
        <path d="M4 6h24v6H19v15h-6V12H4z" fill="currentColor" />
        <path d="M23 18h5v5h-5z" fill="#75a7ff" />
      </svg>
    </span>
  );
}

/** Ontorbit wordmark; reuse the approved blue Tavan mark. */
export function BrandWordmark() {
  return (
    <b className="brand-wordmark">
      Ont<span>orbit</span>
    </b>
  );
}

/** Mark plus wordmark, for places that show the product identity as one lockup. */
export function BrandLockup({ size = 32 }: { size?: number }) {
  return (
    <span className="brand-lockup">
      <BrandMark size={size} />
      <BrandWordmark />
    </span>
  );
}
