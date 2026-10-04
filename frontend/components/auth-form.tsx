"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { ErrorText, Field, Input } from "@/components/ui/form";
import { api, ApiError, json } from "@/lib/api";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const body = mode === "login" ? { email, password } : { email, password, full_name: fullName || null };
      await api(`/auth/${mode}`, { method: "POST", body: json(body) });
      const next = params.get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/overview");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't reach the server. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  const isLogin = mode === "login";
  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4">
      <h1 className="text-xl font-bold">{isLogin ? "Sign in" : "Create your account"}</h1>
      {!isLogin && (
        <Field label="Full name">
          {(id) => <Input id={id} autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} />}
        </Field>
      )}
      <Field label="Email">
        {(id) => (
          <Input id={id} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        )}
      </Field>
      <Field label="Password" hint={isLogin ? undefined : "At least 10 characters, mixing letters with digits or symbols."}>
        {(id) => (
          <Input
            id={id}
            type="password"
            autoComplete={isLogin ? "current-password" : "new-password"}
            required
            minLength={isLogin ? undefined : 10}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        )}
      </Field>
      <ErrorText>{error}</ErrorText>
      <Button type="submit" disabled={busy}>
        {isLogin ? "Sign in" : "Create account"}
      </Button>
      <p className="text-sm text-muted">
        {isLogin ? (
          <>
            New here?{" "}
            <Link className="text-navy underline-offset-2 hover:underline" href="/register">
              Create an account
            </Link>
          </>
        ) : (
          <>
            Already have an account?{" "}
            <Link className="text-navy underline-offset-2 hover:underline" href="/login">
              Sign in
            </Link>
          </>
        )}
      </p>
    </form>
  );
}
