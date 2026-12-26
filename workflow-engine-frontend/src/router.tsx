import { createBrowserRouter } from "react-router";

import { AppShell, HomeRedirect, RequireRole } from "./components/AppShell";
import { AuditPage } from "./features/admin/AuditPage";
import { SettingsPage } from "./features/admin/SettingsPage";
import { TaskTypesPage } from "./features/admin/TaskTypesPage";
import { UsersPage } from "./features/admin/UsersPage";
import { LoginPage } from "./features/auth/LoginPage";
import { OverviewPage } from "./features/overview/OverviewPage";
import { TenantsPage } from "./features/platform/TenantsPage";
import { TasksPage } from "./features/tasks/TasksPage";
import { RunDetailPage, RunsPage } from "./features/workflows/RunHistory";
import { WorkflowsPage } from "./features/workflows/WorkflowsPage";

// Role guards only choose what to render; every rule is enforced again by the API.
export const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    element: <AppShell />,
    children: [
      { index: true, element: <HomeRedirect /> },
      { path: "overview", element: <RequireRole role="admin"><OverviewPage /></RequireRole> },
      { path: "workflows", element: <RequireRole role="admin"><WorkflowsPage /></RequireRole> },
      {
        path: "workflows/:workflowId",
        // React Flow is loaded only when the builder opens.
        lazy: async () => {
          const { BuilderPage } = await import("./features/builder/BuilderPage");
          return { element: <RequireRole role="admin"><BuilderPage /></RequireRole> };
        },
      },
      {
        path: "ai-architect",
        lazy: async () => {
          const { AIArchitectPage } = await import("./features/ai/AIArchitectPage");
          return { element: <RequireRole role="admin"><AIArchitectPage /></RequireRole> };
        },
      },
      { path: "workflows/:workflowId/runs", element: <RequireRole role="admin"><RunsPage /></RequireRole> },
      { path: "runs/:runId", element: <RequireRole role="admin"><RunDetailPage /></RequireRole> },
      { path: "tasks", element: <RequireRole role="tenant"><TasksPage /></RequireRole> },
      { path: "tasks/:taskId", element: <RequireRole role="tenant"><TasksPage /></RequireRole> },
      { path: "admin/users", element: <RequireRole role="admin"><UsersPage /></RequireRole> },
      { path: "admin/task-types", element: <RequireRole role="admin"><TaskTypesPage /></RequireRole> },
      { path: "admin/settings", element: <RequireRole role="admin"><SettingsPage /></RequireRole> },
      { path: "admin/audit", element: <RequireRole role="admin"><AuditPage /></RequireRole> },
      { path: "platform/tenants", element: <RequireRole role="platform"><TenantsPage /></RequireRole> },
      { path: "*", element: <HomeRedirect /> },
    ],
  },
]);
