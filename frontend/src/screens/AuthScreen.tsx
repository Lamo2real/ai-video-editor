import { useEffect, useState, type FormEvent } from "react";
import { BrandMark } from "../components/BrandMark";
import { Icon } from "../components/Icon";
import { Button, Field, Notice } from "../components/ui";
import { clearAuthLink, parseAuthLink, type AuthLink } from "../lib/authLink";
import { errorMessage, useServices } from "../services";

type Mode = "signin" | "welcome" | "confirm" | "forgot" | "reset";

const MIN_PASSWORD = 10;

function capitalize(name: string) {
  return name ? name[0].toUpperCase() + name.slice(1) : name;
}

export function AuthScreen({ onSignedIn }: { onSignedIn: () => void }) {
  const { auth } = useServices();
  // Opened from an email: the link already says who this is and carries the code.
  const [link, setLink] = useState<AuthLink | null>(() =>
    parseAuthLink(location.hash),
  );
  const [mode, setMode] = useState<Mode>(link?.kind ?? "signin");
  const [email, setEmail] = useState(link?.email ?? "");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [code, setCode] = useState(link?.code ?? "");
  const [codeFromLink, setCodeFromLink] = useState(Boolean(link));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  const name = link?.kind === "welcome" ? capitalize(link.name) : "";

  // A link opened while this screen is already showing (same tab): start over from it.
  useEffect(() => {
    const on = () => {
      const next = parseAuthLink(location.hash);
      if (!next) return;
      setLink(next);
      setMode(next.kind);
      setEmail(next.email);
      setCode(next.code);
      setCodeFromLink(true);
      setPassword("");
      setError(null);
      setInfo(null);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const switchTo = (m: Mode) => {
    setMode(m);
    setError(null);
    setInfo(null);
    setCode("");
    setCodeFromLink(false);
    setPassword("");
  };

  const finish = () => {
    clearAuthLink();
    onSignedIn();
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setInfo(null);
    const who = email.trim();
    try {
      if (mode === "signin") {
        await auth.signIn(who, password);
        finish();
      } else if (mode === "welcome") {
        await auth.acceptInvite(who, code, password);
        finish();
      } else if (mode === "confirm") {
        await auth.confirmSignUp(who, code.trim());
        switchTo("signin");
        setInfo("Your account is ready. Sign in now.");
      } else if (mode === "forgot") {
        await auth.forgotPassword(who);
        switchTo("reset");
        setInfo(
          "Check your email. Tap the button in it, or type the code here.",
        );
      } else {
        await auth.confirmForgotPassword(who, code.trim(), password);
        await auth.signIn(who, password);
        finish();
      }
    } catch (err) {
      const c = (err as { code?: string }).code;
      if (c === "UserNotConfirmedException") switchTo("confirm");
      if (c === "NewPasswordRequired" && mode === "signin") {
        // They typed the one-time password from the invite email: same as opening the link.
        const temp = password;
        switchTo("welcome");
        setCode(temp);
        setCodeFromLink(true);
        setInfo(errorMessage(err));
        setBusy(false);
        return;
      }
      if (
        c === "InviteExpired" ||
        (mode === "reset" && codeFromLink && c === "ExpiredCodeException")
      ) {
        // The link is spent: fall back to the normal screens with the email filled in.
        clearAuthLink();
        switchTo(mode === "reset" ? "forgot" : "signin");
      }
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const passwordOk = password.length >= MIN_PASSWORD;
  const choosing = mode === "welcome" || mode === "reset";

  const copy: Record<Mode, { title: string; lead: string; submit: string }> = {
    signin: {
      title: "Welcome back",
      lead: "Sign in to make your next video.",
      submit: "Sign in",
    },
    welcome: {
      title: name ? `Welcome to Cutline, ${name}` : "Welcome to Cutline",
      lead: "One last thing: choose a password. You'll use it to sign in next time.",
      submit: "Start using Cutline",
    },
    confirm: {
      title: "Check your email",
      lead: "We sent you a 6 digit code. Type it below.",
      submit: "Confirm",
    },
    forgot: {
      title: "Reset your password",
      lead: "We'll email you a button to choose a new one.",
      submit: "Email me",
    },
    reset: {
      title: "Choose a new password",
      lead: codeFromLink
        ? "Pick one you'll remember."
        : "Type the code from your email and your new password.",
      submit: "Save and sign in",
    },
  };

  const showEmailField =
    mode === "signin" ||
    mode === "forgot" ||
    ((mode === "confirm" || mode === "reset") && !codeFromLink && !email);
  const showCode = (mode === "confirm" || mode === "reset") && !codeFromLink;

  return (
    <div className="auth">
      <div className="auth-brand">
        <BrandMark size={36} />
        <span>Cutline</span>
      </div>
      <form className="auth-card" onSubmit={submit} noValidate>
        <h1>{copy[mode].title}</h1>
        <p className="lead">{copy[mode].lead}</p>
        {error && <Notice>{error}</Notice>}
        {info && <Notice tone="info">{info}</Notice>}

        {!showEmailField && email && (
          <div className="auth-who" aria-label="Your email">
            <span className="avatar small" aria-hidden>
              {(name || email)[0].toUpperCase()}
            </span>
            <span className="auth-who-email">{email}</span>
          </div>
        )}

        {showEmailField && (
          <Field label="Email">
            <input
              type="email"
              autoComplete="email"
              inputMode="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </Field>
        )}
        {showCode && (
          <Field label="Code from your email">
            <input
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              required
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
              className="code-input"
            />
          </Field>
        )}
        {(mode === "signin" || choosing) && (
          <Field label={choosing ? "Your new password" : "Password"}>
            <span className="password-field">
              <input
                type={showPassword ? "text" : "password"}
                autoComplete={
                  mode === "signin" ? "current-password" : "new-password"
                }
                required
                autoFocus={choosing}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <button
                type="button"
                className="password-toggle"
                onClick={() => setShowPassword((v) => !v)}
                aria-pressed={showPassword}
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </span>
          </Field>
        )}
        {choosing && (
          <p
            className={`password-rule ${passwordOk ? "is-ok" : ""}`}
            aria-live="polite"
          >
            <span className="password-rule-mark" aria-hidden>
              {passwordOk && <Icon name="check" size={14} />}
            </span>
            At least {MIN_PASSWORD} characters
            {!passwordOk && password.length > 0 && (
              <span className="muted">
                {" "}
                ({MIN_PASSWORD - password.length} more)
              </span>
            )}
          </p>
        )}

        <Button
          type="submit"
          variant="primary"
          size="lg"
          busy={busy}
          disabled={choosing && !passwordOk}
          className="full"
        >
          {copy[mode].submit}
        </Button>

        <div className="auth-links">
          {mode === "signin" && (
            <button
              type="button"
              className="link"
              onClick={() => switchTo("forgot")}
            >
              Forgot password?
            </button>
          )}
          {mode === "confirm" && (
            <button
              type="button"
              className="link"
              onClick={async () => {
                try {
                  await auth.resendCode(email.trim());
                  setInfo("We sent a new code.");
                } catch (err) {
                  setError(errorMessage(err));
                }
              }}
            >
              Send the code again
            </button>
          )}
          {mode !== "signin" && (
            <button
              type="button"
              className="link"
              onClick={() => {
                clearAuthLink();
                switchTo("signin");
              }}
            >
              {mode === "welcome"
                ? "I already have a password"
                : "Back to sign in"}
            </button>
          )}
        </div>
      </form>
      {mode === "signin" && (
        <p className="auth-foot muted small">
          New here? Cutline is invite only. Your invite comes by email.
        </p>
      )}
    </div>
  );
}
