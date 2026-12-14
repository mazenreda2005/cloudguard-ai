import { type FormEvent, useState } from "react";
import { useSend, type User } from "../api";
import { Button, ErrorNotice, Field } from "../ui";

export function LoginPage() {
  const login = useSend<User, { email: string; password: string }>("POST", "/auth/login");
  const [missing, setMissing] = useState<{ email?: string; password?: string }>({});
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const [email, password] = [String(form.get("email")).trim(), String(form.get("password"))];
    const problems = { email: email ? undefined : "Enter your email address.", password: password ? undefined : "Enter your password." };
    setMissing(problems);
    if (!problems.email && !problems.password) login.mutate({ email, password });
  };
  return (
    <main className="grid min-h-screen lg:grid-cols-[1fr_1.1fr]">
      <div className="flex flex-col justify-center px-6 py-12 sm:px-16">
        <div className="mx-auto w-full max-w-sm">
          <h1 className="mb-1">Sign in to CloudGuard AI</h1>
          <p className="mb-6 text-muted">Your administrator creates accounts.</p>
          <form onSubmit={submit} noValidate className="space-y-3">
            <Field label="Email address" name="email" type="email" autoComplete="username" error={missing.email} onChange={() => setMissing((m) => ({ ...m, email: undefined }))} />
            <Field label="Password" name="password" type="password" autoComplete="current-password" error={missing.password} onChange={() => setMissing((m) => ({ ...m, password: undefined }))} />
            <ErrorNotice error={login.error} title="Sign-in failed" />
            <Button type="submit" kind="primary" busy={login.isPending} className="w-full">Sign in</Button>
          </form>
        </div>
      </div>
      <div aria-hidden className="hidden bg-deep px-12 text-[#c4d8e0] lg:flex lg:flex-col lg:justify-center">
        <pre className="text-sm leading-7">
          <span className="block px-4">{'resource "aws_db_instance" "orders" {'}</span>
          <span className="block bg-[#5b2730] px-4 text-[#ffd9d4]">{"-  publicly_accessible = true"}</span>
          <span className="block bg-[#14523f] px-4 text-[#c9f2df]">{"+  publicly_accessible = false"}</span>
          <span className="block px-4">{"}"}</span>
        </pre>
        <p className="mt-6 max-w-md px-4 text-lg text-white">Every fix is shown line by line, approved by a person, and scanned again before it counts.</p>
      </div>
    </main>
  );
}
