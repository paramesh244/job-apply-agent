import { createBrowserRouter, Navigate, Outlet, ScrollRestoration } from "react-router";

import { AppLayout } from "@/layouts/app-layout";
import { AuthLayout } from "@/layouts/auth-layout";
import AgentPage from "@/pages/agent";
import AnalyticsPage from "@/pages/analytics";
import JobDetailPage from "@/pages/job-detail";
import JobsPage from "@/pages/jobs";
import LoginPage from "@/pages/login";
import OverviewPage from "@/pages/overview";
import PlatformsPage from "@/pages/platforms";
import PreferencesPage from "@/pages/preferences";
import RegisterPage from "@/pages/register";
import ResumesPage from "@/pages/resumes";
import ReviewPage from "@/pages/review";
import { RouteError } from "@/pages/route-error";

/** Scrolls to the top on navigation, to `#hash` targets, and restores position on back/forward. */
function Root() {
  return (
    <>
      <ScrollRestoration />
      <Outlet />
    </>
  );
}

export const router = createBrowserRouter([
  {
    element: <Root />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <Navigate to="/overview" replace /> },
      { path: "engine", element: <Navigate to="/agent" replace /> },
      {
        element: <AuthLayout />,
        children: [
          { path: "login", element: <LoginPage /> },
          { path: "register", element: <RegisterPage /> },
        ],
      },
      {
        element: <AppLayout />,
        children: [
          { path: "overview", element: <OverviewPage /> },
          { path: "agent", element: <AgentPage /> },
          { path: "jobs", element: <JobsPage /> },
          { path: "jobs/:id", element: <JobDetailPage /> },
          { path: "review", element: <ReviewPage /> },
          { path: "resumes", element: <ResumesPage /> },
          { path: "platforms", element: <PlatformsPage /> },
          { path: "preferences", element: <PreferencesPage /> },
          { path: "analytics", element: <AnalyticsPage /> },
        ],
      },
    ],
  },
]);
