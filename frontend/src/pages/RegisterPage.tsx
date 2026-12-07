import { useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router";

import { getErrorMessage, getFieldErrors, isApiError } from "@/api/errors";
import { useAuth } from "@/auth/useAuth";
import { Button } from "@/components/ui/Button";
import { FormField } from "@/components/ui/FormField";

import { AuthLayout } from "./AuthLayout";

/** Mirrors backend RegisterRequest constraints. */
export const PASSWORD_MIN = 8;
export const PASSWORD_MAX = 128;

function validate(values: {
  email: string;
  password: string;
  confirm: string;
}): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!/^\S+@\S+\.\S+$/.test(values.email.trim())) errors.email = "Enter a valid email address.";
  if (values.password.length < PASSWORD_MIN) {
    errors.password = `Use at least ${PASSWORD_MIN} characters.`;
  } else if (values.password.length > PASSWORD_MAX) {
    errors.password = `Use at most ${PASSWORD_MAX} characters.`;
  }
  if (values.confirm !== values.password) errors.confirm = "Passwords don't match.";
  return errors;
}

export function RegisterPage() {
  const { register } = useAuth();
  const location = useLocation();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    const errors = validate({ email, password, confirm });
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    setSubmitting(true);
    try {
      await register({ email: email.trim(), password, full_name: fullName.trim() || null });
    } catch (error) {
      setSubmitting(false);
      if (isApiError(error) && error.status === 409) {
        setFieldErrors({ email: "An account with this email already exists." });
        return;
      }
      const fields = getFieldErrors(error);
      setFieldErrors(fields);
      setFormError(Object.keys(fields).length > 0 ? null : getErrorMessage(error));
    }
  }

  return (
    <AuthLayout
      title="Create your account"
      footer={
        <>
          Already have an account?{" "}
          <Link
            to="/login"
            state={location.state as unknown}
            className="font-medium text-accent-600 hover:text-accent-500"
          >
            Sign in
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
          label="Full name (optional)"
          name="full_name"
          autoComplete="name"
          maxLength={200}
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
          error={fieldErrors.full_name}
        />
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
          autoComplete="new-password"
          required
          hint={`At least ${PASSWORD_MIN} characters.`}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={fieldErrors.password}
        />
        <FormField
          label="Confirm password"
          type="password"
          name="confirm"
          autoComplete="new-password"
          required
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          error={fieldErrors.confirm}
        />
        <Button type="submit" className="w-full" loading={submitting}>
          Create account
        </Button>
      </form>
    </AuthLayout>
  );
}
