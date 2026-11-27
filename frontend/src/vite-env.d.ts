/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Origin of the API; empty for same origin. Public: never a secret. */
  readonly VITE_API_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
