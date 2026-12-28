import { deductions, isPullRequestUrl, parseGitHubDate, sumText } from "./format";

test("the sum matches the server's scoring", () => {
  const counts = { critical: 1, high: 1, medium: 1, low: 1 };
  expect(100 - deductions(counts)).toBe(31);
  expect(sumText(counts, 31)).toBe("100 − 40 − 20 − 7 − 2 = 31");
  expect(sumText({ critical: 0, high: 2, medium: 3, low: 0 }, 39)).toBe("100 − 2×20 − 3×7 = 39");
  expect(sumText({ critical: 0, high: 0, medium: 0, low: 0 }, 100)).toBe("100 = 100");
});

test("GitHub's expiry format is understood", () => {
  expect(parseGitHubDate("2026-12-29 18:30:00 UTC")?.toISOString()).toBe("2026-12-29T18:30:00.000Z");
  expect(parseGitHubDate("2026-12-29 18:30:00 +0530")?.toISOString()).toBe("2026-12-29T13:00:00.000Z");
  expect(parseGitHubDate("soon")).toBeNull();
});

test.each([
  ["https://github.com/a/b/pull/12", true],
  [" https://github.com/a/b/pull/12/files ", true],
  ["https://github.com/a/b/issues/12", false],
  ["https://github.com/a/b/pull/0", false],
  ["github.com/a/b/pull/1", false],
])("%s", (url, valid) => expect(isPullRequestUrl(url)).toBe(valid));
