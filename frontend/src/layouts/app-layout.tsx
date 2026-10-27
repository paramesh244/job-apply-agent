import { Outlet } from "react-router";

import { AppShell } from "@/components/shell";

export function AppLayout() {
  return (
    <AppShell>
      <Outlet />
    </AppShell>
  );
}
