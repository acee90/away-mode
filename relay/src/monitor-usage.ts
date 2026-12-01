// Stored in the device's own Durable Object. Keep enough UTC history for seven local days.
const retentionMs = 8 * 24 * 60 * 60 * 1000;
type Period = { start_ms: number; end_ms: number | null; seen_ms: number };

export class MonitorUsageStore {
  constructor(private readonly sql: SqlStorage) {}

  initialize(): void {
    this.sql.exec(`CREATE TABLE IF NOT EXISTS monitor_off_periods (
      start_ms INTEGER PRIMARY KEY, end_ms INTEGER, seen_ms INTEGER NOT NULL
    )`);
    this.sql.exec("CREATE INDEX IF NOT EXISTS monitor_off_end ON monitor_off_periods(end_ms)");
  }

  report(mode: string, changedAt: string, now: number): void {
    if (mode !== "REMOTE" && mode !== "NORMAL") return;
    const parsed = Date.parse(changedAt);
    const stamp = Number.isFinite(parsed) && parsed >= 0 && parsed <= now ? parsed : undefined;
    const active = this.sql.exec<Period>("SELECT * FROM monitor_off_periods WHERE end_ms IS NULL LIMIT 1").toArray()[0];
    const since = mode === "REMOTE" ? stamp ?? now : now;
    this.sql.exec("INSERT OR IGNORE INTO device_meta (key, value) VALUES ('usage_since', ?)", String(since));
    this.sql.exec("DELETE FROM monitor_off_periods WHERE end_ms < ?", now - retentionMs);

    if (mode === "NORMAL") {
      if (active) this.disconnect(stamp ?? now);
      return;
    }

    const start = stamp ?? active?.start_ms ?? now;
    if (active && active.start_ms !== start) {
      // A different OFF transition means at least one switch was missed in between.
      this.disconnect(active.seen_ms);
    }
    // A reconnect reporting the same transition confirms that the same session continued.
    this.sql.exec(`INSERT INTO monitor_off_periods (start_ms, end_ms, seen_ms) VALUES (?, NULL, ?)
      ON CONFLICT(start_ms) DO UPDATE SET end_ms = NULL, seen_ms = excluded.seen_ms`, start, now);
  }

  disconnect(now: number): void {
    this.sql.exec("UPDATE monitor_off_periods SET end_ms = MAX(start_ms, ?) WHERE end_ms IS NULL", now);
  }

  beginConnection(replacesLiveSocket: boolean, now: number): void {
    if (replacesLiveSocket) this.disconnect(now);
    else this.sql.exec("UPDATE monitor_off_periods SET end_ms = seen_ms WHERE end_ms IS NULL");
  }

  snapshot(online: boolean, now: number) {
    const metadata = this.sql.exec<{ value: string }>("SELECT value FROM device_meta WHERE key = 'usage_since'").toArray()[0];
    if (!metadata) return undefined;
    const since = Math.max(Number(metadata.value), now - retentionMs);
    const periods: [number, number][] = [];
    let activeSince: number | null = null;
    for (const row of this.sql.exec<Period>(
      "SELECT * FROM monitor_off_periods WHERE end_ms IS NULL OR end_ms > ? ORDER BY start_ms", since
    )) {
      const start = Math.max(since, row.start_ms);
      if (row.end_ms === null && online) {
        activeSince = start;
      } else {
        const end = Math.min(now, row.end_ms ?? row.seen_ms);
        if (end > start) periods.push([start, end]);
      }
    }
    return { since, asOf: now, periods, activeSince };
  }
}
