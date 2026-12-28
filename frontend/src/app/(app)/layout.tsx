import { redirect } from "next/navigation";
import { Nav } from "@/components/nav";
import { DetectTimezone } from "@/components/timezone";
import { getUser } from "@/lib/server";

export default async function AppLayout({ children }: LayoutProps<"/">) {
  const user = await getUser();
  if (!user) redirect("/login");
  return (
    <div className="lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
      {!user.timezone && <DetectTimezone />}
      <Nav email={user.email} />
      <main className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-8 lg:py-10">{children}</main>
    </div>
  );
}
