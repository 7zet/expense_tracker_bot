/**
 * Categorical chart colors: the validated 8-slot reference palette (light / dark steps of the
 * same hues). Slots are assigned in fixed order; a 9th+ category folds into "Other" (gray).
 */
export const CATEGORICAL: Readonly<Record<"light" | "dark", readonly string[]>> = {
  light: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
  dark: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
};
export const OTHER_COLOR = { light: "#9a9a9a", dark: "#6f6f6f" } as const;
export const MAX_SLICES = 7; // + "Other"

export function currentScheme(): "light" | "dark" {
  const explicit = document.documentElement.dataset.theme;
  if (explicit === "light" || explicit === "dark") return explicit;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
