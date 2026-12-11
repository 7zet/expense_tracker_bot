import { createContext, useContext } from "react";

import type { ApiClient } from "./api/client";
import type { Me, Space } from "./api/schemas";

export interface AppValue {
  client: ApiClient;
  me: Me;
  spaces: Space[];
  /** Today in the user's time zone ("YYYY-MM-DD"). */
  today: string;
}

export const AppContext = createContext<AppValue | null>(null);

export function useApp(): AppValue {
  const value = useContext(AppContext);
  if (!value) throw new Error("AppContext missing");
  return value;
}
