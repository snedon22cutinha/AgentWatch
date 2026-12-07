import type { ReactNode } from "react";

export function AuthLayout({
  title,
  children,
  footer,
}: {
  title: string;
  children: ReactNode;
  footer: ReactNode;
}) {
  return (
    <div className="min-h-screen px-6 py-10 sm:px-16 sm:py-20">
      <div className="w-full max-w-sm">
        <div className="mb-10 flex items-center gap-2 font-semibold text-ink-900">
          <img src="/favicon.svg" alt="" className="h-6 w-6" />
          AgentWatch
        </div>
        <h1 className="mb-6 text-2xl font-semibold tracking-tight text-ink-900">{title}</h1>
        {children}
        <p className="mt-6 border-t border-ink-200 pt-4 text-sm text-ink-600">{footer}</p>
      </div>
    </div>
  );
}
