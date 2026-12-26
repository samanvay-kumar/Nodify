import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { BellIcon } from "../../components/icons";
import { formatDateTime } from "../../lib/utils";
import { useMarkNotificationRead, useNotifications } from "./api";

export function NotificationsBell() {
  const notifications = useNotifications();
  const markRead = useMarkNotificationRead();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!panel.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const unread = notifications.data?.unread ?? 0;
  const items = notifications.data?.items ?? [];

  return (
    <div className="relative" ref={panel}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="relative rounded-md p-2 text-fg-3 hover:bg-muted hover:text-fg"
        aria-label={`Notifications${unread ? `, ${unread} unread` : ""}`}
        aria-expanded={open}
      >
        <BellIcon className="size-4.5" />
        {unread > 0 && (
          <span className="absolute top-1 right-1 flex min-w-4 items-center justify-center rounded-full bg-accent px-1 text-[10px] leading-4 font-semibold text-on-accent">
            {unread}
          </span>
        )}
      </button>
      {open && (
        <div className="glass animate-pop absolute right-0 z-40 mt-2 w-80 max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-lg">
          <p className="border-b border-line px-4 py-2.5 text-xs font-semibold text-fg">
            Notifications
          </p>
          {items.length === 0 ? (
            <p className="px-4 py-8 text-center text-sm text-fg-3">You are all caught up.</p>
          ) : (
            <ul className="max-h-96 divide-y divide-line overflow-y-auto">
              {items.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    className="flex w-full gap-3 px-4 py-3 text-left hover:bg-subtle"
                    onClick={() => {
                      if (!item.read_at) markRead.mutate(item.id);
                      setOpen(false);
                      void navigate(item.link);
                    }}
                  >
                    <span
                      className={`mt-1.5 size-2 shrink-0 rounded-full ${item.read_at ? "bg-transparent" : "bg-accent-hover"}`}
                    />
                    <span className="min-w-0">
                      <span className="block text-sm text-fg">{item.message}</span>
                      <span className="text-xs text-fg-3">{formatDateTime(item.created_at)}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
