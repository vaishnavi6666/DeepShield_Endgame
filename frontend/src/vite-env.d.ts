/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Groq API key for contact AI replies (prefer server-side proxy in production). */
  readonly VITE_GROQ_API_KEY?: string;
  /** e.g. llama-3.3-70b-versatile or mixtral-8x7b-32768 */
  readonly VITE_GROQ_MODEL?: string;
}
