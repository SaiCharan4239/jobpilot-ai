import { Brand } from "@/components/brand";

const STOPS = [
  { x: 60, y: 430, dx: 20, dy: 6, label: "Your profile" },
  { x: 170, y: 300, dx: -6, dy: -22, label: "Your resume" },
  { x: 285, y: 335, dx: 18, dy: 18, label: "Roles and countries" },
  { x: 400, y: 150, dx: -36, dy: -22, label: "Next job" },
];

/** A chart with the route from profile to job. */
function Chart() {
  return (
    <svg viewBox="0 0 480 520" className="w-full" aria-hidden>
      <g fill="none" stroke="#3f7d99" strokeOpacity=".55">
        <path d="M-20 380C70 310 90 210 210 215S390 330 500 250" />
        <path d="M-20 420C90 350 120 250 220 255S390 370 500 290" />
        <path d="M-20 340C50 270 70 165 200 175S380 285 500 210" />
        <path d="M-20 300C40 230 60 120 190 135S370 240 500 170" />
        <circle cx="400" cy="150" r="70" />
        <circle cx="400" cy="150" r="105" strokeDasharray="2 7" />
      </g>
      <path d="M60 430 170 300 285 335 400 150" fill="none" stroke="#f0559f" strokeWidth="3.5" />
      {STOPS.map((s) => (
        <g key={s.label}>
          <circle cx={s.x} cy={s.y} r="8" fill="#123449" stroke="#f0559f" strokeWidth="3.5" />
          <text
            x={s.x + s.dx}
            y={s.y + s.dy}
            fill="#dcebf1"
            fontSize="17"
            fontWeight="600"
          >
            {s.label}
          </text>
        </g>
      ))}
      <path d="m218 298 28 17-30 3-9 9-1-13-13-9z" fill="#fff" />
    </svg>
  );
}

export default function AuthLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="grid min-h-dvh grid-rows-[auto_1fr] lg:grid-rows-1 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <aside className="flex flex-col justify-between bg-[#123449] px-6 py-5 text-[#dcebf1] lg:p-10">
        <Brand />
        <div className="hidden max-w-md lg:block">
          <Chart />
          <p className="mt-4 text-lg">
            Keep one profile and every version of your resume in one place, private to you.
          </p>
        </div>
      </aside>
      <main className="grid place-content-center px-6 py-12">
        <div className="w-[min(24rem,calc(100vw-3rem))]">{children}</div>
      </main>
    </div>
  );
}
