import { cx } from "@/components/ui";

/**
 * Albie the albatross, the Sparks mascot (artwork in docs/brand/sparks-mark.svg).
 * Flies in when mounted, then stands with a slow bob. While `busy`, he flaps and the radio signal pulses.
 * All motion is off under prefers-reduced-motion (see .albie in globals.css).
 */
export function Albie({ size = 44, busy = false, className }: { size?: number; busy?: boolean; className?: string }) {
  return (
    <svg
      viewBox="95 96 350 360"
      width={size}
      height={size * (360 / 350)}
      aria-hidden
      className={cx("albie shrink-0 overflow-visible", busy && "albie-busy", className)}
    >
      <g className="albie-signal" fill="none" stroke="#f2b84b" strokeWidth={9} strokeLinecap="round">
        <circle cx="392" cy="138" r="13" fill="#f2b84b" stroke="none" />
        <path d="M368 124 A27 27 0 0 0 368 152" />
        <path d="M416 124 A27 27 0 0 1 416 152" />
      </g>
      <g className="albie-body" stroke="#0a2628" strokeWidth={9} strokeLinejoin="round" strokeLinecap="round">
        <path d="M232 408 L226 432 L206 446 L262 446 L246 432 L246 408Z" fill="#f5a04a" />
        <path d="M294 410 L292 434 L274 448 L330 448 L310 434 L308 410Z" fill="#f5a04a" />
        <path d="M218 150 Q220 124 238 132 Q244 112 260 128 Q274 122 270 150Z" fill="#f4fbfa" />
        <path d="M198 306 C196 248 244 224 292 232 C350 244 374 300 364 350 C354 400 306 422 262 418 C216 414 200 370 198 306Z" fill="#f4fbfa" />
        <g className="albie-wing">
          <path d="M262 300 C302 268 364 290 400 346 C410 362 404 374 388 372 C342 368 292 362 270 346 C252 332 250 312 262 300Z" fill="#b9c6c8" />
          <path d="M300 336 C330 340 356 346 382 360" fill="none" strokeWidth={6} />
          <path d="M296 318 C322 318 346 326 366 340" fill="none" strokeWidth={6} />
        </g>
        <circle cx="232" cy="214" r="78" fill="#f4fbfa" />
        <path d="M216 186 C182 176 132 184 112 210 C100 228 106 254 122 264 C124 248 134 238 150 236 C180 234 206 242 224 238 C236 222 232 196 216 186Z" fill="#f5a04a" />
        <path d="M224 226 C196 222 166 224 146 232" fill="none" strokeWidth={6} />
        <circle cx="262" cy="198" r="21" fill="#0a2628" stroke="none" />
        <circle cx="269" cy="190" r="7.5" fill="#ffffff" stroke="none" />
        <circle cx="255" cy="207" r="3" fill="#ffffff" stroke="none" />
        <ellipse cx="190" cy="200" rx="7" ry="3.5" fill="#0a2628" opacity="0.7" stroke="none" />
        <ellipse cx="270" cy="238" rx="13" ry="7.5" fill="#f4a7b4" opacity="0.85" stroke="none" />
      </g>
    </svg>
  );
}
