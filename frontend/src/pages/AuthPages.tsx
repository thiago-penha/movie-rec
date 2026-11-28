import { useId, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router";

import { HttpError, login, register } from "../api.ts";
import { useSession } from "../session.ts";

function Field(props: {
  label: string;
  type: string;
  value: string;
  onChange: (value: string) => void;
  autoComplete: string;
  minLength?: number;
  hint?: string;
}) {
  const hintId = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        {props.label}
        <input
          type={props.type}
          required
          value={props.value}
          minLength={props.minLength}
          autoComplete={props.autoComplete}
          onChange={(event) => props.onChange(event.target.value)}
          // The hint is read out with the field, but is not part of its name.
          aria-describedby={props.hint ? hintId : undefined}
          className="h-11 rounded-lg border border-line bg-card px-3 text-base font-normal text-ink focus:border-accent focus:ring-3 focus:ring-accent/25 focus:outline-none"
        />
      </label>
      {props.hint && (
        <span id={hintId} className="text-xs text-ink-2">
          {props.hint}
        </span>
      )}
    </div>
  );
}

function errorMessage(error: unknown): string {
  // The backend's `detail` is written for people (spec §8); a failed fetch is not.
  return error instanceof HttpError ? error.message : "Could not reach CineMatch. Try again.";
}

/** Where to go after logging in: back to the page that asked for it, or home. */
function useReturnTo(): string {
  const location = useLocation();
  return (location.state as { from?: string } | null)?.from ?? "/";
}

function AuthCard(props: {
  title: string;
  submitLabel: string;
  error: string | null;
  busy: boolean;
  onSubmit: () => void;
  children: React.ReactNode;
  footer: React.ReactNode;
}) {
  return (
    <div className="mx-auto w-full max-w-sm pt-4">
      <h2 className="text-2xl font-bold tracking-tight">{props.title}</h2>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          props.onSubmit();
        }}
        className="mt-6 flex flex-col gap-4"
      >
        {props.children}
        {props.error && (
          <p role="alert" className="rounded-lg bg-error-bg px-3 py-2 text-sm text-error">
            {props.error}
          </p>
        )}
        <button
          type="submit"
          disabled={props.busy}
          className="h-11 rounded-full bg-accent font-semibold text-on-accent shadow-sm hover:brightness-110 disabled:opacity-60"
        >
          {props.submitLabel}
        </button>
      </form>
      <p className="mt-6 text-sm text-ink-2">{props.footer}</p>
    </div>
  );
}

export function LoginPage() {
  const session = useSession();
  const navigate = useNavigate();
  const returnTo = useReturnTo();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (session && !busy) return <Navigate to={returnTo} replace />;

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      navigate(returnTo, { replace: true });
    } catch (caught) {
      setError(errorMessage(caught));
      setBusy(false);
    }
  }

  return (
    <AuthCard
      title="Log in"
      submitLabel={busy ? "Logging in…" : "Log in"}
      error={error}
      busy={busy}
      onSubmit={submit}
      footer={
        <>
          New to CineMatch?{" "}
          <Link to="/register" state={{ from: returnTo }} className="font-semibold text-ink underline">
            Create an account
          </Link>
        </>
      }
    >
      <Field label="Email" type="email" autoComplete="email" value={email} onChange={setEmail} />
      <Field
        label="Password"
        type="password"
        autoComplete="current-password"
        value={password}
        onChange={setPassword}
      />
    </AuthCard>
  );
}

export function RegisterPage() {
  const session = useSession();
  const navigate = useNavigate();
  const returnTo = useReturnTo();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (session && !busy) return <Navigate to={returnTo} replace />;

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await register(email, password, name);
      navigate(returnTo, { replace: true });
    } catch (caught) {
      setError(errorMessage(caught));
      setBusy(false);
    }
  }

  return (
    <AuthCard
      title="Create your account"
      submitLabel={busy ? "Creating account…" : "Create account"}
      error={error}
      busy={busy}
      onSubmit={submit}
      footer={
        <>
          Already have an account?{" "}
          <Link to="/login" state={{ from: returnTo }} className="font-semibold text-ink underline">
            Log in
          </Link>
        </>
      }
    >
      <Field label="Name" type="text" autoComplete="nickname" value={name} onChange={setName} />
      <Field label="Email" type="email" autoComplete="email" value={email} onChange={setEmail} />
      <Field
        label="Password"
        type="password"
        autoComplete="new-password"
        minLength={8}
        hint="At least 8 characters."
        value={password}
        onChange={setPassword}
      />
    </AuthCard>
  );
}
