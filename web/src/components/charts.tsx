"use client";

import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";

import type { MinutePoint, PagePoint, TrendWindow } from "@/lib/types";

const hhmm = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });

export function EditsPerMinuteChart({ series }: { series: MinutePoint[] }) {
  const data = series.map((p) => ({ t: hhmm(p.minute), humans: p.edits - p.bot_edits, bots: p.bot_edits }));
  return (
    <div className="h-48 w-full" aria-label="Edits per minute, humans and bots">
      <ResponsiveContainer>
        <AreaChart data={data} margin={{ top: 5, right: 10, left: -20, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis dataKey="t" tick={{ fontSize: 11 }} minTickGap={30} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip />
          <Area isAnimationActive={false} type="monotone" dataKey="humans" stackId="1" stroke="#0369a1" fill="#7dd3fc" name="Human edits" />
          <Area isAnimationActive={false} type="monotone" dataKey="bots" stackId="1" stroke="#64748b" fill="#cbd5e1" name="Bot edits" />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function TrendChart({ windows }: { windows: TrendWindow[] }) {
  const data = windows.map((w) => ({ t: hhmm(w.window_start), edits: w.edits, z: Number(w.zscore.toFixed(1)) }));
  return (
    <div className="h-56 w-full" aria-label="Edits per 5 minutes during the trend">
      <ResponsiveContainer>
        <LineChart data={data} margin={{ top: 5, right: 10, left: -20, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis dataKey="t" tick={{ fontSize: 11 }} minTickGap={20} />
          <YAxis yAxisId="e" tick={{ fontSize: 11 }} />
          <YAxis yAxisId="z" orientation="right" tick={{ fontSize: 11 }} />
          <Tooltip />
          <Line isAnimationActive={false} yAxisId="e" type="monotone" dataKey="edits" stroke="#0369a1" name="Edits / 5 min" dot={false} />
          <Line isAnimationActive={false} yAxisId="z" type="monotone" dataKey="z" stroke="#f59e0b" name="Spike (z-score)" dot={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function PageActivityChart({ points }: { points: PagePoint[] }) {
  const data = points.map((p) => ({ t: hhmm(p.window_start), edits: p.edits, reverts: p.reverts }));
  return (
    <div className="h-40 w-full" aria-label="Edits per 5 minutes on this page">
      <ResponsiveContainer>
        <BarChart data={data} margin={{ top: 5, right: 10, left: -20, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis dataKey="t" tick={{ fontSize: 11 }} minTickGap={30} />
          <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
          <Tooltip />
          <Bar isAnimationActive={false} dataKey="edits" fill="#0284c7" name="Edits" />
          <Bar isAnimationActive={false} dataKey="reverts" fill="#f97316" name="Reverts" />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
