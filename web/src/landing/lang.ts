const DEVANAGARI = /[ऀ-ॿ]/

/** `lang="hi"` for text that carries Devanagari, so screen readers switch voice. */
export function hiLang(text: string): 'hi' | undefined {
  return DEVANAGARI.test(text) ? 'hi' : undefined
}
