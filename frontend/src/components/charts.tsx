"use client";

import type { ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

export type Datum = { name: string; value: number; /** Said below the value when pointing at it. */ detail?: string };

const tick = { fill: "var(--muted-foreground)", fontSize: 13 };
const line = { stroke: "var(--border)" };
const shorten = (text: string, most: number) => (text.length > most ? `${text.slice(0, most - 1).trimEnd()}…` : text);

/** One line for each name. The library would wrap long ones into the next bar. */
function NameTick({ x, y, payload }: { x?: number | string; y?: number | string; payload?: { value: string } }) {
  return (
    <text x={x} y={y} dy="0.35em" textAnchor="end" fill={tick.fill} fontSize={tick.fontSize}>
      {shorten(payload?.value ?? "", 20)}
    </text>
  );
}

function Tip({ active, payload, unit }: { active?: boolean; payload?: readonly { payload?: Datum }[]; unit: [string, string] }) {
  const d = payload?.[0]?.payload;
  if (!active || !d) return null;
  return (
    <div className="max-w-64 rounded-md border bg-card px-3 py-2 text-sm shadow-lg">
      <p className="font-bold">
        {d.value.toLocaleString()} {d.value === 1 ? unit[0] : unit[1]}
      </p>
      <p className="break-words text-muted-foreground">{d.name}</p>
      {d.detail && <p className="text-muted-foreground">{d.detail}</p>}
    </div>
  );
}

/** Compares names, such as companies. The value stands at the end of each bar. */
export function Bars({ data, unit, label }: { data: Datum[]; unit: [string, string]; label: string }) {
  return (
    <figure aria-label={label} style={{ height: data.length * 34 + 8 }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 44, bottom: 4, left: 0 }}>
          <XAxis type="number" hide domain={[0, "dataMax"]} />
          <YAxis type="category" dataKey="name" width={140} interval={0} tick={NameTick} tickLine={false} axisLine={line} />
          <Tooltip cursor={{ fill: "var(--muted)", stroke: "none" }} content={(p) => <Tip active={p.active} payload={p.payload} unit={unit} />} />
          <Bar dataKey="value" fill="var(--chart)" barSize={18} radius={[0, 4, 4, 0]} isAnimationActive={false}>
            <LabelList dataKey="value" position="right" fill="var(--foreground)" fontSize={13} fontWeight={600} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </figure>
  );
}

/** Steps in a fixed order, such as months. Read against the scale, or by pointing at a column. */
export function Columns({ data, unit, label }: { data: Datum[]; unit: [string, string]; label: string }) {
  return (
    <figure aria-label={label} className="h-56">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 0, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--border)" />
          <XAxis dataKey="name" tick={tick} tickLine={false} axisLine={line} minTickGap={8} />
          <YAxis width={40} allowDecimals={false} tick={tick} tickLine={false} axisLine={false} domain={[0, (most: number) => Math.max(most, 4)]} />
          <Tooltip cursor={{ fill: "var(--muted)", stroke: "none" }} content={(p) => <Tip active={p.active} payload={p.payload} unit={unit} />} />
          <Bar dataKey="value" fill="var(--chart)" maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </figure>
  );
}

/** The numbers of a chart, for everyone who reads them better this way. */
export function Numbers({ head, rows, title = "Show the numbers" }: { head: string[]; rows: ReactNode[][]; title?: string }) {
  return (
    <details className="mt-3 text-sm">
      <summary className="min-h-11 cursor-pointer content-center font-semibold sm:min-h-8">{title}</summary>
      <DataTable head={head} rows={rows} />
    </details>
  );
}

export function DataTable({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="overflow-x-auto" tabIndex={0} role="group" aria-label={`Table by ${head[0].toLowerCase()}`}>
      <table className="w-full border-y text-sm [&_td:not(:first-child)]:text-right [&_td:not(:first-child)]:tabular-nums [&_th:not(:first-child)]:text-right">
        <thead>
          <tr className="border-b text-muted-foreground">
            {head.map((h) => (
              <th key={h} scope="col" className="py-2 pr-4 text-left font-semibold whitespace-nowrap last:pr-0">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y">
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j} className="py-2 pr-4 last:pr-0">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
