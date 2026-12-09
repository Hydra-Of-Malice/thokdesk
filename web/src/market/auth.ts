import { ApiError } from '../lib/api'

/** True when the API wants the owner password: the page then shows the console sign-in. */
export function needsSignIn(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401
}
