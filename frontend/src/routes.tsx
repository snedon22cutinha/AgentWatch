import type { RouteObject } from "react-router";

import { RedirectIfAuthenticated, RequireAuth } from "@/auth/RequireAuth";
import { AppLayout } from "@/components/layout/AppLayout";
import { NAV_ITEMS } from "@/components/layout/navigation";
import { LoginPage } from "@/pages/LoginPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { PlaceholderPage } from "@/pages/PlaceholderPage";
import { RegisterPage } from "@/pages/RegisterPage";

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
          ...NAV_ITEMS.map((item) => ({
            path: item.to,
            element: <PlaceholderPage title={item.label} />,
          })),
          { path: "*", element: <NotFoundPage /> },
        ],
      },
    ],
  },
];
