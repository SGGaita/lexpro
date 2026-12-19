import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";

const eslintConfig = defineConfig([
  ...nextVitals,
  {
    rules: {
      // Apostrophes in JSX text render fine; escaping them adds noise.
      "react/no-unescaped-entities": "off",
      // React Compiler advice on effects in existing screens: warn, fix as screens are reworked.
      "react-hooks/set-state-in-effect": "warn",
      "react-hooks/preserve-manual-memoization": "warn",
      "react-hooks/purity": "warn",
    },
  },
  globalIgnores([
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    "public/prototype/**", // static clickable prototype, not app code
    "playwright-report/**",
    "test-results/**",
  ]),
]);

export default eslintConfig;
