import { Navigate, useLocation, useNavigate } from "react-router";

import { logout } from "../api.ts";
import { useSession } from "../session.ts";

/** Wraps pages that need a logged-in user; sends everyone else to log in first. */
export function RequireAuth({ children }: { children: React.ReactNode }) {
  const session = useSession();
  const location = useLocation();
  if (!session) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }
  return children;
}

export function AccountPage() {
  const session = useSession();
  const navigate = useNavigate();
  if (!session) return null; // RequireAuth redirects

  return (
    <div className="mx-auto w-full max-w-sm pt-4">
      <h2 className="text-2xl font-bold tracking-tight">Account</h2>
      <dl className="mt-6 flex flex-col gap-3 rounded-xl border border-line bg-card p-5">
        <div>
          <dt className="text-sm text-ink-2">Name</dt>
          <dd className="font-semibold">{session.user.display_name}</dd>
        </div>
        <div>
          <dt className="text-sm text-ink-2">Email</dt>
          <dd className="font-semibold">{session.user.email}</dd>
        </div>
      </dl>
      <button
        type="button"
        onClick={() => {
          logout();
          navigate("/");
        }}
        className="mt-6 h-11 rounded-full border border-line px-5 font-semibold hover:bg-card"
      >
        Log out
      </button>
    </div>
  );
}
