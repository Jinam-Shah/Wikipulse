import PostgresAdapter from "@auth/pg-adapter";
import bcrypt from "bcryptjs";
import NextAuth, { type NextAuthConfig } from "next-auth";
import Credentials from "next-auth/providers/credentials";
import Google from "next-auth/providers/google";
import { z } from "zod";

import { clearFailures, recordFailure, tooManyFailures } from "@/lib/attempts";
import { pool } from "@/lib/db";

// Auth.js v5. Users and OAuth accounts live in Postgres (tables from migration 0007, the
// schema @auth/pg-adapter expects). Sessions are signed JWT cookies, which the
// Credentials (email + password) provider requires. Google sign-in is switched on only
// when AUTH_GOOGLE_ID / AUTH_GOOGLE_SECRET are set.

const credentials = z.object({
  email: z.email().max(255),
  password: z.string().min(1).max(200),
});

const providers: NextAuthConfig["providers"] = [
  Credentials({
    credentials: { email: { label: "Email" }, password: { label: "Password", type: "password" } },
    async authorize(raw) {
      const parsed = credentials.safeParse(raw);
      if (!parsed.success) return null;
      const email = parsed.data.email.toLowerCase();
      if (tooManyFailures(email)) return null;
      const { rows } = await pool.query(
        "SELECT id, name, email, image, password_hash FROM users WHERE lower(email) = $1",
        [email],
      );
      const user = rows[0];
      const ok = user?.password_hash
        ? await bcrypt.compare(parsed.data.password, user.password_hash)
        : false;
      if (!ok) {
        recordFailure(email);
        return null;
      }
      clearFailures(email);
      return { id: String(user.id), name: user.name, email: user.email, image: user.image };
    },
  }),
];

export const googleEnabled = Boolean(process.env.AUTH_GOOGLE_ID && process.env.AUTH_GOOGLE_SECRET);
if (googleEnabled) providers.push(Google);

export const { handlers, auth, signIn, signOut } = NextAuth({
  adapter: PostgresAdapter(pool),
  session: { strategy: "jwt", maxAge: 30 * 24 * 3600 },
  providers,
  pages: { signIn: "/signin" },
  trustHost: true,
  callbacks: {
    jwt({ token, user }) {
      if (user?.id) token.uid = user.id;
      return token;
    },
    session({ session, token }) {
      if (token.uid && session.user) session.user.id = String(token.uid);
      return session;
    },
  },
});

/** The signed-in user's id, or null. */
export async function currentUserId(): Promise<string | null> {
  const session = await auth();
  return session?.user?.id ?? null;
}
