import { Outlet } from "react-router";

export function AuthLayout() {
  return (
    <main className="grid min-h-screen place-items-center px-4 py-12">
      <div className="w-full max-w-sm">
        <p className="mb-8 text-lg font-bold tracking-tight">
          JobPilot
        </p>
        <Outlet />
      </div>
    </main>
  );
}
