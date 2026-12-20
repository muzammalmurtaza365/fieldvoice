import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type SyntheticEvent, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { api, must } from "../api/client";

function useSignedIn() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";
  return (me: Awaited<ReturnType<typeof signIn>>) => {
    queryClient.setQueryData(["me"], me);
    void navigate(from, { replace: true });
  };
}

function signIn(body: { email: string; password: string }) {
  return must(api.POST("/api/v1/auth/sign-in", { body }));
}

export function SignIn() {
  const [form, setForm] = useState({ email: "", password: "" });
  const done = useSignedIn();
  const submit = useMutation({ mutationFn: signIn, onSuccess: done });

  return (
    <main className="narrow">
      <h1>Sign in</h1>
      <form
        onSubmit={(event: SyntheticEvent) => {
          event.preventDefault();
          submit.mutate(form);
        }}
      >
        <label>
          Email
          <input
            type="email"
            autoComplete="email"
            required
            value={form.email}
            onChange={(e) => {
              setForm({ ...form, email: e.target.value });
            }}
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete="current-password"
            required
            value={form.password}
            onChange={(e) => {
              setForm({ ...form, password: e.target.value });
            }}
          />
        </label>
        {submit.isError && <p role="alert">{submit.error.message}</p>}
        <button type="submit" disabled={submit.isPending}>
          Sign in
        </button>
      </form>
      <p>
        New here? <Link to="/sign-up">Create an account</Link>
      </p>
    </main>
  );
}

export function SignUp() {
  const [form, setForm] = useState({ email: "", password: "", organization: "" });
  const done = useSignedIn();
  const submit = useMutation({
    mutationFn: () => must(api.POST("/api/v1/auth/sign-up", { body: form })),
    onSuccess: done,
  });

  return (
    <main className="narrow">
      <h1>Create an account</h1>
      <form
        onSubmit={(event: SyntheticEvent) => {
          event.preventDefault();
          submit.mutate();
        }}
      >
        <label>
          Team or company name
          <input
            required
            maxLength={200}
            value={form.organization}
            onChange={(e) => {
              setForm({ ...form, organization: e.target.value });
            }}
          />
        </label>
        <label>
          Work email
          <input
            type="email"
            autoComplete="email"
            required
            value={form.email}
            onChange={(e) => {
              setForm({ ...form, email: e.target.value });
            }}
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete="new-password"
            required
            minLength={8}
            value={form.password}
            onChange={(e) => {
              setForm({ ...form, password: e.target.value });
            }}
          />
        </label>
        {submit.isError && <p role="alert">{submit.error.message}</p>}
        <button type="submit" disabled={submit.isPending}>
          Create account
        </button>
      </form>
      <p>
        Have an account? <Link to="/sign-in">Sign in</Link>
      </p>
    </main>
  );
}
