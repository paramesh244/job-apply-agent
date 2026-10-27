import { AuthForm } from "@/components/auth-form";
import { useTitle } from "@/lib/hooks";

export default function RegisterPage() {
  useTitle("Create account");
  return <AuthForm mode="register" />;
}
