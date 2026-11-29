// @ts-check
// The versions and editions the Worker may count (ADR 075 §8). Shared by the request
// path and the roll-up, so D1 can only ever hold what the Worker itself writes.
import RELEASES from "../releases.txt";

export const EDITIONS = new Set(["addon", "compose", "compose-light"]);

/** Versions listed in releases.txt; anything else is counted as "other". */
export function releases(text = RELEASES) {
  return new Set(
    text
      .split("\n")
      .map((line) => line.replace(/#.*/, "").trim())
      .filter(Boolean),
  );
}

export const KNOWN = releases();
