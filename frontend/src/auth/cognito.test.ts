import { describe, expect, it, vi } from "vitest";
import { AuthError, CognitoAuth, REFRESH_MARGIN_MS, type KeyValueStore } from "./cognito";

function memoryStore(): KeyValueStore & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => void data.set(k, v), removeItem: (k) => void data.delete(k) };
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

describe("CognitoAuth", () => {
  it("signs in and stores tokens", async () => {
    const store = memoryStore();
    const fetchImpl = vi.fn(async () =>
      json(200, { AuthenticationResult: { IdToken: "id1", AccessToken: "a1", RefreshToken: "r1", ExpiresIn: 3600 } }),
    );
    const auth = new CognitoAuth("eu-west-1", "client", store, fetchImpl as unknown as typeof fetch, () => 0);
    await auth.signIn("me@example.com", "pw");
    expect(auth.isSignedIn()).toBe(true);
    expect(await auth.getIdToken()).toBe("id1");
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://cognito-idp.eu-west-1.amazonaws.com/");
    expect((init.headers as Record<string, string>)["X-Amz-Target"]).toBe("AWSCognitoIdentityProviderService.InitiateAuth");
    expect(JSON.parse(String(init.body)).AuthFlow).toBe("USER_PASSWORD_AUTH");
  });

  it("refreshes once when the token is near expiry and keeps the refresh token", async () => {
    const store = memoryStore();
    let now = 0;
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(json(200, { AuthenticationResult: { IdToken: "id1", AccessToken: "a1", RefreshToken: "r1", ExpiresIn: 3600 } }))
      .mockResolvedValueOnce(json(200, { AuthenticationResult: { IdToken: "id2", AccessToken: "a2", ExpiresIn: 3600 } }));
    const auth = new CognitoAuth("eu-west-1", "client", store, fetchImpl as unknown as typeof fetch, () => now);
    await auth.signIn("me@example.com", "pw");
    now = 3600 * 1000 - REFRESH_MARGIN_MS + 1;
    const [a, b] = await Promise.all([auth.getIdToken(), auth.getIdToken()]);
    expect([a, b]).toEqual(["id2", "id2"]);
    expect(fetchImpl).toHaveBeenCalledTimes(2);
    const body = JSON.parse(String((fetchImpl.mock.calls[1] as [string, RequestInit])[1].body));
    expect(body).toMatchObject({ AuthFlow: "REFRESH_TOKEN_AUTH", AuthParameters: { REFRESH_TOKEN: "r1" } });
    expect(JSON.parse(store.data.get("cutline.tokens")!).refreshToken).toBe("r1");
  });

  it("signs out when the refresh token is rejected", async () => {
    const store = memoryStore();
    store.setItem("cutline.tokens", JSON.stringify({ idToken: "x", accessToken: "x", refreshToken: "bad", expiresAt: 0, email: "a" }));
    const fetchImpl = vi.fn(async () => json(400, { __type: "NotAuthorizedException", message: "Refresh Token has expired" }));
    const auth = new CognitoAuth("eu-west-1", "client", store, fetchImpl as unknown as typeof fetch, () => 1000);
    await expect(auth.getIdToken()).rejects.toBeInstanceOf(AuthError);
    expect(auth.isSignedIn()).toBe(false);
  });

  it("turns Cognito errors into plain words", async () => {
    const fetchImpl = vi.fn(async () => json(400, { __type: "com.amazon#UsernameExistsException", message: "User already exists" }));
    const auth = new CognitoAuth("eu-west-1", "client", memoryStore(), fetchImpl as unknown as typeof fetch);
    await expect(auth.signUp("a@b.c", "Password1")).rejects.toThrow(/already exists/);
  });
});
