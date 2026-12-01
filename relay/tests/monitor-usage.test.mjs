import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import { MonitorUsageStore } from "../src/monitor-usage.ts";

function usageStore() {
  const db = new DatabaseSync(":memory:");
  const sql = { exec(query, ...args) {
    const rows = db.prepare(query).all(...args);
    return Object.assign(rows, { toArray: () => rows });
  } };
  sql.exec("CREATE TABLE device_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)");
  const usage = new MonitorUsageStore(sql);
  usage.initialize();
  return usage;
}

test("OFF intervals survive reconnects, close once, and expire after the retention window", () => {
  const usage = usageStore();
  const stamp = n => new Date(n).toISOString();
  assert.equal(usage.snapshot(false, 1000), undefined);
  usage.report("REMOTE", stamp(1000), 2000);
  usage.report("REMOTE", stamp(1000), 3000);
  assert.equal(usage.snapshot(true, 3200).activeSince, 1000);
  usage.disconnect(4000);
  assert.deepEqual(usage.snapshot(false, 6000).periods, [[1000, 4000]]);
  usage.report("REMOTE", stamp(1000), 7000);
  usage.report("NORMAL", stamp(8000), 8500);
  usage.report("NORMAL", stamp(8000), 9000);
  assert.deepEqual(usage.snapshot(true, 9000).periods, [[1000, 8000]]);
  assert.equal(usage.snapshot(true, 9000).activeSince, null);
  assert.deepEqual(usage.snapshot(false, 9 * 86400000).periods, []);
});

test("a different OFF transition or clock error does not bridge an unobserved gap", () => {
  const usage = usageStore();
  usage.report("REMOTE", new Date(1000).toISOString(), 1500);
  usage.report("REMOTE", new Date(4000).toISOString(), 4600);
  assert.deepEqual(usage.snapshot(true, 4600).periods, [[1000, 1500]]);
  assert.equal(usage.snapshot(true, 4600).activeSince, 4000);
  usage.disconnect(5000);
  usage.report("REMOTE", "invalid", 8000);
  usage.report("REMOTE", "invalid", 8500);
  assert.equal(usage.snapshot(true, 8500).activeSince, 8000);
  usage.beginConnection(false, 15000);
  usage.report("NORMAL", new Date(14000).toISOString(), 15000);
  assert.deepEqual(usage.snapshot(true, 15000).periods.at(-1), [8000, 8500]);
});
