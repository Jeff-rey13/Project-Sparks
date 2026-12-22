# Glass components (vendored)

The glass UI components in this folder come from **shadcn-glass-ui v2.11.2**
(https://github.com/Yhooi2/shadcn-glass-ui-library, tag `v2.11.2`, commit `1e2c766db2114c01ee05c20c93cd8a4370fe3991`).
The repository's `LICENSE` at that tag is Apache License 2.0 (the npm listing says MIT). The Apache 2.0 text is kept in
[`LICENSE`](./LICENSE) and its terms are followed here.

## Why the source is copied instead of installed

The npm package's TypeScript declarations point at files that are not shipped, so imported components are untyped,
and the package pulls in dependencies Sparks does not need (a Vite plugin, a second animation library). Copying the
source keeps the components typed under Sparks' strict settings and makes the code part of this repository.
This follows the library's documented shadcn-registry install route.

## What was copied

| From upstream `src/` | Here |
| --- | --- |
| `components/glass/ui/*` (card, glass-card, button, input, badge, tabs, tooltip, sheet, modal, skeleton, alert) | `src/components/glass/ui/` |
| `components/glass/specialized/animated-background-glass.tsx` | `src/components/glass/specialized/` |
| `components/glass/primitives/*` | `src/components/glass/primitives/` |
| `lib/utils.ts`, `lib/theme-context.tsx`, `lib/hooks/use-focus.ts`, `lib/hooks/use-hover.ts`, `lib/variants/*` (only those the components above use) | same paths under `src/lib/` |
| `styles/tokens/*`, `styles/themes/glass.css`, `styles/themes/light.css`, `styles/utilities/*` | `src/styles/glass/` |

## Changes made (each changed file says so in its header)

- Removed the per-component `import '@/glass-theme.css'`. The library CSS is imported once from `src/app/globals.css`
  (the upstream entry file also imports Tailwind, which would load it twice).
- Added `"use client"` to components and hooks, which Next.js App Router needs.
- Not copied: the aurora theme, demo tokens, and the upstream base rule that removes focus outlines on every element
  (Sparks keeps visible focus styles for keyboard users).

## Sparks' own additions (not upstream code)

- `src/styles/glass/sparks-sea.css`: the teal sea theme. It overrides only the library's documented theme tokens
  (`--semantic-*`, `--glass-bg-*`, `--bg-*`, `--orb-*`, a few glows, `--blur`), as the library's Theme Creation Guide
  describes. Panels are denser than the library default so data stays legible.
- `FollowColorScheme` in `src/app/providers.tsx`: the library theme follows the OS setting (dark = `glass`, light = `light`).

## Updating

Copy the same files from a newer tag, re-apply the two changes above, and run `pnpm lint`, `pnpm exec tsc --noEmit`,
`pnpm test` and the Playwright smoke test. These paths are excluded from ESLint in `eslint.config.mjs`.
