import { ApiError } from "../api/client";
import type { MessageKey } from "../i18n";

/** Map an API / network error to a user-facing message key. */
export function errorKey(error: unknown): MessageKey {
  if (!(error instanceof ApiError)) return "error_generic";
  switch (error.code) {
    case "network":
      return "error_network";
    case "forbidden":
      return "error_forbidden";
    case "not_found":
      return "error_not_found";
    case "space_archived":
      return "error_space_archived";
    case "rate_limited":
      return "error_rate_limited";
    case "init_data_missing":
      return "open_in_telegram";
    case "init_data_expired":
    case "init_data_invalid":
      return "session_expired";
    case "user_not_registered":
    case "user_not_onboarded":
      return "not_registered";
    default:
      return "error_generic";
  }
}
