import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import {
  CLAIM_MAX_FAILURES,
  CLAIM_WINDOW_MS,
  clearFailedAttempts,
  generatePairingCode,
  hashTokenTag,
  isRateLimited,
  normalizeCode,
  normalizeFanCommand,
  normalizePairToken,
  normalizePowerProfile,
  parseReleasePath,
  randomBase64Url,
  randomHex,
  recordFailedAttempt,
  sanitizeDeviceName,
} from "../src/security.ts";

function makeRateLimitSql() {
  const db = new DatabaseSync(":memory:");
  db.exec("CREATE TABLE claim_attempts (ip TEXT NOT NULL, attempted_at INTEGER NOT NULL)");
  return {
    exec(query, ...args) {
      const rows = db.prepare(query).all(...args);
      return Object.assign(rows, { toArray: () => rows });
    },
  };
}

test("pairing code and token normalization", () => {
  const code = generatePairingCode();
  assert.match(code, /^\d{3}-\d{3}$/);
  assert.equal(normalizeCode("482910"), "482-910");
  assert.equal(normalizeCode("482-910"), "482-910");
  assert.equal(normalizeCode("12345"), "");

  const tok = randomBase64Url(24);
  assert.equal(normalizePairToken(tok), tok);
  assert.equal(normalizePairToken("short"), "");
  assert.equal(normalizePairToken("bad token with spaces!"), "");
  assert.equal(randomHex(16).length, 32);
  assert.equal(sanitizeDeviceName("  ubuntu-pc  "), "ubuntu-pc");
  assert.equal(normalizePowerProfile(" Power-Saver "), "power-saver");
  assert.equal(normalizePowerProfile("adaptive"), "adaptive");
  assert.equal(normalizePowerProfile("invalid"), "");

  assert.deepEqual(normalizeFanCommand({ fan_id: "amdgpu:1", mode: "auto" }), {
    fan_id: "amdgpu:1",
    mode: "auto",
  });
  assert.deepEqual(normalizeFanCommand({ fan_id: "all", mode: "MANUAL", percent: 50 }), {
    fan_id: "all",
    mode: "manual",
    percent: 50,
  });
  assert.deepEqual(normalizeFanCommand({ fan_id: "nct6775:2", mode: "manual", percent: 0 }), {
    fan_id: "nct6775:2",
    mode: "manual",
    percent: 0,
  });
  assert.deepEqual(normalizeFanCommand({ fan_id: "nct6775:2", mode: "manual", percent: 100 }), {
    fan_id: "nct6775:2",
    mode: "manual",
    percent: 100,
  });
  assert.equal(normalizeFanCommand({ fan_id: "../bad", mode: "auto" }), null);
  assert.equal(normalizeFanCommand({ fan_id: "amdgpu:1", mode: "manual" }), null);
  assert.equal(normalizeFanCommand({ fan_id: "amdgpu:1", mode: "manual", percent: 101 }), null);
  assert.equal(normalizeFanCommand({ fan_id: "amdgpu:1", mode: "manual", percent: -1 }), null);
  assert.equal(normalizeFanCommand({ fan_id: "amdgpu:1", mode: "turbo", percent: 50 }), null);
});

test("IP rate limiting blocks after max failures and resets after clear or window", () => {
  const sql = makeRateLimitSql();
  const base = 1_700_000_000_000;
  for (let i = 0; i < CLAIM_MAX_FAILURES - 1; i++) {
    recordFailedAttempt(sql, "1.2.3.4", base + i * 1000);
    assert.equal(isRateLimited(sql, "1.2.3.4", base + i * 1000), false);
  }
  recordFailedAttempt(sql, "1.2.3.4", base + 5000);
  assert.equal(isRateLimited(sql, "1.2.3.4", base + 6000), true);
  assert.equal(isRateLimited(sql, "5.6.7.8", base + 6000), false);

  // Window expiration clears old attempts
  assert.equal(isRateLimited(sql, "1.2.3.4", base + 5000 + CLAIM_WINDOW_MS + 1), false);

  // Explicit clear on successful claim
  for (let i = 0; i < CLAIM_MAX_FAILURES; i++) {
    recordFailedAttempt(sql, "9.9.9.9", base + i);
  }
  assert.equal(isRateLimited(sql, "9.9.9.9", base + 10), true);
  clearFailedAttempts(sql, "9.9.9.9");
  assert.equal(isRateLimited(sql, "9.9.9.9", base + 10), false);
});

test("hashTokenTag produces deterministic compact tag", async () => {
  const t1 = await hashTokenTag("secret-token-a");
  const t2 = await hashTokenTag("secret-token-a");
  const t3 = await hashTokenTag("secret-token-b");
  assert.equal(t1, t2);
  assert.notEqual(t1, t3);
  assert.match(t1, /^tok:[0-9a-f]{24}$/);
});

test("parseReleasePath allows known assets and rejects traversal or unknown files", () => {
  assert.deepEqual(parseReleasePath("/releases/latest/away-mode-linux-x86_64"), {
    key: "releases/latest/away-mode-linux-x86_64",
    tag: "latest",
    filename: "away-mode-linux-x86_64",
    isLatest: true,
  });
  assert.deepEqual(parseReleasePath("/releases/v0.2.0/away-mode-windows-x86_64.exe"), {
    key: "releases/v0.2.0/away-mode-windows-x86_64.exe",
    tag: "v0.2.0",
    filename: "away-mode-windows-x86_64.exe",
    isLatest: false,
  });
  assert.deepEqual(parseReleasePath("/releases/v0.2.0-rc1/SHA256SUMS.txt"), {
    key: "releases/v0.2.0-rc1/SHA256SUMS.txt",
    tag: "v0.2.0-rc1",
    filename: "SHA256SUMS.txt",
    isLatest: false,
  });

  assert.equal(parseReleasePath("/releases/../secret/away-mode-linux-x86_64"), null);
  assert.equal(parseReleasePath("/releases/v0.2.0..bad/away-mode-linux-x86_64"), null);
  assert.equal(parseReleasePath("/releases/latest/not-allowed"), null);
  assert.equal(parseReleasePath("/releases/main/away-mode-linux-x86_64"), null);
});
