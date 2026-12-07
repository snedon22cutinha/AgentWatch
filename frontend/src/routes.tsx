import type { RouteObject } from "react-router";

import { RedirectIfAuthenticated, RequireAuth } from "@/auth/RequireAuth";
import { AppLayout } from "@/components/layout/AppLayout";
import { ErrorDetailPage } from "@/pages/ErrorDetailPage";
import { ErrorsPage } from "@/pages/ErrorsPage";
import { LoginPage } from "@/pages/LoginPage";
import { ModelsPage } from "@/pages/ModelsPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { OverviewPage } from "@/pages/OverviewPage";
import { QualityPage } from "@/pages/QualityPage";
import { RegisterPage } from "@/pages/RegisterPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { ToolsPage } from "@/pages/ToolsPage";
import { TraceDetailPage } from "@/pages/TraceDetailPage";
import { TracesPage } from "@/pages/TracesPage";

export const routes: RouteObject[] = [
  {
    element: <RedirectIfAuthenticated />,
    children: [
      { path: "/login", element: <LoginPage /> },
      { path: "/register", element: <RegisterPage /> },
    ],
  },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppLayout />,
        children: [
          { path: "/", element: <OverviewPage /> },
          { path: "/traces", element: <TracesPage /> },
          { path: "/traces/:traceId", element: <TraceDetailPage /> },
          { path: "/tools", element: <ToolsPage /> },
          { path: "/models", element: <ModelsPage /> },
          { path: "/errors", element: <ErrorsPage /> },
          { path: "/errors/:fingerprint", element: <ErrorDetailPage /> },
          { path: "/quality", element: <QualityPage /> },
          { path: "/settings", element: <SettingsPage /> },
          { path: "*", element: <NotFoundPage /> },
        ],
      },
    ],
  },
];
