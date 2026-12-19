interface ImportMetaEnv {
  /** Backend base URL without the /api suffix. Defaults to http://localhost:8000. */
  readonly VITE_API_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
