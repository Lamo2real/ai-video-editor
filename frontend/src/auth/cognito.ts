// Talks to Cognito's JSON API directly, so the app needs no auth library.

export type Tokens = {
  idToken: string;
  accessToken: string;
  refreshToken: string;
  /** Epoch milliseconds when the id token expires. */
  expiresAt: number;
  email: string;
};

export interface KeyValueStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export class AuthError extends Error {
  constructor(message: string, readonly code: string) {
    super(message);
  }
}

export interface Auth {
  readonly email: string | null;
  isSignedIn(): boolean;
  signIn(email: string, password: string): Promise<void>;
  signUp(email: string, password: string): Promise<void>;
  confirmSignUp(email: string, code: string): Promise<void>;
  resendCode(email: string): Promise<void>;
  forgotPassword(email: string): Promise<void>;
  confirmForgotPassword(email: string, code: string, password: string): Promise<void>;
  /** Returns a valid id token, refreshing it when it is about to expire. */
  getIdToken(force?: boolean): Promise<string>;
  signOut(): void;
}

const STORAGE_KEY = "cutline.tokens";
/** Refresh when less than this much lifetime is left. */
export const REFRESH_MARGIN_MS = 5 * 60 * 1000;

const FRIENDLY: Record<string, string> = {
  NotAuthorizedException: "That email and password do not match. Try again or reset your password.",
  UserNotFoundException: "That email and password do not match. Try again or reset your password.",
  UserNotConfirmedException: "Your account is not confirmed yet. Enter the code we emailed you.",
  UsernameExistsException: "An account with this email already exists. Sign in instead.",
  CodeMismatchException: "That code is not right. Check the email and try again.",
  ExpiredCodeException: "That code has expired. Ask for a new one.",
  InvalidPasswordException: "Use at least 8 characters with an uppercase letter, a lowercase letter and a number.",
  InvalidParameterException: "Check that the email and password are filled in correctly.",
  LimitExceededException: "Too many tries. Wait a few minutes and try again.",
  TooManyRequestsException: "Too many tries. Wait a few minutes and try again.",
};

export class CognitoAuth implements Auth {
  private tokens: Tokens | null;

  constructor(
    private readonly region: string,
    private readonly clientId: string,
    private readonly store: KeyValueStore,
    private readonly fetchImpl: typeof fetch = (...a) => fetch(...a),
    private readonly now: () => number = () => Date.now(),
  ) {
    const raw = store.getItem(STORAGE_KEY);
    this.tokens = raw ? (JSON.parse(raw) as Tokens) : null;
  }

  get email() {
    return this.tokens?.email ?? null;
  }

  isSignedIn() {
    return this.tokens !== null;
  }

  private async call<T>(target: string, body: Record<string, unknown>): Promise<T> {
    let res: Response;
    try {
      res = await this.fetchImpl(`https://cognito-idp.${this.region}.amazonaws.com/`, {
        method: "POST",
        headers: {
          "Content-Type": "application/x-amz-json-1.1",
          "X-Amz-Target": `AWSCognitoIdentityProviderService.${target}`,
        },
        body: JSON.stringify(body),
      });
    } catch {
      throw new AuthError("No connection. Check your internet and try again.", "Network");
    }
    const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    if (!res.ok) {
      const code = String(data.__type ?? "Unknown").split("#").pop() ?? "Unknown";
      throw new AuthError(FRIENDLY[code] ?? String(data.message ?? "Something went wrong. Try again."), code);
    }
    return data as T;
  }

  private save(t: Tokens | null) {
    this.tokens = t;
    if (t) this.store.setItem(STORAGE_KEY, JSON.stringify(t));
    else this.store.removeItem(STORAGE_KEY);
  }

  async signIn(email: string, password: string) {
    const res = await this.call<{ AuthenticationResult?: Record<string, string | number> }>("InitiateAuth", {
      AuthFlow: "USER_PASSWORD_AUTH",
      ClientId: this.clientId,
      AuthParameters: { USERNAME: email, PASSWORD: password },
    });
    const r = res.AuthenticationResult;
    if (!r) throw new AuthError("This sign-in needs an extra step the app does not support yet.", "Challenge");
    this.save({
      idToken: String(r.IdToken),
      accessToken: String(r.AccessToken),
      refreshToken: String(r.RefreshToken),
      expiresAt: this.now() + Number(r.ExpiresIn) * 1000,
      email,
    });
  }

  async signUp(email: string, password: string) {
    await this.call("SignUp", {
      ClientId: this.clientId,
      Username: email,
      Password: password,
      UserAttributes: [{ Name: "email", Value: email }],
    });
  }

  async confirmSignUp(email: string, code: string) {
    await this.call("ConfirmSignUp", { ClientId: this.clientId, Username: email, ConfirmationCode: code });
  }

  async resendCode(email: string) {
    await this.call("ResendConfirmationCode", { ClientId: this.clientId, Username: email });
  }

  async forgotPassword(email: string) {
    await this.call("ForgotPassword", { ClientId: this.clientId, Username: email });
  }

  async confirmForgotPassword(email: string, code: string, password: string) {
    await this.call("ConfirmForgotPassword", {
      ClientId: this.clientId,
      Username: email,
      ConfirmationCode: code,
      Password: password,
    });
  }

  private refreshing: Promise<void> | null = null;

  private async refresh() {
    const t = this.tokens;
    if (!t) throw new AuthError("Please sign in again.", "SignedOut");
    try {
      const res = await this.call<{ AuthenticationResult: Record<string, string | number> }>("InitiateAuth", {
        AuthFlow: "REFRESH_TOKEN_AUTH",
        ClientId: this.clientId,
        AuthParameters: { REFRESH_TOKEN: t.refreshToken },
      });
      const r = res.AuthenticationResult;
      this.save({
        ...t,
        idToken: String(r.IdToken),
        accessToken: String(r.AccessToken),
        // Cognito only returns a new refresh token when rotation is on.
        refreshToken: r.RefreshToken ? String(r.RefreshToken) : t.refreshToken,
        expiresAt: this.now() + Number(r.ExpiresIn) * 1000,
      });
    } catch (e) {
      if (e instanceof AuthError && e.code === "NotAuthorizedException") {
        this.save(null);
        throw new AuthError("Your session ended. Please sign in again.", "SignedOut");
      }
      throw e;
    }
  }

  async getIdToken(force = false) {
    if (!this.tokens) throw new AuthError("Please sign in.", "SignedOut");
    if (force || this.tokens.expiresAt - this.now() < REFRESH_MARGIN_MS) {
      // Share one refresh between parallel callers.
      this.refreshing ??= this.refresh().finally(() => (this.refreshing = null));
      await this.refreshing;
    }
    return this.tokens!.idToken;
  }

  signOut() {
    this.save(null);
  }
}

/** Accepts any email, password and code. Used with VITE_MOCK=1. */
export class MockAuth implements Auth {
  private user: string | null;
  constructor(private readonly store: KeyValueStore) {
    this.user = store.getItem("cutline.mockUser");
  }
  get email() {
    return this.user;
  }
  isSignedIn() {
    return this.user !== null;
  }
  async signIn(email: string, password: string) {
    if (!email || !password) throw new AuthError("Enter your email and password.", "InvalidParameterException");
    this.user = email;
    this.store.setItem("cutline.mockUser", email);
  }
  async signUp() {}
  async confirmSignUp(_e: string, code: string) {
    if (!/^\d{6}$/.test(code)) throw new AuthError(FRIENDLY.CodeMismatchException, "CodeMismatchException");
  }
  async resendCode() {}
  async forgotPassword() {}
  async confirmForgotPassword() {}
  async getIdToken() {
    return "mock-token";
  }
  signOut() {
    this.user = null;
    this.store.removeItem("cutline.mockUser");
  }
}
