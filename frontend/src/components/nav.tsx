"use client";

import { Bell, BriefcaseBusiness, Building2, ChartColumn, FileText, LayoutDashboard, LogOut, Mail, MessagesSquare, Plane, Send, Settings, SlidersHorizontal, Timer, UserRound } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { toast } from "sonner";
import useSWR from "swr";
import { api, errorMessage, fetcher, type NotificationPage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Brand } from "./brand";

const LINKS = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/jobs", label: "Jobs", icon: BriefcaseBusiness },
  { href: "/applications", label: "Applications", icon: Send },
  { href: "/analytics", label: "Analytics", icon: ChartColumn },
  { href: "/visa", label: "Visa opportunities", icon: Plane },
  { href: "/companies", label: "Companies", icon: Building2 },
  { href: "/profile", label: "My profile", icon: UserRound },
  { href: "/resumes", label: "Resumes", icon: FileText },
  { href: "/answers", label: "Answers", icon: MessagesSquare },
  { href: "/preferences", label: "Job preferences", icon: SlidersHorizontal },
  { href: "/automation", label: "Automation", icon: Timer },
  { href: "/emails", label: "Email notifications", icon: Mail },
  { href: "/settings", label: "Settings", icon: Settings },
];

const item =
  "flex h-11 shrink-0 items-center gap-3 rounded-md px-3 text-sm font-semibold hover:bg-rail-active [&_svg]:size-[1.125rem]";

function Notifications({ active, className }: { active: boolean; className?: string }) {
  const { data } = useSWR<NotificationPage>("/notifications?limit=0", fetcher, { refreshInterval: 60_000 });
  const unread = data?.unread ?? 0;
  return (
    <Link
      href="/notifications"
      aria-current={active ? "page" : undefined}
      aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
      className={cn(item, "relative", active && "bg-rail-active text-white", className)}
    >
      <Bell />
      {unread > 0 && (
        <span className="absolute top-1 right-0 min-w-5 rounded-full bg-[#f0559f] px-1 text-center text-xs leading-5 text-[#1d0613]">
          {unread > 99 ? "99+" : unread}
        </span>
      )}
    </Link>
  );
}

export function Nav({ email }: { email: string }) {
  const path = usePathname();
  async function logout() {
    try {
      await api("POST", "/auth/logout");
      window.location.assign("/login");
    } catch (error) {
      toast.error(errorMessage(error));
    }
  }
  return (
    <header className="flex min-w-0 flex-col bg-rail text-rail-foreground lg:sticky lg:top-0 lg:h-dvh lg:p-4">
      <div className="flex items-center justify-between px-4 pt-3 lg:px-3 lg:pt-2 lg:pb-6">
        <Brand />
        <div className="flex">
          <Notifications active={path === "/notifications"} className="lg:-mr-3" />
          <button type="button" onClick={logout} className={cn(item, "lg:hidden")} aria-label="Log out">
            <LogOut />
          </button>
        </div>
      </div>
      <nav aria-label="Main" className="flex gap-1 overflow-x-auto p-2 lg:flex-col lg:p-0">
        {LINKS.map(({ href, label, icon: Icon }) => {
          const active = href === "/" ? path === "/" : path.startsWith(href);
          return (
            <Link key={href} href={href} aria-current={active ? "page" : undefined} className={cn(item, active && "bg-rail-active text-white")}>
              <Icon /> {label}
            </Link>
          );
        })}
      </nav>
      <div className="mt-auto hidden lg:block">
        <p className="truncate px-3 pb-1 text-sm opacity-80" title={email}>
          {email}
        </p>
        <button type="button" onClick={logout} className={cn(item, "w-full")}>
          <LogOut /> Log out
        </button>
      </div>
    </header>
  );
}
