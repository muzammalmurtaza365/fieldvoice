import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate, NavLink, Outlet, useLocation, useNavigate, useParams } from "react-router";

import { api, ApiError, must } from "./api/client";

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: () => must(api.GET("/api/v1/auth/me")),
    retry: false,
    staleTime: 60_000,
  });
}

function signedOut(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403);
}

/** Opens / at the person's first organization. */
export function Home() {
  const me = useMe();
  if (me.isPending) return <p>Loading…</p>;
  if (signedOut(me.error)) return <Navigate to="/sign-in" replace />;
  if (me.isError) return <p role="alert">{me.error.message}</p>;
  const first = me.data.organizations[0];
  return first ? (
    <Navigate to={`/o/${first.id}`} replace />
  ) : (
    <p>You are not in any organization.</p>
  );
}

/** The frame around every signed-in page. */
export function SignedIn() {
  const me = useMe();
  const { orgId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const signOut = useMutation({
    mutationFn: () => must(api.POST("/api/v1/auth/sign-out")),
    onSuccess: () => {
      queryClient.clear();
      void navigate("/sign-in");
    },
  });

  if (me.isPending) return <p className="page">Loading…</p>;
  if (signedOut(me.error)) {
    return <Navigate to="/sign-in" replace state={{ from: location.pathname }} />;
  }
  if (me.isError) return <p role="alert">{me.error.message}</p>;
  const organization = me.data.organizations.find((o) => o.id === orgId);

  return (
    <>
      <header className="bar">
        <Link to={organization ? `/o/${organization.id}` : "/"} className="brand">
          FieldVoice
        </Link>
        {me.data.organizations.length > 1 && (
          <select
            aria-label="Organization"
            value={orgId}
            onChange={(event) => void navigate(`/o/${event.target.value}`)}
          >
            {me.data.organizations.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        )}
        {organization && (
          <nav className="links" aria-label="Organization">
            <NavLink to={`/o/${organization.id}`} end>
              Studies
            </NavLink>
            <NavLink to={`/o/${organization.id}/data`}>Data and privacy</NavLink>
          </nav>
        )}
        <span className="spacer" />
        <span className="muted">{me.data.email}</span>
        <button
          type="button"
          className="quiet"
          onClick={() => {
            signOut.mutate();
          }}
        >
          Sign out
        </button>
      </header>
      <main className="page">
        {organization ? <Outlet /> : <p role="alert">This organization was not found.</p>}
      </main>
    </>
  );
}
