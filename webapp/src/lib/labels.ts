import type { Category, Role, SpaceType } from "../api/schemas";
import type { Lang, MessageKey } from "../i18n";

export function categoryName(category: Category, lang: Lang): string {
  return lang === "uz" ? category.name_uz : category.name_en;
}

export function personName(p: { first_name: string | null; username: string | null }): string {
  return p.first_name ?? (p.username ? `@${p.username}` : "—");
}

export const SPACE_TYPE_KEY: Readonly<Record<SpaceType, MessageKey>> = {
  personal: "space_personal",
  team: "space_team",
  trip: "space_trip",
  project: "space_project",
};

export const SPACE_ICON: Readonly<Record<SpaceType, string>> = {
  personal: "👤",
  team: "👥",
  trip: "✈️",
  project: "💼",
};

export const ROLE_KEY: Readonly<Record<Role, MessageKey>> = {
  owner: "role_owner",
  admin: "role_admin",
  member: "role_member",
  viewer: "role_viewer",
};
