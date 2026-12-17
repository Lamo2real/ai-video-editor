import { describe, expect, it } from "vitest";
import { parseAuthLink } from "./authLink";

describe("auth links", () => {
  it("reads the invite link", () => {
    expect(
      parseAuthLink(
        "#/welcome?email=Sam%2Bx%40Example.com&name=Sam&code=Ab3dEf9hIj",
      ),
    ).toEqual({
      kind: "welcome",
      email: "sam+x@example.com",
      name: "Sam",
      code: "Ab3dEf9hIj",
    });
  });

  it("reads the reset link", () => {
    expect(parseAuthLink("#/reset?email=a%40b.co&code=123456")).toEqual({
      kind: "reset",
      email: "a@b.co",
      code: "123456",
    });
  });

  it("ignores other pages and broken links", () => {
    expect(parseAuthLink("#/settings")).toBeNull();
    expect(parseAuthLink("#/welcome?email=a%40b.co")).toBeNull();
    expect(parseAuthLink("#/welcome?email=a%40b.co&code={####}")).toBeNull();
  });
});
