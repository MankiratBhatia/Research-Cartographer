import js from "@eslint/js";
import { defineConfig, globalIgnores } from "eslint/config";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import globals from "globals";
import tseslint from "typescript-eslint";

const UNSAFE_HTML = "API and paper text is untrusted: render it as text, never as HTML.";

/** Banned everywhere: every way of turning a string into markup or code. */
const unsafeHtml = [
  { selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']", message: UNSAFE_HTML },
  {
    selector: "MemberExpression[property.name=/^(innerHTML|outerHTML|srcdoc)$/]",
    message: UNSAFE_HTML,
  },
  {
    selector: "JSXAttribute[name.name=/^srcdoc$/i]",
    message: UNSAFE_HTML,
  },
  {
    selector:
      "CallExpression[callee.property.name=/^(insertAdjacentHTML|createContextualFragment|parseFromString)$/]",
    message: UNSAFE_HTML,
  },
  {
    selector: "CallExpression[callee.object.name='document'][callee.property.name=/^write(ln)?$/]",
    message: UNSAFE_HTML,
  },
];

const UNSAFE_URL =
  "Navigation targets must come from a vetted builder (arXiv links from validated ids), not raw strings.";

/** URL sinks a `javascript:` string could reach. JSX `href` gets a safe-link component in C5. */
const unsafeUrl = [
  {
    selector: "CallExpression[callee.object.name='window'][callee.property.name='open']",
    message: UNSAFE_URL,
  },
  {
    selector: "AssignmentExpression[left.property.name=/^(href|src|action|formAction|location)$/]",
    message: UNSAFE_URL,
  },
  {
    selector:
      "CallExpression[callee.property.name='setAttribute'][arguments.0.value=/^(href|src|srcdoc|action|formaction)$/i]",
    message: UNSAFE_URL,
  },
  {
    selector:
      "CallExpression[callee.object.name='location'][callee.property.name=/^(assign|replace)$/]",
    message: UNSAFE_URL,
  },
];

/** Build-time variables are read in src/lib/env.ts only, so exactly one reaches the browser. */
const envAccess = [
  {
    selector:
      "MemberExpression[object.object.type='MetaProperty'][object.property.name='env'][property.name=/^VITE_/]",
    message: "Read VITE_ variables only in src/lib/env.ts.",
  },
  {
    selector:
      "MemberExpression[computed=true][object.type='MemberExpression'][object.object.type='MetaProperty']",
    message: "No computed access to import.meta.env.",
  },
  {
    // `const { VITE_X } = import.meta.env`, `const e = import.meta.env`, f(import.meta.env), …
    selector:
      ":matches(VariableDeclarator, AssignmentExpression, CallExpression, SpreadElement, Property, ReturnStatement, ArrayExpression) > MemberExpression[object.type='MetaProperty'][property.name='env']",
    message: "Do not pass import.meta.env around; read single values in src/lib/env.ts.",
  },
];

export default defineConfig([
  globalIgnores(["dist", "coverage", "playwright-report", "test-results", "src/api/schema.gen.ts"]),
  {
    files: ["**/*.{ts,tsx}"],
    extends: [js.configs.recommended, tseslint.configs.recommendedTypeChecked],
    languageOptions: {
      parserOptions: {
        project: ["./tsconfig.test.json", "./tsconfig.node.json"],
        tsconfigRootDir: import.meta.dirname,
      },
    },
    rules: {
      "no-restricted-syntax": ["error", ...unsafeHtml, ...unsafeUrl, ...envAccess],
      "no-eval": "error",
      "no-new-func": "error",
      "no-script-url": "error",
      "@typescript-eslint/no-implied-eval": "error",
      "@typescript-eslint/consistent-type-imports": "error",
    },
  },
  {
    files: ["src/**/*.{ts,tsx}"],
    extends: [reactHooks.configs.flat.recommended, reactRefresh.configs.vite],
    languageOptions: { globals: globals.browser },
  },
  {
    // Route tables export elements, not components; that is fine for fast refresh.
    files: ["src/app/routes.tsx"],
    rules: { "react-refresh/only-export-components": "off" },
  },
  {
    files: ["src/lib/env.ts"],
    rules: { "no-restricted-syntax": ["error", ...unsafeHtml, ...unsafeUrl] },
  },
  {
    files: ["scripts/**/*.ts", "e2e/**/*.ts", "*.config.ts"],
    languageOptions: { globals: globals.node },
  },
  {
    files: ["**/*.js"],
    extends: [js.configs.recommended],
    languageOptions: { globals: globals.node },
  },
  {
    // Served as-is to the browser (the no-flash theme bootstrap).
    files: ["public/**/*.js"],
    languageOptions: { sourceType: "script", globals: globals.browser },
  },
]);
