import { defineConfig } from "drizzle-kit";

// Optional edge-database migrations. The intelligence source registry currently
// lives in the FastAPI SQLAlchemy database, not in this placeholder schema.
export default defineConfig({
  out: "./drizzle",
  schema: "./db/schema.ts",
  dialect: "sqlite",
});
