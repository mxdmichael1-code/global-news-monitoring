/**
 * Optional Cloudflare D1 adapter / 可选的 Cloudflare D1 适配器。
 *
 * This module belongs to the edge-hosting layer. The intelligence source
 * registry itself is stored by the separate FastAPI/SQLAlchemy backend, so
 * importing this helper does not connect to `backend/source_registry.db`.
 * 当前情报来源注册表由 FastAPI/SQLAlchemy 后端保存；这里不会连接后端数据库。
 */
import { env } from "cloudflare:workers";
import { drizzle } from "drizzle-orm/d1";
import * as schema from "./schema";

/** Return a typed Drizzle client for the Worker binding named `DB`. / 获取名为 `DB` 的边缘数据库客户端。 */
export function getDb() {
  // Fail with setup guidance instead of allowing an undefined binding to cause
  // a less understandable error inside Drizzle. / 缺少绑定时尽早给出配置提示。
  if (!env.DB) {
    throw new Error(
      "Cloudflare D1 binding `DB` is unavailable. Set the `d1` field in .openai/hosting.json to `DB` or let your control plane inject the real binding values before using the database."
    );
  }

  // Supplying the schema gives Drizzle type information; it does not create or
  // migrate tables. / schema 只提供类型，建表仍需生成并应用 migration。
  return drizzle(env.DB, { schema });
}
