# WikiPulse web app (Next.js standalone server).
FROM node:22-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM node:22-slim AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN useradd --create-home --uid 10001 wikipulse
COPY --from=build --chown=wikipulse /app/.next/standalone ./
COPY --from=build --chown=wikipulse /app/.next/static ./.next/static
COPY --from=build --chown=wikipulse /app/public ./public
USER wikipulse
EXPOSE 3000
CMD ["node", "server.js"]
