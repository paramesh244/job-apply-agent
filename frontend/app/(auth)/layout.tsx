export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="grid min-h-screen place-items-center px-4 py-12">
      <div className="w-full max-w-sm">
        <p className="mb-8 text-lg font-bold tracking-tight">
          JobPilot
        </p>
        {children}
      </div>
    </main>
  );
}
