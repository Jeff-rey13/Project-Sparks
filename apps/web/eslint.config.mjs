import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // Vendored shadcn-glass-ui v2.11.2 source (see src/components/glass/README.md); kept as upstream wrote it.
    "src/components/glass/**",
    "src/lib/theme-context.tsx",
    "src/lib/utils.ts",
    "src/lib/hooks/**",
    "src/lib/variants/**",
  ]),
]);

export default eslintConfig;
