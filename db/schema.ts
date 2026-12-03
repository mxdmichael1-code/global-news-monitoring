/**
 * Optional edge schema / 可选的边缘数据库结构。
 *
 * It is intentionally empty because product intelligence data lives in the
 * FastAPI SQLAlchemy models under `backend/app/models.py`. Add Drizzle tables
 * here only for frontend/Worker-owned data, then generate a migration with
 * `npm run db:generate`. See `examples/d1/db/schema.ts` for an opt-in example.
 * 此处只应添加由前端或 Worker 独立拥有的数据表，不要复制后端情报表。
 */
export {};
