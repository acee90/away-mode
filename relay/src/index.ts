import { DurableObject } from "cloudflare:workers";
import { PWA_HTML, PWA_ICON_SVG, PWA_MANIFEST } from "./pwa";
import { MonitorUsageStore } from "./monitor-usage";
import {
  SECURITY_HEADERS,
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
} from "./security";

export interface Env {
  DEVICE_RELAY: DurableObjectNamespace<DeviceRelayDO>;
  PAIRING_REGISTRY: DurableObjectNamespace<PairingRegistryDO>;
  ROOM_STORE: DurableObjectNamespace<RoomDO>;
  RELEASES_BUCKET?: R2Bucket;
}

interface DeviceState {
  mode: string;
  state: string;
  lastReason: string;
  lastChangedAt: string;
  deviceName?: string;
  power?: Record<string, unknown>;
}

type ClaimResult =
  | { ok: true; deviceId: string; clientToken: string; deviceName?: string }
  | { ok: false; rateLimited: boolean };

export class PairingRegistryDO extends DurableObject<Env> {
  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    ctx.blockConcurrencyWhile(async () => {
      this.ctx.storage.sql.exec(`
        CREATE TABLE IF NOT EXISTS pairing_codes (
          code TEXT PRIMARY KEY,
          device_id TEXT NOT NULL,
          device_secret TEXT NOT NULL,
          expires_at INTEGER NOT NULL,
          pair_token TEXT,
          device_name TEXT
        );
        CREATE TABLE IF NOT EXISTS claim_attempts (
          ip TEXT NOT NULL,
          attempted_at INTEGER NOT NULL
        );
      `);
      for (const alter of [
        "ALTER TABLE pairing_codes ADD COLUMN pair_token TEXT",
        "ALTER TABLE pairing_codes ADD COLUMN device_name TEXT",
      ]) {
        try {
          this.ctx.storage.sql.exec(alter);
        } catch {
          // column already exists
        }
      }
      this.ctx.storage.sql.exec("CREATE INDEX IF NOT EXISTS idx_pairing_token ON pairing_codes(pair_token)");
    });
  }

  async registerCode(
    deviceId: string,
    deviceSecret: string,
    rawDeviceName = "",
  ): Promise<{ code: string; pairToken: string; expiresAt: number }> {
    const now = Date.now();
    this.ctx.storage.sql.exec("DELETE FROM pairing_codes WHERE expires_at < ?", now);

    // Ensure device secret is registered on DeviceRelayDO
    const relay = this.env.DEVICE_RELAY.getByName(deviceId);
    const ok = await relay.verifyOrRegisterDevice(deviceSecret);
    if (!ok) {
      throw new Error("Invalid device secret");
    }

    const deviceName = sanitizeDeviceName(rawDeviceName);
    const code = generatePairingCode();
    const pairToken = randomBase64Url(24);
    const expiresAt = now + 5 * 60 * 1000;
    this.ctx.storage.sql.exec(
      `INSERT OR REPLACE INTO pairing_codes
       (code, device_id, device_secret, expires_at, pair_token, device_name)
       VALUES (?, ?, ?, ?, ?, ?)`,
      code,
      deviceId,
      deviceSecret,
      expiresAt,
      pairToken,
      deviceName,
    );
    return { code, pairToken, expiresAt };
  }

  async claim(params: { code?: string; token?: string; ip?: string }): Promise<ClaimResult> {
    const now = Date.now();
    const ip = (params.ip || "unknown").slice(0, 64);

    if (isRateLimited(this.ctx.storage.sql, ip, now)) {
      return { ok: false, rateLimited: true };
    }

    const token = params.token ? normalizePairToken(params.token) : "";
    const code = !token && params.code ? normalizeCode(params.code) : "";
    if (!token && !code) {
      recordFailedAttempt(this.ctx.storage.sql, ip, now);
      return { ok: false, rateLimited: false };
    }

    const rows = token
      ? this.ctx.storage.sql
          .exec<{ code: string; device_id: string; expires_at: number; device_name: string | null }>(
            "SELECT code, device_id, expires_at, device_name FROM pairing_codes WHERE pair_token = ?",
            token,
          )
          .toArray()
      : this.ctx.storage.sql
          .exec<{ code: string; device_id: string; expires_at: number; device_name: string | null }>(
            "SELECT code, device_id, expires_at, device_name FROM pairing_codes WHERE code = ?",
            code,
          )
          .toArray();

    if (rows.length === 0) {
      recordFailedAttempt(this.ctx.storage.sql, ip, now);
      return { ok: false, rateLimited: false };
    }

    const row = rows[0];
    this.ctx.storage.sql.exec("DELETE FROM pairing_codes WHERE code = ?", row.code);
    if (row.expires_at < now) {
      recordFailedAttempt(this.ctx.storage.sql, ip, now);
      return { ok: false, rateLimited: false };
    }

    clearFailedAttempts(this.ctx.storage.sql, ip);
    const clientToken = randomBase64Url(32);
    const deviceName = sanitizeDeviceName(row.device_name || "");
    const relay = this.env.DEVICE_RELAY.getByName(row.device_id);
    await relay.addClientToken(clientToken, deviceName);
    return {
      ok: true,
      deviceId: row.device_id,
      clientToken,
      ...(deviceName ? { deviceName } : {}),
    };
  }
}

export class DeviceRelayDO extends DurableObject<Env> {
  private readonly usage: MonitorUsageStore;
  private lastState: DeviceState = {
    mode: "NORMAL",
    state: "off",
    lastReason: "unknown",
    lastChangedAt: "",
  };

  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    this.usage = new MonitorUsageStore(ctx.storage.sql);
    ctx.blockConcurrencyWhile(async () => {
      this.ctx.storage.sql.exec(`
        CREATE TABLE IF NOT EXISTS device_meta (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS client_tokens (
          token TEXT PRIMARY KEY,
          created_at INTEGER NOT NULL
        );
      `);
      this.usage.initialize();
      const saved = this.ctx.storage.sql
        .exec<{ value: string }>("SELECT value FROM device_meta WHERE key = 'last_state'")
        .toArray();
      if (saved.length > 0) {
        try {
          this.lastState = JSON.parse(saved[0].value);
        } catch {
          // ignore corrupted cache
        }
      }
      const savedName = this.ctx.storage.sql
        .exec<{ value: string }>("SELECT value FROM device_meta WHERE key = 'device_name'")
        .toArray();
      if (savedName.length > 0 && savedName[0].value && !this.lastState.deviceName) {
        this.lastState.deviceName = savedName[0].value;
      }
    });
  }

  async verifyOrRegisterDevice(secret: string): Promise<boolean> {
    if (!secret || secret.length < 16) return false;
    const rows = this.ctx.storage.sql
      .exec<{ value: string }>("SELECT value FROM device_meta WHERE key = 'secret'")
      .toArray();
    if (rows.length === 0) {
      this.ctx.storage.sql.exec("INSERT INTO device_meta (key, value) VALUES ('secret', ?)", secret);
      return true;
    }
    return rows[0].value === secret;
  }

  async addClientToken(token: string, deviceName = ""): Promise<void> {
    this.ctx.storage.sql.exec(
      "INSERT OR REPLACE INTO client_tokens (token, created_at) VALUES (?, ?)",
      token,
      Date.now(),
    );
    const cleanName = sanitizeDeviceName(deviceName);
    if (cleanName) {
      this.ctx.storage.sql.exec(
        "INSERT OR REPLACE INTO device_meta (key, value) VALUES ('device_name', ?)",
        cleanName,
      );
      this.lastState.deviceName = cleanName;
    }
  }

  async revokeClientToken(token: string): Promise<void> {
    if (!token) return;
    this.ctx.storage.sql.exec("DELETE FROM client_tokens WHERE token = ?", token);
    const tag = await hashTokenTag(token);
    for (const ws of this.ctx.getWebSockets(tag)) {
      try {
        ws.close(4001, "Token revoked");
      } catch {
        // ignore already closed socket
      }
    }
    this.notifyClientCount();
  }

  private isClientTokenValid(token: string): boolean {
    if (!token) return false;
    const rows = this.ctx.storage.sql
      .exec<{ token: string }>("SELECT token FROM client_tokens WHERE token = ?", token)
      .toArray();
    return rows.length > 0;
  }

  private isDeviceOnline(): boolean {
    return this.ctx.getWebSockets("device").some((ws) => ws.readyState === WebSocket.OPEN);
  }

  private snapshot(deviceOnline = this.isDeviceOnline()) {
    return { deviceOnline, ...this.lastState, usage: this.usage.snapshot(deviceOnline, Date.now()) };
  }

  private broadcastToClients(payload: Record<string, unknown>): void {
    const raw = JSON.stringify(payload);
    for (const ws of this.ctx.getWebSockets("client")) {
      try {
        ws.send(raw);
      } catch {
        // ignore closed sockets
      }
    }
  }

  private broadcastToDevice(payload: Record<string, unknown>): void {
    const raw = JSON.stringify(payload);
    for (const ws of this.ctx.getWebSockets("device")) {
      try {
        ws.send(raw);
      } catch {
        // ignore closed sockets
      }
    }
  }

  private notifyClientCount(): void {
    this.broadcastToDevice({
      type: "clients",
      count: this.ctx.getWebSockets("client").length,
    });
  }

  private forwardCommandToDevice(action: string, extra?: Record<string, unknown>): boolean {
    const devices = this.ctx.getWebSockets("device");
    const msg = JSON.stringify({ type: "command", action, ...(extra || {}) });
    let sent = false;
    for (const ws of devices) {
      try {
        if (ws.readyState !== WebSocket.OPEN) continue;
        ws.send(msg);
        sent = true;
      } catch {
        // ignore
      }
    }
    return sent;
  }

  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);
    const upgrade = request.headers.get("Upgrade");

    if (url.pathname === "/ws/device" && upgrade === "websocket") {
      const secret = url.searchParams.get("secret") || "";
      const ok = await this.verifyOrRegisterDevice(secret);
      if (!ok) return new Response("Unauthorized device", { status: 401 });

      // Close previous stale device sockets
      this.usage.beginConnection(this.isDeviceOnline(), Date.now());
      for (const old of this.ctx.getWebSockets("device")) {
        try {
          old.close(1000, "Replaced by new connection");
        } catch {
          // ignore
        }
      }

      const pair = new WebSocketPair();
      this.ctx.acceptWebSocket(pair[1], ["device"]);
      pair[1].send(
        JSON.stringify({
          type: "clients",
          count: this.ctx.getWebSockets("client").length,
        }),
      );
      this.broadcastToClients({
        type: "state",
        ...this.snapshot(true),
      });
      return new Response(null, { status: 101, webSocket: pair[0] });
    }

    if (url.pathname === "/ws/client" && upgrade === "websocket") {
      const token = url.searchParams.get("token") || "";
      if (!this.isClientTokenValid(token)) {
        return new Response("Unauthorized client", { status: 401 });
      }
      const tag = await hashTokenTag(token);
      const pair = new WebSocketPair();
      this.ctx.acceptWebSocket(pair[1], ["client", tag]);
      this.notifyClientCount();
      pair[1].send(
        JSON.stringify({
          type: "state",
          ...this.snapshot(),
        }),
      );
      return new Response(null, { status: 101, webSocket: pair[0] });
    }

    const readStatus = url.pathname === "/api/status" && request.method === "GET";
    const writeCommand = url.pathname === "/api/command" && request.method === "POST";
    const revokeToken = url.pathname === "/api/revoke" && request.method === "POST";

    if (readStatus || writeCommand || revokeToken) {
      const auth = request.headers.get("Authorization") || "";
      const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
      if (!this.isClientTokenValid(token)) {
        return Response.json({ error: "unauthorized" }, { status: 401 });
      }
      if (revokeToken) {
        await this.revokeClientToken(token);
        return Response.json({ ok: true });
      }
      if (readStatus) {
        return Response.json(this.snapshot(), {
          headers: { "Cache-Control": "no-store" },
        });
      }
      const body = (await request.json().catch(() => ({}))) as {
        action?: string;
        profile?: string;
        fan_id?: unknown;
        mode?: unknown;
        percent?: unknown;
      };
      const action = (body.action || "").toLowerCase();
      if (action === "set_power_profile") {
        const profile = normalizePowerProfile(body.profile);
        if (!profile) return Response.json({ error: "invalid_profile" }, { status: 400 });
        const sent = this.forwardCommandToDevice("set_power_profile", { profile });
        if (!sent) return Response.json({ error: "device_offline" }, { status: 503 });
        return Response.json({ ok: true, action, profile });
      }
      if (action === "set_fan") {
        const cmd = normalizeFanCommand({
          fan_id: body.fan_id,
          mode: body.mode,
          percent: body.percent,
        });
        if (!cmd) return Response.json({ error: "invalid_fan_command" }, { status: 400 });
        const extra: Record<string, unknown> = { fan_id: cmd.fan_id, mode: cmd.mode };
        if (cmd.percent !== undefined) extra.percent = cmd.percent;
        const sent = this.forwardCommandToDevice("set_fan", extra);
        if (!sent) return Response.json({ error: "device_offline" }, { status: 503 });
        return Response.json({ ok: true, action, ...extra });
      }
      if (!["on", "off", "toggle", "status"].includes(action)) {
        return Response.json({ error: "invalid_action" }, { status: 400 });
      }
      const sent = this.forwardCommandToDevice(action);
      if (!sent) return Response.json({ error: "device_offline" }, { status: 503 });
      return Response.json({ ok: true, action });
    }

    return new Response("Not found", { status: 404 });
  }

  async webSocketMessage(ws: WebSocket, message: string | ArrayBuffer): Promise<void> {
    if (typeof message !== "string") return;
    let data: Record<string, unknown>;
    try {
      data = JSON.parse(message);
    } catch {
      return;
    }

    const tags = this.ctx.getTags(ws);
    if (tags.includes("device")) {
      if (data.type === "state" && ws.readyState === WebSocket.OPEN) {
        const changedAt = String(data.last_changed_at || data.timestamp || "");
        const power =
          data.power && typeof data.power === "object" && !Array.isArray(data.power)
            ? (data.power as Record<string, unknown>)
            : this.lastState.power;
        this.lastState = {
          mode: String(data.mode || "NORMAL"),
          state: String(data.state || "off"),
          lastReason: String(data.last_reason || data.reason || "sync"),
          lastChangedAt: changedAt || new Date().toISOString(),
          ...(this.lastState.deviceName ? { deviceName: this.lastState.deviceName } : {}),
          ...(power ? { power } : {}),
        };
        this.ctx.storage.transactionSync(() => {
          this.usage.report(String(data.mode), changedAt, Date.now());
          this.ctx.storage.sql.exec(
            "INSERT OR REPLACE INTO device_meta (key, value) VALUES ('last_state', ?)",
            JSON.stringify(this.lastState),
          );
        });
        this.broadcastToClients({
          type: "state",
          ...this.snapshot(true),
        });
      }
      return;
    }

    if (tags.includes("client")) {
      if (data.type === "command") {
        const action = String(data.action || "").toLowerCase();
        if (action === "set_power_profile") {
          const profile = normalizePowerProfile(data.profile);
          if (profile) this.forwardCommandToDevice("set_power_profile", { profile });
        } else if (action === "set_fan") {
          const cmd = normalizeFanCommand({
            fan_id: data.fan_id,
            mode: data.mode,
            percent: data.percent,
          });
          if (cmd) {
            const extra: Record<string, unknown> = { fan_id: cmd.fan_id, mode: cmd.mode };
            if (cmd.percent !== undefined) extra.percent = cmd.percent;
            this.forwardCommandToDevice("set_fan", extra);
          }
        } else if (["on", "off", "toggle", "status"].includes(action)) {
          this.forwardCommandToDevice(action);
        }
      }
    }
  }

  async webSocketClose(ws: WebSocket): Promise<void> {
    const tags = this.ctx.getTags(ws);
    if (tags.includes("device")) {
      const online = this.ctx.getWebSockets("device").some((other) => other !== ws && other.readyState === WebSocket.OPEN);
      if (!online) this.usage.disconnect(Date.now());
      this.broadcastToClients({
        type: "state",
        ...this.snapshot(online),
      });
    } else if (tags.includes("client")) {
      this.notifyClientCount();
    }
  }
}

type RoomDeviceRow = {
  [key: string]: SqlStorageValue;
  device_id: string;
  name: string;
  client_token: string;
  added_at: number;
};

export class RoomDO extends DurableObject<Env> {
  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    ctx.blockConcurrencyWhile(async () => {
      this.ctx.storage.sql.exec(`
        CREATE TABLE IF NOT EXISTS room_meta (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS room_devices (
          device_id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          client_token TEXT NOT NULL,
          added_at INTEGER NOT NULL
        );
      `);
    });
  }

  private getMeta(key: string): string {
    const rows = this.ctx.storage.sql
      .exec<{ value: string }>("SELECT value FROM room_meta WHERE key = ?", key)
      .toArray();
    return rows[0]?.value || "";
  }

  private setMeta(key: string, value: string): void {
    this.ctx.storage.sql.exec("INSERT OR REPLACE INTO room_meta (key, value) VALUES (?, ?)", key, value);
  }

  private listDevices() {
    return this.ctx.storage.sql
      .exec<RoomDeviceRow>("SELECT device_id, name, client_token, added_at FROM room_devices ORDER BY added_at ASC")
      .toArray()
      .map((row) => ({
        deviceId: row.device_id,
        name: row.name,
        clientToken: row.client_token,
        addedAt: row.added_at,
      }));
  }

  async initRoom(roomId: string, roomToken: string, name: string): Promise<{ roomId: string; name: string }> {
    const cleanName = sanitizeDeviceName(name) || "내 작업실";
    this.setMeta("room_id", roomId);
    this.setMeta("room_token", roomToken);
    this.setMeta("name", cleanName);
    return { roomId, name: cleanName };
  }

  async fetch(request: Request): Promise<Response> {
    const storedToken = this.getMeta("room_token");
    if (!storedToken) {
      return Response.json({ error: "room_not_found" }, { status: 404 });
    }
    const auth = request.headers.get("Authorization") || "";
    const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
    if (!token || token !== storedToken) {
      return Response.json({ error: "unauthorized" }, { status: 401 });
    }

    const url = new URL(request.url);
    const roomId = this.getMeta("room_id");
    const roomName = this.getMeta("name") || "내 작업실";

    if (url.pathname === "/" && request.method === "GET") {
      return Response.json(
        { roomId, name: roomName, devices: this.listDevices() },
        { headers: { "Cache-Control": "no-store" } },
      );
    }

    if (url.pathname === "/" && request.method === "PATCH") {
      const body = (await request.json().catch(() => ({}))) as { name?: string };
      const nextName = sanitizeDeviceName(body.name);
      if (!nextName) return Response.json({ error: "invalid_name" }, { status: 400 });
      this.setMeta("name", nextName);
      return Response.json({ roomId, name: nextName });
    }

    if (url.pathname === "/devices" && request.method === "POST") {
      const body = (await request.json().catch(() => ({}))) as {
        deviceId?: string;
        clientToken?: string;
        name?: string;
      };
      const deviceId = typeof body.deviceId === "string" ? body.deviceId.trim() : "";
      const clientToken = typeof body.clientToken === "string" ? body.clientToken.trim() : "";
      if (!deviceId || !clientToken) {
        return Response.json({ error: "missing_device_fields" }, { status: 400 });
      }
      const existing = this.ctx.storage.sql
        .exec<{ name: string; added_at: number }>(
          "SELECT name, added_at FROM room_devices WHERE device_id = ?",
          deviceId,
        )
        .toArray();
      const countRows = this.ctx.storage.sql.exec<{ cnt: number }>("SELECT COUNT(*) AS cnt FROM room_devices").toArray();
      const fallbackName = Number(countRows[0]?.cnt ?? 0) === 0 ? "집 우분투" : `PC · ${deviceId.slice(-4)}`;
      const name = sanitizeDeviceName(body.name) || existing[0]?.name || fallbackName;
      const addedAt = existing[0]?.added_at || Date.now();
      this.ctx.storage.sql.exec(
        "INSERT OR REPLACE INTO room_devices (device_id, name, client_token, added_at) VALUES (?, ?, ?, ?)",
        deviceId,
        name,
        clientToken,
        addedAt,
      );
      return Response.json({ ok: true, devices: this.listDevices() });
    }

    const deviceMatch = url.pathname.match(/^\/devices\/([^/]+)$/);
    if (deviceMatch) {
      const deviceId = decodeURIComponent(deviceMatch[1]);
      if (request.method === "PATCH") {
        const body = (await request.json().catch(() => ({}))) as { name?: string };
        const nextName = sanitizeDeviceName(body.name);
        if (!nextName) return Response.json({ error: "invalid_name" }, { status: 400 });
        this.ctx.storage.sql.exec("UPDATE room_devices SET name = ? WHERE device_id = ?", nextName, deviceId);
        return Response.json({ ok: true, devices: this.listDevices() });
      }
      if (request.method === "DELETE") {
        const rows = this.ctx.storage.sql
          .exec<{ client_token: string }>("SELECT client_token FROM room_devices WHERE device_id = ?", deviceId)
          .toArray();
        this.ctx.storage.sql.exec("DELETE FROM room_devices WHERE device_id = ?", deviceId);
        if (rows[0]?.client_token) {
          try {
            const relay = this.env.DEVICE_RELAY.getByName(deviceId);
            await relay.revokeClientToken(rows[0].client_token);
          } catch {
            // best-effort token revocation
          }
        }
        return Response.json({ ok: true, devices: this.listDevices() });
      }
    }

    return new Response("Not found", { status: 404 });
  }
}

function htmlResponse(html: string): Response {
  return new Response(html, {
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
      ...SECURITY_HEADERS,
    },
  });
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);

    if (url.pathname === "/" || url.pathname === "/pair" || /^\/room\/[A-Za-z0-9_-]+$/.test(url.pathname)) {
      return htmlResponse(PWA_HTML);
    }
    if (url.pathname === "/manifest.json") {
      return new Response(PWA_MANIFEST, { headers: { "Content-Type": "application/manifest+json" } });
    }
    if (url.pathname === "/icon.svg") {
      return new Response(PWA_ICON_SVG, { headers: { "Content-Type": "image/svg+xml" } });
    }
    if (url.pathname === "/install.sh") {
      const script = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        `export AWAY_MODE_RELAY_URL="\${AWAY_MODE_RELAY_URL:-${url.origin}}"`,
        `export AWAY_MODE_RELEASE_BASE_URL="\${AWAY_MODE_RELEASE_BASE_URL:-${url.origin}/releases/latest}"`,
        'curl -fsSL "https://raw.githubusercontent.com/acee90/away-mode/main/scripts/install.sh" | bash -s -- "$@"',
        "",
      ].join("\n");
      return new Response(script, { headers: { "Content-Type": "text/plain; charset=utf-8" } });
    }
    if (url.pathname === "/uninstall.sh") {
      const script = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        'curl -fsSL "https://raw.githubusercontent.com/acee90/away-mode/main/scripts/uninstall.sh" | bash -s -- "$@"',
        "",
      ].join("\n");
      return new Response(script, { headers: { "Content-Type": "text/plain; charset=utf-8" } });
    }
    if (url.pathname === "/install.ps1") {
      const script = [
        `$env:AWAY_MODE_RELAY_URL = "${url.origin}"`,
        `$env:AWAY_MODE_RELEASE_BASE_URL = "${url.origin}/releases/latest"`,
        'irm "https://raw.githubusercontent.com/acee90/away-mode/main/scripts/install.ps1" | iex',
        "",
      ].join("\n");
      return new Response(script, { headers: { "Content-Type": "text/plain; charset=utf-8" } });
    }
    if (url.pathname === "/uninstall.ps1") {
      const script = [
        'irm "https://raw.githubusercontent.com/acee90/away-mode/main/scripts/uninstall.ps1" | iex',
        "",
      ].join("\n");
      return new Response(script, { headers: { "Content-Type": "text/plain; charset=utf-8" } });
    }
    if (url.pathname.startsWith("/releases/") && (request.method === "GET" || request.method === "HEAD")) {
      const rel = parseReleasePath(url.pathname);
      if (!rel || !env.RELEASES_BUCKET) {
        return new Response("Not found", { status: 404, headers: SECURITY_HEADERS });
      }
      const obj =
        request.method === "HEAD"
          ? await env.RELEASES_BUCKET.head(rel.key)
          : await env.RELEASES_BUCKET.get(rel.key);
      if (!obj) {
        return new Response("Not found", { status: 404, headers: SECURITY_HEADERS });
      }
      const headers = new Headers();
      headers.set(
        "Content-Type",
        rel.filename.endsWith(".txt") ? "text/plain; charset=utf-8" : "application/octet-stream"
      );
      headers.set(
        "Cache-Control",
        rel.isLatest ? "public, max-age=60" : "public, max-age=31536000, immutable"
      );
      headers.set("Content-Length", String(obj.size));
      headers.set("X-Content-Type-Options", "nosniff");
      if (obj.httpEtag) {
        headers.set("ETag", obj.httpEtag);
      }
      if (!rel.filename.endsWith(".txt")) {
        headers.set("Content-Disposition", `attachment; filename="${rel.filename}"`);
      }
      if (request.method === "HEAD") {
        return new Response(null, { status: 200, headers });
      }
      return new Response((obj as R2ObjectBody).body, { status: 200, headers });
    }

    if (url.pathname === "/api/pair/init" && request.method === "POST") {
      const body = (await request.json().catch(() => ({}))) as {
        device_id?: string;
        device_secret?: string;
        device_name?: string;
      };
      if (!body.device_id || !body.device_secret) {
        return Response.json({ error: "missing_device_credentials" }, { status: 400 });
      }
      try {
        const registry = env.PAIRING_REGISTRY.getByName("global");
        const res = await registry.registerCode(body.device_id, body.device_secret, body.device_name || "");
        return Response.json({
          code: res.code,
          pair_token: res.pairToken,
          expires_at: res.expiresAt,
          pair_url: `${url.origin}/pair#${res.pairToken}`,
        });
      } catch (err) {
        return Response.json({ error: String(err) }, { status: 403 });
      }
    }

    if (url.pathname === "/api/pair/claim" && request.method === "POST") {
      const body = (await request.json().catch(() => ({}))) as { code?: string; token?: string };
      const ip = request.headers.get("CF-Connecting-IP") || "unknown";
      const registry = env.PAIRING_REGISTRY.getByName("global");
      const claimed = await registry.claim({ code: body.code, token: body.token, ip });
      if (!claimed.ok) {
        if (claimed.rateLimited) {
          return Response.json(
            { error: "시도 횟수가 너무 많습니다. 5분 뒤 다시 시도하세요." },
            { status: 429 },
          );
        }
        return Response.json({ error: "유효하지 않거나 만료된 페어링 코드입니다." }, { status: 404 });
      }
      return Response.json({
        deviceId: claimed.deviceId,
        clientToken: claimed.clientToken,
        ...(claimed.deviceName ? { deviceName: claimed.deviceName } : {}),
      });
    }

    if (url.pathname === "/api/rooms" && request.method === "POST") {
      const body = (await request.json().catch(() => ({}))) as { name?: string };
      const roomId = randomHex(16);
      const roomToken = randomBase64Url(32);
      const stub = env.ROOM_STORE.getByName(roomId);
      const init = await stub.initRoom(roomId, roomToken, body.name || "내 작업실");
      return Response.json({ roomId: init.roomId, roomToken, name: init.name, devices: [] }, { status: 201 });
    }

    const roomMatch = url.pathname.match(/^\/api\/rooms\/([A-Za-z0-9_-]+)(\/.*)?$/);
    if (roomMatch) {
      const roomId = roomMatch[1];
      const subPath = roomMatch[2] || "/";
      const stub = env.ROOM_STORE.getByName(roomId);
      const fwdUrl = new URL(request.url);
      fwdUrl.pathname = subPath;
      return stub.fetch(new Request(fwdUrl.toString(), request));
    }

    if (url.pathname === "/ws/device" || url.pathname === "/ws/client") {
      const deviceId = url.searchParams.get("device_id") || "";
      if (!deviceId) return new Response("Missing device_id", { status: 400 });
      const stub = env.DEVICE_RELAY.getByName(deviceId);
      return stub.fetch(request);
    }

    const devicePath = url.pathname.match(/^\/api\/device\/([^/]+)\/(command|status|revoke)$/);
    if (devicePath) {
      const endpoint = devicePath[2];
      const expectedMethod = endpoint === "status" ? "GET" : "POST";
      if (request.method === expectedMethod) {
        const stub = env.DEVICE_RELAY.getByName(decodeURIComponent(devicePath[1]));
        const fwdUrl = new URL(request.url);
        fwdUrl.pathname = "/api/" + endpoint;
        return stub.fetch(new Request(fwdUrl.toString(), request));
      }
    }

    return new Response("Not found", { status: 404 });
  },
};
