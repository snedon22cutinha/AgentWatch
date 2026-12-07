import { useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router";

import { getErrorMessage, getFieldErrors, isApiError } from "@/api/errors";
import { useAuth } from "@/auth/useAuth";
import { Button } from "@/components/ui/Button";
import { FormField } from "@/components/ui/FormField";

import { AuthLayout } from "./AuthLayout";

export function LoginPage() {
  const { login } = useAuth();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    setFieldErrors({});
    setSubmitting(true);
    try {
      // On success the route guard redirects (to the page that sent us here, if any).
      await login({ email: email.trim(), password });
    } catch (error) {
      setSubmitting(false);
      if (isApiError(error) && error.status === 401) {
        setFormError("Incorrect email or password.");
        return;
      }
      const fields = getFieldErrors(error);
      setFieldErrors(fields);
      setFormError(Object.keys(fields).length > 0 ? null : getErrorMessage(error));
    }
  }

  return (
    <AuthLayout
      title="Sign in to AgentWatch"
      footer={
        <>
          No account?{" "}
          <Link
            to="/register"
            state={location.state as unknown}
            className="font-medium text-accent-600 hover:text-accent-500"
          >
            Create one
          </Link>
        </>
      }
    >
      <form className="space-y-4" onSubmit={(e) => void handleSubmit(e)} noValidate>
        {formError ? (
          <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
            {formError}
          </p>
        ) : null}
        <FormField
          label="Email"
          type="email"
          name="email"
          autoComplete="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={fieldErrors.email}
        />
        <FormField
          label="Password"
          type="password"
          name="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={fieldErrors.password}
        />
        <Button
          type="submit"
          className="w-full"
          loading={submitting}
          disabled={!email || !password}
        >
          Sign in
        </Button>
      </form>
    </AuthLayout>
  );
}
