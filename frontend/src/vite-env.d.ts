// Types the env vars this app reads, so they're `string | undefined` rather than `any`.
interface ImportMetaEnv {
  readonly VITE_API_URL?: string
}
