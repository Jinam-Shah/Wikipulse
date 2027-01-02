import "server-only";
import { Pool } from "pg";

// One pool per server process (reused across hot reloads in dev).
const g = globalThis as unknown as { wikipulsePool?: Pool };

export const pool =
  g.wikipulsePool ??
  new Pool({ connectionString: process.env.DATABASE_URL, max: 5, idleTimeoutMillis: 30_000 });

if (process.env.NODE_ENV !== "production") g.wikipulsePool = pool;
