import { AuthForm } from "@/components/auth-form";
import { useTitle } from "@/lib/hooks";

export default function LoginPage() {
  useTitle("Sign in");
  return <AuthForm mode="login" />;
}
