import { useState, type ComponentType, type ReactNode, type SVGProps } from "react";
import { Navigate, NavLink, Outlet } from "react-router";

import { hasAccessToken } from "../api/client";
import type { Principal } from "../api/types";
import { isTenantUser, useLogout, useSession } from "../features/auth/api";
import { NotificationsBell } from "../features/tasks/NotificationsBell";
import { setThemePreference, useTheme, type ThemePreference } from "../lib/theme";
import { hasUnsavedChanges, setUnsavedChanges } from "../lib/unsaved";
import { classNames } from "../lib/utils";
import {
  ArchitectIcon,
  AuditIcon,
  BuildingIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  FormIcon,
  LogoutIcon,
  MonitorIcon,
  MoonIcon,
  SettingsIcon,
  SunIcon,
  TaskIcon,
  UsersIcon,
  WorkflowIcon, HomeIcon, MenuIcon, NodifyIcon } from "./icons";
import { Alert, ConfirmDialog, ErrorState, LoadingState } from "./ui";

type IconComponent = ComponentType<SVGProps<SVGSVGElement>>;

interface NavItem {
  to: string;
  label: string;
  icon: IconComponent;
}

interface NavGroup {
  /** A titled group can be folded away; the main group has no title. */
  title?: string;
  items: NavItem[];
}

function navFor(principal: Principal): NavGroup[] {
  if (!isTenantUser(principal)) {
    return [{ title: "Platform", items: [{ to: "/platform/tenants", label: "Organisations", icon: BuildingIcon }] }];
  }
  const tasks = { to: "/tasks", label: "Tasks", icon: TaskIcon };
  if (principal.role !== "admin") return [{ items: [tasks] }];
  return [
    {
      items: [
        { to: "/overview", label: "Overview", icon: HomeIcon },
        { to: "/workflows", label: "Workflows", icon: WorkflowIcon },
        { to: "/ai-architect", label: "AI Architect", icon: ArchitectIcon },
        tasks,
      ],
    },
    {
      title: "Administration",
      items: [
        { to: "/admin/users", label: "Users", icon: UsersIcon },
        { to: "/admin/task-types", label: "Task forms", icon: FormIcon },
        { to: "/admin/settings", label: "Settings", icon: SettingsIcon },
        { to: "/admin/audit", label: "Audit log", icon: AuditIcon },
      ],
    },
  ];
}

const COLLAPSED_KEY = "workflow-engine.sidebar-collapsed";
const FOLDED_KEY = "workflow-engine.nav-folded";

const THEME_OPTIONS: { value: ThemePreference; label: string; icon: IconComponent }[] = [
  { value: "light", label: "Light theme", icon: SunIcon },
  { value: "dark", label: "Dark theme", icon: MoonIcon },
  { value: "system", label: "Match system theme", icon: MonitorIcon },
];

/** Light, dark or follow the system, as a three-way switch. */
export function ThemeSwitcher() {
  const { preference } = useTheme();
  return (
    <div role="radiogroup" aria-label="Theme" className="flex rounded-md border border-line bg-subtle p-0.5">
      {THEME_OPTIONS.map(({ value, label, icon: Icon }) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={preference === value}
          aria-label={label}
          title={label}
          onClick={() => setThemePreference(value)}
          className={classNames(
            "rounded p-1.5 transition-colors",
            preference === value ? "bg-surface text-accent-fg shadow-xs ring-1 ring-line" : "text-fg-3 hover:text-fg",
          )}
        >
          <Icon className="size-3.5" />
        </button>
      ))}
    </div>
  );
}

function NavGroupView({ group, collapsed }: { group: NavGroup; collapsed: boolean }) {
  const [folded, setFolded] = useState(
    () => group.title !== undefined && localStorage.getItem(FOLDED_KEY) === group.title,
  );
  const toggle = () => {
    localStorage.setItem(FOLDED_KEY, folded ? "" : (group.title ?? ""));
    setFolded(!folded);
  };
  return (
    <div className="space-y-0.5">
      {group.title &&
        (collapsed ? (
          <div className="mx-3 my-2 border-t border-line" />
        ) : (
          <button
            type="button"
            onClick={toggle}
            aria-expanded={!folded}
            className="mt-5 mb-0.5 flex w-full items-center gap-1 rounded-md px-3 py-1 text-xs font-medium text-fg-4 hover:text-fg-2"
          >
            {group.title}
            <ChevronRightIcon className={classNames("ml-auto size-3.5 transition-transform", !folded && "rotate-90")} />
          </button>
        ))}
      {(!folded || collapsed) &&
        group.items.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            title={collapsed ? label : undefined}
            aria-label={collapsed ? label : undefined}
            className={({ isActive }) =>
              classNames(
                "relative flex h-9 items-center gap-3 rounded-md px-3 text-sm font-medium transition-colors",
                isActive
                  ? "bg-muted text-fg before:absolute before:inset-y-2 before:-left-2 before:w-0.5 before:rounded-full before:bg-accent [&>svg]:text-accent-fg"
                  : "text-fg-2 hover:bg-muted hover:text-fg",
              )
            }
          >
            <Icon className="size-4.5 shrink-0" />
            {!collapsed && label}
          </NavLink>
        ))}
    </div>
  );
}

/** Requires a session, then renders the sidebar, top bar and the current page. */
export function AppShell() {
  const session = useSession();
  const logout = useLogout();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSED_KEY) === "1");
  // Below the md breakpoint the sidebar is a drawer over the page, always with labels.
  const [drawer, setDrawer] = useState(false);
  // Whether the editor had unsaved changes is read when the dialog opens.
  const [confirmLogout, setConfirmLogout] = useState<{ unsaved: boolean } | null>(null);

  if (!hasAccessToken()) return <Navigate to="/login" replace />;
  if (session.isPending) return <LoadingState label="Restoring your session…" />;
  if (session.isError) return <ErrorState error={session.error} onRetry={() => void session.refetch()} />;

  const principal = session.data;
  const tenantUser = isTenantUser(principal) ? principal : null;
  const toggle = () => {
    localStorage.setItem(COLLAPSED_KEY, collapsed ? "0" : "1");
    setCollapsed(!collapsed);
  };
  const compact = collapsed && !drawer;

  return (
    <div className="flex h-full">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60] focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm focus:shadow-lg"
      >
        Skip to content
      </a>
      {drawer && <div className="fixed inset-0 z-30 bg-[#090c0d]/45 md:hidden" onClick={() => setDrawer(false)} aria-hidden />}
      <aside
        onKeyDown={(event) => event.key === "Escape" && setDrawer(false)}
        className={classNames(
          "fixed inset-y-0 left-0 z-40 flex w-64 shrink-0 flex-col border-r border-line bg-sidebar transition-transform",
          "md:static md:z-auto md:translate-x-0 md:transition-[width]",
          drawer ? "translate-x-0 shadow-xl" : "-translate-x-full",
          collapsed ? "md:w-16" : "md:w-60",
        )}
      >
        <div className="flex h-14 items-center gap-2.5 border-b border-line px-4">
          <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-accent text-on-accent">
            <NodifyIcon className="size-4.5" />
          </div>
          {!compact && (
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-fg">
                {tenantUser ? tenantUser.tenant.name : "Platform"}
              </p>
              <p className="truncate text-xs text-fg-3">Nodify</p>
            </div>
          )}
        </div>
        {/* A click on any link inside closes the drawer; on wide screens there is no drawer to close. */}
        <nav className="flex-1 overflow-y-auto p-2" aria-label="Main" onClick={() => setDrawer(false)}>
          {navFor(principal).map((group, index) => (
            <NavGroupView key={group.title ?? index} group={group} collapsed={compact} />
          ))}
        </nav>
        <button
          type="button"
          onClick={toggle}
          className="hidden items-center gap-3 border-t border-line px-5 py-3 text-xs text-fg-3 hover:text-fg md:flex"
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        >
          {collapsed ? <ChevronRightIcon className="size-4" /> : <ChevronLeftIcon className="size-4" />}
          {!collapsed && "Collapse"}
        </button>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-end gap-2 border-b border-line bg-surface px-3 sm:gap-3 sm:px-5">
          <button
            type="button"
            onClick={() => setDrawer(true)}
            aria-label="Open navigation"
            aria-expanded={drawer}
            className="mr-auto rounded-md p-2 text-fg-2 hover:bg-muted hover:text-fg md:hidden"
          >
            <MenuIcon className="size-5" />
          </button>
          <ThemeSwitcher />
          {tenantUser && <NotificationsBell />}
          <div className="flex items-center gap-3 border-l border-line pl-3">
            <div className="hidden text-right leading-tight sm:block">
              <p className="text-sm font-medium text-fg">{tenantUser ? tenantUser.name : principal.email}</p>
              <p className="text-xs text-fg-3">
                {tenantUser ? (tenantUser.role === "admin" ? "Admin" : "Member") : "Platform admin"}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setConfirmLogout({ unsaved: hasUnsavedChanges() })}
              className="rounded-md p-2 text-fg-3 hover:bg-muted hover:text-fg"
              aria-label="Sign out"
              title="Sign out"
            >
              <LogoutIcon className="size-4.5" />
            </button>
          </div>
        </header>
        <main id="main" tabIndex={-1} className="ambient-page min-h-0 flex-1 overflow-auto outline-none">
          <Outlet />
        </main>
        <ConfirmDialog
          open={confirmLogout !== null}
          title="Sign out of your account?"
          message={
            <div className="space-y-3">
              <p>You will need to sign in again to access your workspace.</p>
              {confirmLogout?.unsaved && (
                <Alert tone="amber">This workflow has unsaved changes. Signing out discards them.</Alert>
              )}
            </div>
          }
          confirmLabel="Sign out"
          onClose={() => setConfirmLogout(null)}
          onConfirm={() => {
            setUnsavedChanges(false);
            setConfirmLogout(null);
            logout();
          }}
        />
      </div>
    </div>
  );
}

/** Sends each principal to its natural home page. */
export function HomeRedirect() {
  const { data } = useSession();
  if (!isTenantUser(data)) return <Navigate to="/platform/tenants" replace />;
  return <Navigate to={data.role === "admin" ? "/overview" : "/tasks"} replace />;
}

/** Renders the page only for the given kind of principal; the server enforces the same rule. */
export function RequireRole({
  role,
  children,
}: {
  role: "admin" | "tenant" | "platform";
  children: ReactNode;
}) {
  const { data } = useSession();
  const allowed =
    role === "platform"
      ? data?.kind === "platform_admin"
      : isTenantUser(data) && (role === "tenant" || data.role === "admin");
  return allowed ? children : <HomeRedirect />;
}
