import { BrandMark } from "../components/BrandMark";
import { useState, type FormEvent } from "react";
import { useServices, errorMessage } from "../services";
import { Button, Field, Notice } from "../components/ui";

type Mode = "signin" | "signup" | "confirm" | "forgot" | "reset";

const TITLES: Record<Mode, { title: string; lead: string }> = {
  signin: { title: "Welcome back", lead: "Sign in to make your next video." },
  signup: {
    title: "Create your account",
    lead: "It takes one minute. You only do this once.",
  },
  confirm: {
    title: "Check your email",
    lead: "We sent you a 6 digit code. Type it below.",
  },
  forgot: {
    title: "Reset your password",
    lead: "We will email you a code to set a new one.",
  },
  reset: {
    title: "Choose a new password",
    lead: "Type the code from your email and your new password.",
  },
};

export function AuthScreen({ onSignedIn }: { onSignedIn: () => void }) {
  const { auth } = useServices();
  const [mode, setMode] = useState<Mode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  const switchTo = (m: Mode) => {
    setMode(m);
    setError(null);
    setInfo(null);
    setCode("");
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      if (mode === "signin") {
        await auth.signIn(email.trim(), password);
        onSignedIn();
      } else if (mode === "signup") {
        await auth.signUp(email.trim(), password);
        switchTo("confirm");
      } else if (mode === "confirm") {
        await auth.confirmSignUp(email.trim(), code.trim());
        if (password) {
          await auth.signIn(email.trim(), password);
          onSignedIn();
        } else {
          switchTo("signin");
          setInfo("Your account is ready. Sign in now.");
        }
      } else if (mode === "forgot") {
        await auth.forgotPassword(email.trim());
        switchTo("reset");
      } else {
        await auth.confirmForgotPassword(email.trim(), code.trim(), password);
        switchTo("signin");
        setInfo("Your password is changed. Sign in with the new one.");
      }
    } catch (err) {
      const msg = errorMessage(err);
      if ((err as { code?: string }).code === "UserNotConfirmedException")
        switchTo("confirm");
      setError(msg);
    } finally {
      setBusy(false);
    }
  }

  const needsEmail = mode !== "confirm" || !email;
  const needsPassword =
    mode === "signin" || mode === "signup" || mode === "reset";
  const needsCode = mode === "confirm" || mode === "reset";
  const submitText = {
    signin: "Sign in",
    signup: "Create account",
    confirm: "Confirm",
    forgot: "Send me a code",
    reset: "Save new password",
  }[mode];

  return (
    <div className="auth">
      <div className="auth-brand">
        <BrandMark size={36} />
        <span>Cutline</span>
      </div>
      <form className="auth-card" onSubmit={submit} noValidate>
        <h1>{TITLES[mode].title}</h1>
        <p className="lead">{TITLES[mode].lead}</p>
        {error && <Notice>{error}</Notice>}
        {info && <Notice tone="info">{info}</Notice>}
        {needsEmail && (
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
        {needsCode && (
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
        {needsPassword && (
          <Field
            label={mode === "reset" ? "New password" : "Password"}
            hint={
              mode === "signin"
                ? undefined
                : "At least 8 characters, with a capital letter and a number."
            }
          >
            <input
              type="password"
              autoComplete={
                mode === "signin" ? "current-password" : "new-password"
              }
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
        )}
        <Button
          type="submit"
          variant="primary"
          size="lg"
          busy={busy}
          className="full"
        >
          {submitText}
        </Button>
        <div className="auth-links">
          {mode === "signin" && (
            <>
              <button
                type="button"
                className="link"
                onClick={() => switchTo("signup")}
              >
                New here? Create an account
              </button>
              <button
                type="button"
                className="link"
                onClick={() => switchTo("forgot")}
              >
                Forgot password?
              </button>
            </>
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
              onClick={() => switchTo("signin")}
            >
              Back to sign in
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
