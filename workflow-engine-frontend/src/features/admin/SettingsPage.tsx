import { useState, type FormEvent } from "react";

import type { TenantSettings } from "../../api/types";
import { TimezoneSelect } from "../../components/TimezoneSelect";
import {
  Alert,
  Button,
  Card,
  ConfirmDialog,
  CopyButton,
  ErrorAlert,
  ErrorState,
  Field,
  Input,
  LoadingState,
  Page,
  PageHeader,
} from "../../components/ui";
import { fieldErrors } from "../../lib/utils";
import { useSettings, useUpdateSettings } from "./api";

export function SettingsPage() {
  const settings = useSettings();
  return (
    <Page>
      <PageHeader title="Settings" description="Settings that apply to your whole organisation." />
      {settings.isPending ? (
        <LoadingState />
      ) : settings.isError ? (
        <ErrorState error={settings.error} onRetry={() => void settings.refetch()} />
      ) : (
        <div className="grid max-w-3xl gap-6">
          <GeneralSettings key={`${settings.data.timezone}-${settings.data.rate_limit_per_min}`} settings={settings.data} />
          <SigningSecret settings={settings.data} />
        </div>
      )}
    </Page>
  );
}

function GeneralSettings({ settings }: { settings: TenantSettings }) {
  const update = useUpdateSettings();
  const [timezone, setTimezone] = useState(settings.timezone);
  const [rateLimit, setRateLimit] = useState(String(settings.rate_limit_per_min));
  const errors = fieldErrors(update.error);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    update.mutate({ timezone, rate_limit_per_min: Number(rateLimit), rotate_signing_secret: false });
  };

  return (
    <Card title="General">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Organisation">{(id) => <Input id={id} value={settings.name} disabled />}</Field>
        <Field label="Time zone" error={errors.timezone} hint="Used for dates in run history and the overview. Search by city, country or zone.">
          {(id) => <TimezoneSelect id={id} value={timezone} invalid={!!errors.timezone} onChange={setTimezone} />}
        </Field>
        <Field label="Trigger rate limit (per minute)" error={errors.rate_limit_per_min}
          hint="Triggers beyond this in one minute get HTTP 429 with Retry-After.">
          {(id) => (
            <Input id={id} type="number" min={1} max={100000} value={rateLimit} invalid={!!errors.rate_limit_per_min}
              onChange={(e) => setRateLimit(e.target.value)} />
          )}
        </Field>
        {update.isSuccess && <Alert tone="green">Settings saved.</Alert>}
        {Object.keys(errors).length === 0 && <ErrorAlert error={update.error} />}
        <Button type="submit" variant="primary" loading={update.isPending}>
          Save settings
        </Button>
      </form>
    </Card>
  );
}

function SigningSecret({ settings }: { settings: TenantSettings }) {
  const rotate = useUpdateSettings();
  const [confirming, setConfirming] = useState(false);
  const revealed = rotate.data?.signing_secret;

  return (
    <Card title="Webhook signing secret">
      <div className="space-y-4">
        <p className="text-sm text-fg-3">
          Outbound webhook calls carry <span className="font-mono">X-Webhook-Signature: sha256=…</span>, an HMAC of the body
          with this secret. Receivers use it to check that a call came from this organisation.
        </p>
        <div className="flex items-center gap-3">
          <span className="rounded-md border border-line bg-subtle px-3 py-2 font-mono text-sm text-fg-2">
            {settings.signing_secret_masked}
          </span>
          <Button variant="secondary" onClick={() => setConfirming(true)}>
            Rotate secret
          </Button>
        </div>
        {revealed && (
          <Alert tone="amber">
            <p className="font-medium">Copy the new secret now. It will not be shown again.</p>
            <div className="mt-2 flex items-center gap-2">
              <code className="flex-1 rounded bg-surface px-2 py-1 font-mono text-xs break-all">{revealed}</code>
              <CopyButton value={revealed} />
            </div>
          </Alert>
        )}
      </div>
      <ConfirmDialog
        open={confirming}
        title="Rotate signing secret"
        message="Receivers that verify signatures must be updated with the new secret, or they will reject calls."
        confirmLabel="Rotate"
        loading={rotate.isPending}
        error={rotate.error}
        onClose={() => setConfirming(false)}
        onConfirm={() => rotate.mutate({ rotate_signing_secret: true }, { onSuccess: () => setConfirming(false) })}
      />
    </Card>
  );
}
