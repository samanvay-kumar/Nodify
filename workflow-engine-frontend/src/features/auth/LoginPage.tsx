import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router";

import { hasAccessToken } from "../../api/client";
import { ThemeSwitcher } from "../../components/AppShell";
import { ArrowRightIcon, EyeIcon, EyeOffIcon, NodifyIcon } from "../../components/icons";
import { Button, ErrorAlert, Field, Input } from "../../components/ui";
import { useLogin } from "./api";

export function LoginPage() {
  const login = useLogin();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  if (hasAccessToken() && !login.isPending) return <Navigate to="/" replace />;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    login.mutate({ email, password }, { onSuccess: () => void navigate("/", { replace: true }) });
  };

  return (
    <div className="relative isolate flex min-h-full items-center justify-center overflow-hidden bg-canvas px-4 py-16">
      <FlowBackground />
      <div className="absolute top-4 right-4 z-10">
        <ThemeSwitcher />
      </div>

      {/* The messages hang below the card without taking layout space, so the card stays centred. */}
      <div className="relative w-full max-w-[430px]">
        <main className="auth-card w-full rounded-[20px] px-6 py-8 sm:px-9 sm:py-10">
          <div className="flex flex-col items-center text-center">
            <div className="flex size-11 items-center justify-center rounded-xl bg-accent text-on-accent shadow-sm">
              <NodifyIcon className="size-6" />
            </div>
            <p className="mt-3 text-lg font-semibold tracking-tight text-fg">Nodify</p>
            <p className="mt-0.5 text-xs text-fg-3">Design workflows. Orchestrate operations.</p>
          </div>

          <div className="mt-8 border-t border-line pt-7">
            <h1 className="text-xl font-semibold tracking-tight text-fg">Welcome back</h1>
            <p className="mt-1 text-sm text-fg-3">Sign in to your workspace.</p>
          </div>

          <form onSubmit={submit} className="mt-6 space-y-4">
            <Field label="Work email">
              {(id) => (
                <Input
                  id={id}
                  type="email"
                  name="email"
                  autoComplete="username"
                  spellCheck={false}
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="h-10"
                />
              )}
            </Field>
            <Field label="Password">
              {(id) => (
                <div className="relative">
                  <Input
                    id={id}
                    type={showPassword ? "text" : "password"}
                    name="password"
                    autoComplete="current-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="h-10 pr-10"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    aria-pressed={showPassword}
                    aria-controls={id}
                    className="absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-r-md text-fg-3 transition-colors hover:text-fg"
                  >
                    {showPassword ? <EyeOffIcon className="size-4" /> : <EyeIcon className="size-4" />}
                  </button>
                </div>
              )}
            </Field>
            <ErrorAlert error={login.error} />
            <Button type="submit" variant="primary" className="h-10 w-full" loading={login.isPending}>
              Sign in
              {!login.isPending && <ArrowRightIcon className="size-4" />}
            </Button>
          </form>

          <p className="mt-6 text-center text-xs text-fg-3">
            Need access? Contact your organisation&apos;s administrator.
          </p>
        </main>
        <RotatingMessages />
      </div>
    </div>
  );
}

// --- Rotating messages -------------------------------------------------------------------

// Each message is [plain, highlighted, plain]; the middle part takes the accent colour.
const MESSAGES = [
  ["Turn everyday processes into ", "connected workflows", "."],
  ["Bring ", "people, systems and decisions", " together."],
  ["From a simple request to a ", "complete resolution", "."],
  ["Design workflows with the help of ", "AI Architect", "."],
  ["Give every task a ", "clear next step", "."],
] as const;
const INTERVAL_MS = 5000;
const FADE_MS = 450;

/**
 * One message at a time below the card, fading every five seconds. Clicking pauses or resumes,
 * hovering pauses, and with reduced motion the first message stays put. Hidden on short screens
 * so the form never has to share the viewport.
 */
function RotatingMessages() {
  const [index, setIndex] = useState(0);
  const [visible, setVisible] = useState(true);
  const [paused, setPaused] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [reducedMotion] = useState(() => matchMedia("(prefers-reduced-motion: reduce)").matches);
  const stopped = paused || hovered || reducedMotion;

  useEffect(() => {
    if (stopped) return;
    let swap: number | undefined;
    const tick = window.setInterval(() => {
      setVisible(false);
      swap = window.setTimeout(() => {
        setIndex((i) => (i + 1) % MESSAGES.length);
        setVisible(true);
      }, FADE_MS);
    }, INTERVAL_MS);
    return () => {
      window.clearInterval(tick);
      window.clearTimeout(swap);
      setVisible(true);
    };
  }, [stopped]);

  const [before, keyword, after] = MESSAGES[index] ?? MESSAGES[0];
  return (
    <button
      type="button"
      onClick={() => setPaused(!paused)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      aria-label={paused ? "Resume rotating messages" : "Pause rotating messages"}
      aria-pressed={paused}
      title={paused ? "Resume" : "Pause"}
      className="absolute inset-x-0 top-full mt-9 flex h-14 cursor-default items-start justify-center rounded-md px-2 text-center [@media(max-height:760px)]:hidden"
    >
      <span
        className="text-base leading-7 font-medium text-pretty text-fg-3 transition-[opacity,translate] ease-out motion-reduce:transition-none sm:text-[17px]"
        style={{
          opacity: visible ? 1 : 0,
          translate: visible ? "0 0" : "0 -5px",
          transitionDuration: `${FADE_MS}ms`,
        }}
      >
        <span className="sr-only">{paused ? "Resume messages: " : "Pause messages: "}</span>
        {before}
        <span className="text-accent-fg">{keyword}</span>
        {after}
      </span>
    </button>
  );
}

// --- Background --------------------------------------------------------------------------

const WIDTH = 1600;

/** One bundle of fine parallel curves: a long S-shaped ribbon spanning twice the viewport width. */
function strands(baseY: number, amplitude: number, count: number, spread: number): string[] {
  return Array.from({ length: count }, (_, i) => {
    const offset = (i - count / 2) * spread;
    const twist = i * 0.9;
    const y = (k: number) => Math.round(baseY + offset * (1 + k * 0.35));
    return (
      `M ${-WIDTH * 0.2} ${y(0)} ` +
      `C ${WIDTH * 0.25} ${y(1) - amplitude - twist * 6}, ${WIDTH * 0.55} ${y(2) + amplitude + twist * 4}, ${WIDTH} ${y(1)} ` +
      `S ${WIDTH * 1.65} ${y(0) - amplitude + twist * 5}, ${WIDTH * 2.2} ${y(2)}`
    );
  });
}

const RIBBONS = [
  {
    className: "flow-a",
    paths: strands(380, 170, 14, 5),
    stroke: "url(#flow-mint)",
  },
  {
    className: "flow-b",
    paths: strands(560, 140, 11, 6),
    stroke: "url(#flow-teal)",
  },
  {
    className: "flow-c",
    paths: strands(250, 120, 8, 7),
    stroke: "url(#flow-teal)",
  },
];

/**
 * Slowly drifting ribbons of fine curves behind the sign-in card. Only transforms animate (on
 * three layers), so the motion stays on the compositor; it stops when reduced motion is preferred.
 */
function FlowBackground() {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 -z-10">
      <svg
        className="absolute inset-0 size-full"
        viewBox={`0 0 ${WIDTH} 900`}
        preserveAspectRatio="xMidYMid slice"
      >
        <defs>
          <linearGradient id="flow-mint" x1="0" x2={WIDTH * 2} gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#34d399" stopOpacity="0" />
            <stop offset="0.3" stopColor="#34d399" stopOpacity="1" />
            <stop offset="0.6" stopColor="#5eead4" stopOpacity="0.8" />
            <stop offset="1" stopColor="#34d399" stopOpacity="0" />
          </linearGradient>
          <linearGradient id="flow-teal" x1="0" x2={WIDTH * 2} gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#2dd4bf" stopOpacity="0" />
            <stop offset="0.45" stopColor="#2dd4bf" stopOpacity="0.9" />
            <stop offset="0.8" stopColor="#a1a1aa" stopOpacity="0.5" />
            <stop offset="1" stopColor="#2dd4bf" stopOpacity="0" />
          </linearGradient>
        </defs>
        {RIBBONS.map((ribbon) => (
          <g
            key={ribbon.className}
            className={`flow-ribbon ${ribbon.className}`}
            fill="none"
            stroke={ribbon.stroke}
          >
            {ribbon.paths.map((d, i) => (
              <path key={i} d={d} strokeWidth={i % 4 === 0 ? 1.1 : 0.6} />
            ))}
          </g>
        ))}
      </svg>
      {/* Quiets the strands behind the card so the form reads on a calm surface. */}
      <div className="flow-veil absolute inset-0" />
    </div>
  );
}
