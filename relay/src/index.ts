import { DurableObject } from "cloudflare:workers";
import { PWA_HTML, PWA_ICON_SVG, PWA_MANIFEST } from "./pwa";
import { MonitorUsageStore } from "./monitor-usage";

export interface Env {
  DEVICE_RELAY: DurableObjectNamespace<DeviceRelayDO>;
  PAIRING_REGISTRY: DurableObjectNamespace<PairingRegistryDO>;
}

interface DeviceState {
  mode: string;
  state: string;
  lastReason: string;
  lastChangedAt: string;
}

function generatePairingCode(): string {
  const digits = new Uint32Array(1);
  crypto.getRandomValues(digits);
  const num = (digits[0] % 900000) + 100000;
  const s = String(num);
  return `${s.slice(0, 3)}-${s.slice(3)}`;
}

function normalizeCode(raw: string): string {
  const digits = raw.replace(/[^0-9]/g, "");
  if (digits.length !== 6) return "";
  return `${digits.slice(0, 3)}-${digits.slice(3)}`;
}

export class PairingRegistryDO extends DurableObject<Env> {
  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    ctx.blockConcurrencyWhile(async () => {
      this.ctx.storage.sql.exec(`
        CREATE TABLE IF NOT EXISTS pairing_codes (
          code TEXT PRIMARY KEY,
          device_id TEXT NOT NULL,
          device_secret TEXT NOT NULL,
          expires_at INTEGER NOT NULL
        )
      `);
    });
  }

  async registerCode(deviceId: string, deviceSecret: string): Promise<{ code: string; expiresAt: number }> {
    const now = Date.now();
    this.ctx.storage.sql.exec("DELETE FROM pairing_codes WHERE expires_at < ?", now);

    // Ensure device secret is registered on DeviceRelayDO
    const relay = this.env.DEVICE_RELAY.getByName(deviceId);
    const ok = await relay.verifyOrRegisterDevice(deviceSecret);
    if (!ok) {
      throw new Error("Invalid device secret");
    }

    const code = generatePairingCode();
    const expiresAt = now + 5 * 60 * 1000;
    this.ctx.storage.sql.exec(
      "INSERT OR REPLACE INTO pairing_codes (code, device_id, device_secret, expires_at) VALUES (?, ?, ?, ?)",
      code,
      deviceId,
      deviceSecret,
      expiresAt,
    );
    return { code, expiresAt };
  }

  async claimCode(rawCode: string): Promise<{ deviceId: string; clientToken: string } | null> {
    const code = normalizeCode(rawCode);
    if (!code) return null;
    const now = Date.now();
    const rows = this.ctx.storage.sql
      .exec<{ device_id: string; expires_at: number }>(
        "SELECT device_id, expires_at FROM pairing_codes WHERE code = ?",
        code,
      )
      .toArray();
    if (rows.length === 0) return null;

    const row = rows[0];
    this.ctx.storage.sql.exec("DELETE FROM pairing_codes WHERE code = ?", code);
    if (row.expires_at < now) return null;

    const clientToken = crypto.randomUUID() + "-" + crypto.randomUUID().replace(/-/g, "");
    const relay = this.env.DEVICE_RELAY.getByName(row.device_id);
    await relay.addClientToken(clientToken);
    return { deviceId: row.device_id, clientToken };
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

  async addClientToken(token: string): Promise<void> {
    this.ctx.storage.sql.exec(
      "INSERT OR REPLACE INTO client_tokens (token, created_at) VALUES (?, ?)",
      token,
      Date.now(),
    );
  }

  private isClientTokenValid(token: string): boolean {
    if (!token) return false;
    const rows = this.ctx.storage.sql
      .exec<{ token: string }>("SELECT token FROM client_tokens WHERE token = ?", token)
      .toArray();
    return rows.length > 0;
  }

  private isDeviceOnline(): boolean {
    return this.ctx.getWebSockets("device").some(ws => ws.readyState === WebSocket.OPEN);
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

  private forwardCommandToDevice(action: string): boolean {
    const devices = this.ctx.getWebSockets("device");
    const msg = JSON.stringify({ type: "command", action });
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
      const pair = new WebSocketPair();
      this.ctx.acceptWebSocket(pair[1], ["client"]);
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
    if (readStatus || (url.pathname === "/api/command" && request.method === "POST")) {
      const auth = request.headers.get("Authorization") || "";
      const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
      if (!this.isClientTokenValid(token)) {
        return Response.json({ error: "unauthorized" }, { status: 401 });
      }
      if (readStatus) {
        return Response.json(this.snapshot(), {
          headers: { "Cache-Control": "no-store" },
        });
      }
      const body = (await request.json().catch(() => ({}))) as { action?: string };
      const action = (body.action || "").toLowerCase();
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
        this.lastState = {
          mode: String(data.mode || "NORMAL"),
          state: String(data.state || "off"),
          lastReason: String(data.last_reason || data.reason || "sync"),
          lastChangedAt: changedAt || new Date().toISOString(),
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
        if (["on", "off", "toggle", "status"].includes(action)) {
          this.forwardCommandToDevice(action);
        }
      }
    }
  }

  async webSocketClose(ws: WebSocket): Promise<void> {
    const tags = this.ctx.getTags(ws);
    if (tags.includes("device")) {
      const online = this.ctx.getWebSockets("device").some(other => other !== ws && other.readyState === WebSocket.OPEN);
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

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);

    if (url.pathname === "/") {
      return new Response(PWA_HTML, { headers: { "Content-Type": "text/html; charset=utf-8" } });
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
        'curl -fsSL "https://raw.githubusercontent.com/acee90/away-mode/main/scripts/install.sh" | bash',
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

    if (url.pathname === "/api/pair/init" && request.method === "POST") {
      const body = (await request.json().catch(() => ({}))) as {
        device_id?: string;
        device_secret?: string;
      };
      if (!body.device_id || !body.device_secret) {
        return Response.json({ error: "missing_device_credentials" }, { status: 400 });
      }
      try {
        const registry = env.PAIRING_REGISTRY.getByName("global");
        const res = await registry.registerCode(body.device_id, body.device_secret);
        return Response.json({
          code: res.code,
          expires_at: res.expiresAt,
          pair_url: `${url.origin}/`,
        });
      } catch (err) {
        return Response.json({ error: String(err) }, { status: 403 });
      }
    }

    if (url.pathname === "/api/pair/claim" && request.method === "POST") {
      const body = (await request.json().catch(() => ({}))) as { code?: string };
      const registry = env.PAIRING_REGISTRY.getByName("global");
      const claimed = await registry.claimCode(body.code || "");
      if (!claimed) {
        return Response.json({ error: "유효하지 않거나 만료된 페어링 코드입니다." }, { status: 404 });
      }
      return Response.json(claimed);
    }

    if (url.pathname === "/ws/device" || url.pathname === "/ws/client") {
      const deviceId = url.searchParams.get("device_id") || "";
      if (!deviceId) return new Response("Missing device_id", { status: 400 });
      const stub = env.DEVICE_RELAY.getByName(deviceId);
      return stub.fetch(request);
    }

    const devicePath = url.pathname.match(/^\/api\/device\/([^/]+)\/(command|status)$/);
    if (devicePath && request.method === (devicePath[2] === "status" ? "GET" : "POST")) {
      const stub = env.DEVICE_RELAY.getByName(decodeURIComponent(devicePath[1]));
      const fwdUrl = new URL(request.url);
      fwdUrl.pathname = "/api/" + devicePath[2];
      return stub.fetch(new Request(fwdUrl.toString(), request));
    }

    return new Response("Not found", { status: 404 });
  },
};
