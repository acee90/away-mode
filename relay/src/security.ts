export const CLAIM_WINDOW_MS = 5 * 60 * 1000;
export const CLAIM_MAX_FAILURES = 5;

export const SECURITY_HEADERS: Record<string, string> = {
  "Content-Security-Policy":
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'self'",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "no-referrer",
  "X-Frame-Options": "DENY",
};

export function randomBytes(length: number): Uint8Array {
  const bytes = new Uint8Array(length);
  crypto.getRandomValues(bytes);
  return bytes;
}

export function randomHex(byteLength: number): string {
  return Array.from(randomBytes(byteLength), (b) => b.toString(16).padStart(2, "0")).join("");
}

export function randomBase64Url(byteLength: number): string {
  const bytes = randomBytes(byteLength);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

export function generatePairingCode(): string {
  const digits = new Uint32Array(1);
  crypto.getRandomValues(digits);
  const num = (digits[0] % 900000) + 100000;
  const s = String(num);
  return `${s.slice(0, 3)}-${s.slice(3)}`;
}

export function normalizeCode(raw: string): string {
  const digits = raw.replace(/[^0-9]/g, "");
  if (digits.length !== 6) return "";
  return `${digits.slice(0, 3)}-${digits.slice(3)}`;
}

export function normalizePairToken(raw: string): string {
  const trimmed = raw.trim();
  if (!/^[A-Za-z0-9_-]{16,128}$/.test(trimmed)) return "";
  return trimmed;
}

export function sanitizeDeviceName(raw: unknown): string {
  if (typeof raw !== "string") return "";
  return raw.trim().slice(0, 64);
}

export const VALID_POWER_PROFILES = ["adaptive", "power-saver", "balanced", "performance", "none"] as const;

export function normalizePowerProfile(raw: unknown): string {
  if (typeof raw !== "string") return "";
  const val = raw.trim().toLowerCase();
  return (VALID_POWER_PROFILES as readonly string[]).includes(val) ? val : "";
}

export interface NormalizedFanCommand {
  fan_id: string;
  mode: "auto" | "manual";
  percent?: number;
}

export function normalizeFanCommand(raw: {
  fan_id?: unknown;
  mode?: unknown;
  percent?: unknown;
}): NormalizedFanCommand | null {
  if (typeof raw.fan_id !== "string") return null;
  const fanId = raw.fan_id.trim();
  if (!/^[a-zA-Z0-9._:-]{1,64}$/.test(fanId)) return null;

  if (typeof raw.mode !== "string") return null;
  const mode = raw.mode.trim().toLowerCase();
  if (mode !== "auto" && mode !== "manual") return null;

  if (mode === "auto") {
    return { fan_id: fanId, mode: "auto" };
  }

  const pct = typeof raw.percent === "number" ? raw.percent : Number(raw.percent);
  if (!Number.isFinite(pct) || pct < 0 || pct > 100) return null;
  return { fan_id: fanId, mode: "manual", percent: Math.round(pct) };
}

export async function hashTokenTag(token: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  const bytes = new Uint8Array(digest).slice(0, 12);
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `tok:${hex}`;
}

export interface SqlCursorLike {
  toArray(): Record<string, unknown>[];
}

export interface SqlLike {
  exec(query: string, ...args: unknown[]): SqlCursorLike;
}

export function isRateLimited(sql: SqlLike, ip: string, now: number): boolean {
  const cutoff = now - CLAIM_WINDOW_MS;
  sql.exec("DELETE FROM claim_attempts WHERE attempted_at < ?", cutoff);
  const rows = sql
    .exec("SELECT COUNT(*) AS cnt FROM claim_attempts WHERE ip = ? AND attempted_at >= ?", ip, cutoff)
    .toArray();
  const cnt = Number(rows[0]?.cnt ?? 0);
  return cnt >= CLAIM_MAX_FAILURES;
}

export function recordFailedAttempt(sql: SqlLike, ip: string, now: number): void {
  sql.exec("INSERT INTO claim_attempts (ip, attempted_at) VALUES (?, ?)", ip, now);
}

export function clearFailedAttempts(sql: SqlLike, ip: string): void {
  sql.exec("DELETE FROM claim_attempts WHERE ip = ?", ip);
}

const RELEASE_PATH_RE =
  /^\/releases\/(latest|v[0-9A-Za-z._-]+)\/(away-mode-linux-x86_64|away-mode-windows-x86_64\.exe|SHA256SUMS\.txt)$/;

export function parseReleasePath(
  pathname: string
): { key: string; tag: string; filename: string; isLatest: boolean } | null {
  const m = pathname.match(RELEASE_PATH_RE);
  if (!m) return null;
  const [, tag, filename] = m;
  if (tag.includes("..")) return null;
  return {
    key: `releases/${tag}/${filename}`,
    tag,
    filename,
    isLatest: tag === "latest",
  };
}
