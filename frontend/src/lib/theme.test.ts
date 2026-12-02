import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { runInNewContext } from "node:vm";
import { beforeEach, describe, expect, it } from "vitest";
import {
  THEME_ATTRIBUTE,
  THEME_PREFERENCES,
  THEME_STORAGE_KEY,
  applyPreference,
  parsePreference,
  readPreference,
  savePreference,
} from "./theme";

const blocked = (): Storage => {
  throw new DOMException("denied", "SecurityError");
};
const full = (): Storage =>
  ({
    getItem: () => null,
    setItem: () => {
      throw new DOMException("quota", "QuotaExceededError");
    },
  }) as unknown as Storage;

describe("theme preference", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute(THEME_ATTRIBUTE);
  });

  it("falls back to system for anything unknown", () => {
    expect(parsePreference("dark")).toBe("dark");
    expect(parsePreference("light")).toBe("light");
    for (const v of [null, undefined, "", "system", "DARK", "purple", 1]) {
      expect(parsePreference(v)).toBe("system");
    }
  });

  it("stores and reads a choice", () => {
    expect(savePreference("dark")).toBe(true);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(readPreference()).toBe("dark");
  });

  it("works when storage throws on access, on read or on write", () => {
    expect(readPreference(blocked)).toBe("system");
    expect(savePreference("dark", blocked)).toBe(false);
    expect(savePreference("dark", full)).toBe(false);
    expect(readPreference(full)).toBe("system");
  });

  it("sets data-theme for light and dark and removes it for system", () => {
    applyPreference("dark");
    expect(document.documentElement).toHaveAttribute(THEME_ATTRIBUTE, "dark");
    applyPreference("light");
    expect(document.documentElement).toHaveAttribute(THEME_ATTRIBUTE, "light");
    applyPreference("system");
    expect(document.documentElement).not.toHaveAttribute(THEME_ATTRIBUTE);
    expect(THEME_PREFERENCES).toEqual(["light", "dark", "system"]);
  });
});

describe("public/theme-init.js (the no-flash bootstrap)", () => {
  const source = readFileSync(resolve(process.cwd(), "public/theme-init.js"), "utf8");

  function run(getItem: (key: string) => string | null) {
    const attributes: Record<string, string> = {};
    runInNewContext(source, {
      window: { localStorage: { getItem } },
      document: {
        documentElement: {
          setAttribute: (name: string, value: string) => (attributes[name] = value),
        },
      },
    });
    return attributes;
  }

  it("sets the stored light or dark theme under the same key and attribute as the app", () => {
    const read: string[] = [];
    const set = run((key) => (read.push(key), "dark"));
    expect(read).toEqual([THEME_STORAGE_KEY]);
    expect(set).toEqual({ [THEME_ATTRIBUTE]: "dark" });
    expect(run(() => "light")).toEqual({ [THEME_ATTRIBUTE]: "light" });
  });

  it("sets nothing for system, junk or a missing value", () => {
    for (const v of ["system", "purple", "", null]) expect(run(() => v)).toEqual({});
  });

  it("does not throw when storage does", () => {
    expect(
      run(() => {
        throw new DOMException("denied", "SecurityError");
      }),
    ).toEqual({});
  });
});
