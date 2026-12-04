import { afterEach, describe, expect, it } from "vitest";
import {
  cancelTokenFor,
  forgetAllBuilds,
  forgetBuild,
  holdsCancelToken,
  joinedBuild,
  rememberBuild,
} from "./buildSessions";

afterEach(forgetAllBuilds);

describe("build sessions", () => {
  it("holds a token for the build this tab started", () => {
    rememberBuild("job-1", { cancelToken: "t-1", joined: false });
    expect(holdsCancelToken("job-1")).toBe(true);
    expect(cancelTokenFor("job-1")).toBe("t-1");
    expect(joinedBuild("job-1")).toBe(false);
    expect(holdsCancelToken("job-2")).toBe(false);
  });

  it("records a joined build, which has no token", () => {
    rememberBuild("job-1", { cancelToken: null, joined: true });
    expect(holdsCancelToken("job-1")).toBe(false);
    expect(joinedBuild("job-1")).toBe(true);
  });

  it("never lets a joined answer erase the token of a build this tab started", () => {
    rememberBuild("job-1", { cancelToken: "t-1", joined: false });
    rememberBuild("job-1", { cancelToken: null, joined: true });
    expect(cancelTokenFor("job-1")).toBe("t-1");
    expect(joinedBuild("job-1")).toBe(false);
  });

  it("forgets a build", () => {
    rememberBuild("job-1", { cancelToken: "t-1", joined: false });
    forgetBuild("job-1");
    expect(cancelTokenFor("job-1")).toBeNull();
  });

  it("keeps the token out of every browser store", () => {
    rememberBuild("job-1", { cancelToken: "secret-token-value", joined: false });
    for (const store of [localStorage, sessionStorage]) {
      expect(JSON.stringify(Object.entries(store))).not.toContain("secret-token-value");
    }
    expect(document.cookie).not.toContain("secret-token-value");
  });
});
