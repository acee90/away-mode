use crate::config::{default_power_db_path, PowerConfig};
#[cfg(test)]
use crate::fan::FanInfo;
use crate::fan::FanManager;
use anyhow::{anyhow, Result};
use async_trait::async_trait;
use chrono::{DateTime, Duration as ChronoDuration, Local};
use rusqlite::{params, Connection};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tokio::sync::watch;
use tracing::{debug, info};

pub const VALID_POWER_PROFILES: [&str; 5] = ["adaptive", "power-saver", "balanced", "performance", "none"];
const CPU_TEMP_DRIVERS: [&str; 4] = ["k10temp", "coretemp", "zenpower", "cpu_thermal"];
const GPU_DRIVERS: [&str; 3] = ["amdgpu", "radeon", "nouveau"];

pub fn read_cpu_times(proc_stat: &Path) -> Option<(u64, u64)> {
    let text = fs::read_to_string(proc_stat).ok()?;
    let line = text.lines().next()?;
    let mut parts = line.split_whitespace();
    if parts.next()? != "cpu" {
        return None;
    }
    let vals: Vec<u64> = parts.filter_map(|s| s.parse::<u64>().ok()).collect();
    if vals.len() < 4 {
        return None;
    }
    let idle = vals[3] + vals.get(4).copied().unwrap_or(0);
    let total: u64 = vals.iter().sum();
    Some((idle, total))
}

pub fn compute_cpu_percent(prev: (u64, u64), curr: (u64, u64)) -> f64 {
    let delta_total = curr.1.saturating_sub(prev.1);
    if delta_total == 0 {
        return 0.0;
    }
    let delta_idle = curr.0.saturating_sub(prev.0);
    let busy = delta_total.saturating_sub(delta_idle);
    let pct = (busy as f64 / delta_total as f64) * 100.0;
    (pct.min(100.0) * 10.0).round() / 10.0
}

pub fn read_mem_used_percent(meminfo: &Path) -> Option<f64> {
    let text = fs::read_to_string(meminfo).ok()?;
    let mut total_kb: u64 = 0;
    let mut avail_kb: u64 = 0;
    for line in text.lines() {
        if let Some(rest) = line.strip_prefix("MemTotal:") {
            total_kb = rest.split_whitespace().next()?.parse().ok()?;
        } else if let Some(rest) = line.strip_prefix("MemAvailable:") {
            avail_kb = rest.split_whitespace().next()?.parse().ok()?;
        }
    }
    if total_kb == 0 {
        return None;
    }
    let used = total_kb.saturating_sub(avail_kb);
    Some(((used as f64 / total_kb as f64) * 1000.0).round() / 10.0)
}

fn read_int_file(path: &Path) -> Option<i64> {
    fs::read_to_string(path).ok()?.trim().parse::<i64>().ok()
}

pub fn read_hwmon_telemetry(hwmon_root: &Path) -> HashMap<String, f64> {
    let mut out = HashMap::new();
    let Ok(entries) = fs::read_dir(hwmon_root) else {
        return out;
    };
    let mut dirs: Vec<PathBuf> = entries.filter_map(|e| e.ok().map(|e| e.path())).collect();
    dirs.sort();

    let mut fallback_cpu_temp: Option<f64> = None;
    for dir in dirs {
        let Ok(name_raw) = fs::read_to_string(dir.join("name")) else {
            continue;
        };
        let driver = name_raw.trim().to_lowercase();
        if CPU_TEMP_DRIVERS.contains(&driver.as_str()) && !out.contains_key("cpu_temp_c") {
            if let Some(raw) = read_int_file(&dir.join("temp1_input")) {
                out.insert("cpu_temp_c".into(), (raw as f64 / 100.0).round() / 10.0);
            }
        } else if driver == "acpitz" && fallback_cpu_temp.is_none() {
            if let Some(raw) = read_int_file(&dir.join("temp1_input")) {
                fallback_cpu_temp = Some((raw as f64 / 100.0).round() / 10.0);
            }
        } else if GPU_DRIVERS.contains(&driver.as_str()) {
            if !out.contains_key("gpu_temp_c") {
                if let Some(raw) = read_int_file(&dir.join("temp1_input")) {
                    out.insert("gpu_temp_c".into(), (raw as f64 / 100.0).round() / 10.0);
                }
            }
            if !out.contains_key("gpu_power_w") {
                let raw_p = read_int_file(&dir.join("power1_average"))
                    .or_else(|| read_int_file(&dir.join("power1_input")));
                if let Some(p) = raw_p {
                    out.insert("gpu_power_w".into(), (p as f64 / 100_000.0).round() / 10.0);
                }
            }
        }
    }
    if !out.contains_key("cpu_temp_c") {
        if let Some(t) = fallback_cpu_temp {
            out.insert("cpu_temp_c".into(), t);
        }
    }
    out
}

pub fn read_cpu_rapl_uj(rapl_root: &Path) -> Option<(u64, u64)> {
    let candidates = [
        rapl_root.join("intel-rapl:0"),
        rapl_root.join("intel-rapl").join("intel-rapl:0"),
    ];
    let pkg = candidates.into_iter().find(|p| p.join("energy_uj").exists())?;
    let energy_uj = fs::read_to_string(pkg.join("energy_uj"))
        .ok()?
        .trim()
        .parse::<u64>()
        .ok()?;
    let max_range = fs::read_to_string(pkg.join("max_energy_range_uj"))
        .ok()
        .and_then(|s| s.trim().parse::<u64>().ok())
        .unwrap_or(0);
    Some((energy_uj, max_range))
}

pub fn is_rapl_readable(rapl_root: &Path) -> bool {
    read_cpu_rapl_uj(rapl_root).is_some()
}

pub fn compute_rapl_watts(prev_uj: u64, curr_uj: u64, dt_sec: f64, max_range_uj: u64) -> Option<f64> {
    if dt_sec <= 0.0 {
        return None;
    }
    let delta = if curr_uj >= prev_uj {
        curr_uj - prev_uj
    } else if max_range_uj > 0 && max_range_uj >= prev_uj {
        (max_range_uj - prev_uj) + curr_uj
    } else {
        return None;
    };
    let watts = delta as f64 / (dt_sec * 1_000_000.0);
    Some((watts.max(0.0) * 10.0).round() / 10.0)
}

pub struct AdaptiveProfileController {
    idle_profile: String,
    boost_profile: String,
    high_percent: f64,
    low_percent: f64,
    boost_hold_sec: f64,
    cooldown_sec: f64,
    pub current_profile: String,
    high_since: Option<f64>,
    low_since: Option<f64>,
}

impl AdaptiveProfileController {
    pub fn new(
        idle_profile: &str,
        boost_profile: &str,
        high_percent: f64,
        low_percent: f64,
        boost_hold_sec: f64,
        cooldown_sec: f64,
    ) -> Self {
        Self {
            idle_profile: idle_profile.to_string(),
            boost_profile: boost_profile.to_string(),
            high_percent,
            low_percent,
            boost_hold_sec: boost_hold_sec.max(0.0),
            cooldown_sec: cooldown_sec.max(0.0),
            current_profile: idle_profile.to_string(),
            high_since: None,
            low_since: None,
        }
    }

    pub fn update(&mut self, cpu_percent: f64, now: f64) -> Option<String> {
        if self.idle_profile == self.boost_profile {
            return None;
        }
        if self.current_profile == self.idle_profile {
            if cpu_percent >= self.high_percent {
                let start = *self.high_since.get_or_insert(now);
                if (now - start) >= self.boost_hold_sec {
                    self.current_profile = self.boost_profile.clone();
                    self.high_since = None;
                    self.low_since = None;
                    return Some(self.current_profile.clone());
                }
            } else {
                self.high_since = None;
            }
        } else if cpu_percent <= self.low_percent {
            let start = *self.low_since.get_or_insert(now);
            if (now - start) >= self.cooldown_sec {
                self.current_profile = self.idle_profile.clone();
                self.low_since = None;
                self.high_since = None;
                return Some(self.current_profile.clone());
            }
        } else {
            self.low_since = None;
        }
        None
    }
}

#[derive(Default, Clone, Copy)]
struct Bucket {
    normal_ws: f64,
    normal_sec: f64,
    remote_ws: f64,
    remote_sec: f64,
    saved_wh: f64,
}

struct HistoryInner {
    conn: Connection,
    closed: bool,
    last_flush: Instant,
    last_prune: Option<Instant>,
    normal_samples: u64,
    remote_samples: u64,
    pending_daily: HashMap<String, Bucket>,
    pending_hourly: HashMap<String, Bucket>,
}

pub struct PowerHistoryStore {
    monitor_watts: f64,
    won_per_kwh: f64,
    flush_interval_sec: f64,
    inner: Mutex<HistoryInner>,
}

impl PowerHistoryStore {
    pub fn new(db_path: Option<&Path>, monitor_watts: f64, won_per_kwh: f64, flush_interval_sec: f64) -> Result<Self> {
        let conn = match db_path {
            Some(p) if p != Path::new(":memory:") => {
                if let Some(parent) = p.parent() {
                    fs::create_dir_all(parent)?;
                }
                Connection::open(p)?
            }
            _ => Connection::open_in_memory()?,
        };
        conn.execute_batch(
            "
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            CREATE TABLE IF NOT EXISTS daily_power_stats (
                day TEXT PRIMARY KEY,
                normal_ws REAL NOT NULL DEFAULT 0,
                normal_sec REAL NOT NULL DEFAULT 0,
                remote_ws REAL NOT NULL DEFAULT 0,
                remote_sec REAL NOT NULL DEFAULT 0,
                saved_wh REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS hourly_power_stats (
                hour TEXT PRIMARY KEY,
                normal_ws REAL NOT NULL DEFAULT 0,
                normal_sec REAL NOT NULL DEFAULT 0,
                remote_ws REAL NOT NULL DEFAULT 0,
                remote_sec REAL NOT NULL DEFAULT 0,
                saved_wh REAL NOT NULL DEFAULT 0
            );
            ",
        )?;
        Ok(Self {
            monitor_watts,
            won_per_kwh,
            flush_interval_sec: flush_interval_sec.max(0.0),
            inner: Mutex::new(HistoryInner {
                conn,
                closed: false,
                last_flush: Instant::now(),
                last_prune: None,
                normal_samples: 0,
                remote_samples: 0,
                pending_daily: HashMap::new(),
                pending_hourly: HashMap::new(),
            }),
        })
    }

    fn get_normal_baseline_locked(inner: &HistoryInner, today_key: &str) -> Option<f64> {
        let mut n_ws = 0.0;
        let mut n_sec = 0.0;
        if let Some(b) = inner.pending_daily.get(today_key) {
            n_ws += b.normal_ws;
            n_sec += b.normal_sec;
        }
        if let Ok((db_ws, db_sec)) = inner.conn.query_row(
            "SELECT normal_ws, normal_sec FROM daily_power_stats WHERE day = ?1",
            params![today_key],
            |row| Ok((row.get::<_, f64>(0)?, row.get::<_, f64>(1)?)),
        ) {
            n_ws += db_ws;
            n_sec += db_sec;
        }
        if n_sec > 0.0 {
            return Some(n_ws / n_sec);
        }
        if let Ok((sum_ws, sum_sec)) = inner.conn.query_row(
            "SELECT COALESCE(SUM(normal_ws), 0), COALESCE(SUM(normal_sec), 0) FROM daily_power_stats WHERE normal_sec > 0",
            [],
            |row| Ok((row.get::<_, f64>(0)?, row.get::<_, f64>(1)?)),
        ) {
            if sum_sec > 0.0 {
                return Some(sum_ws / sum_sec);
            }
        }
        None
    }

    pub fn record(&self, mode: &str, pc_watts: f64, dt_sec: f64, now_dt: Option<DateTime<Local>>) {
        if dt_sec <= 0.0 || pc_watts < 0.0 {
            return;
        }
        let dt = now_dt.unwrap_or_else(Local::now);
        let day_key = dt.format("%Y-%m-%d").to_string();
        let hour_key = dt.format("%Y-%m-%dT%H").to_string();
        let mut should_flush = false;

        {
            let mut inner = self.inner.lock().unwrap();
            if inner.closed {
                return;
            }
            if mode == "REMOTE" {
                let baseline = Self::get_normal_baseline_locked(&inner, &day_key);
                let pc_delta = baseline.map(|b| (b - pc_watts).max(0.0)).unwrap_or(0.0);
                let saved_wh = ((pc_delta + self.monitor_watts) * dt_sec) / 3600.0;
                let energy_ws = pc_watts * dt_sec;

                let d = inner.pending_daily.entry(day_key).or_default();
                d.remote_ws += energy_ws;
                d.remote_sec += dt_sec;
                d.saved_wh += saved_wh;

                let h = inner.pending_hourly.entry(hour_key).or_default();
                h.remote_ws += energy_ws;
                h.remote_sec += dt_sec;
                h.saved_wh += saved_wh;

                inner.remote_samples += 1;
            } else {
                let energy_ws = pc_watts * dt_sec;
                let d = inner.pending_daily.entry(day_key).or_default();
                d.normal_ws += energy_ws;
                d.normal_sec += dt_sec;

                let h = inner.pending_hourly.entry(hour_key).or_default();
                h.normal_ws += energy_ws;
                h.normal_sec += dt_sec;

                inner.normal_samples += 1;
            }
            if inner.last_flush.elapsed().as_secs_f64() >= self.flush_interval_sec {
                should_flush = true;
            }
        }
        if should_flush {
            self.flush(Some(dt));
        }
    }

    pub fn flush(&self, now_dt: Option<DateTime<Local>>) {
        let dt = now_dt.unwrap_or_else(Local::now);
        let mut inner = self.inner.lock().unwrap();
        if inner.closed {
            return;
        }
        let do_prune = now_dt.is_some()
            || inner
                .last_prune
                .map(|t| t.elapsed() >= Duration::from_secs(3600))
                .unwrap_or(true);
        if inner.pending_daily.is_empty() && inner.pending_hourly.is_empty() && !do_prune {
            return;
        }

        let daily_items: Vec<(String, Bucket)> = inner.pending_daily.drain().collect();
        let hourly_items: Vec<(String, Bucket)> = inner.pending_hourly.drain().collect();

        if let Ok(tx) = inner.conn.transaction() {
            for (k, b) in &daily_items {
                let _ = tx.execute(
                    "
                    INSERT INTO daily_power_stats (day, normal_ws, normal_sec, remote_ws, remote_sec, saved_wh)
                    VALUES (?1, ?2, ?3, ?4, ?5, ?6)
                    ON CONFLICT(day) DO UPDATE SET
                        normal_ws = normal_ws + excluded.normal_ws,
                        normal_sec = normal_sec + excluded.normal_sec,
                        remote_ws = remote_ws + excluded.remote_ws,
                        remote_sec = remote_sec + excluded.remote_sec,
                        saved_wh = saved_wh + excluded.saved_wh
                    ",
                    params![k, b.normal_ws, b.normal_sec, b.remote_ws, b.remote_sec, b.saved_wh],
                );
            }
            for (k, b) in &hourly_items {
                let _ = tx.execute(
                    "
                    INSERT INTO hourly_power_stats (hour, normal_ws, normal_sec, remote_ws, remote_sec, saved_wh)
                    VALUES (?1, ?2, ?3, ?4, ?5, ?6)
                    ON CONFLICT(hour) DO UPDATE SET
                        normal_ws = normal_ws + excluded.normal_ws,
                        normal_sec = normal_sec + excluded.normal_sec,
                        remote_ws = remote_ws + excluded.remote_ws,
                        remote_sec = remote_sec + excluded.remote_sec,
                        saved_wh = saved_wh + excluded.saved_wh
                    ",
                    params![k, b.normal_ws, b.normal_sec, b.remote_ws, b.remote_sec, b.saved_wh],
                );
            }
            if do_prune {
                let daily_cutoff = (dt.date_naive() - ChronoDuration::days(90)).format("%Y-%m-%d").to_string();
                let hourly_cutoff = (dt - ChronoDuration::days(7)).format("%Y-%m-%dT%H").to_string();
                let _ = tx.execute("DELETE FROM daily_power_stats WHERE day < ?1", params![daily_cutoff]);
                let _ = tx.execute("DELETE FROM hourly_power_stats WHERE hour < ?1", params![hourly_cutoff]);
            }
            let _ = tx.commit();
        }
        if do_prune {
            inner.last_prune = Some(Instant::now());
        }
        inner.last_flush = Instant::now();
    }

    fn summarize(&self, rows: &[Bucket]) -> serde_json::Map<String, Value> {
        let mut n_ws = 0.0;
        let mut n_sec = 0.0;
        let mut r_ws = 0.0;
        let mut r_sec = 0.0;
        let mut saved_wh = 0.0;
        for r in rows {
            n_ws += r.normal_ws;
            n_sec += r.normal_sec;
            r_ws += r.remote_ws;
            r_sec += r.remote_sec;
            saved_wh += r.saved_wh;
        }
        let round1 = |v: f64| (v * 10.0).round() / 10.0;
        let mut map = serde_json::Map::new();
        map.insert("saved_wh".into(), json!(round1(saved_wh)));
        map.insert("saved_won".into(), json!(round1((saved_wh / 1000.0) * self.won_per_kwh)));
        map.insert("normal_sec".into(), json!(round1(n_sec)));
        map.insert("remote_sec".into(), json!(round1(r_sec)));

        let normal_avg = if n_sec > 0.0 { Some(round1(n_ws / n_sec)) } else { None };
        let remote_avg = if r_sec > 0.0 { Some(round1(r_ws / r_sec)) } else { None };
        if let Some(n) = normal_avg {
            map.insert("normal_avg_w".into(), json!(n));
        }
        if let Some(r) = remote_avg {
            map.insert("remote_avg_w".into(), json!(r));
        }
        if let (Some(n), Some(r)) = (normal_avg, remote_avg) {
            let normal_total = n + self.monitor_watts;
            let delta_w = round1((normal_total - r).max(0.0));
            let delta_pct = if normal_total > 0.0 {
                ((delta_w / normal_total) * 100.0).round() as i64
            } else {
                0
            };
            map.insert("delta_w".into(), json!(delta_w));
            map.insert("delta_percent".into(), json!(delta_pct));
        }
        map
    }

    pub fn snapshot(&self, now_dt: Option<DateTime<Local>>) -> Value {
        let dt = now_dt.unwrap_or_else(Local::now);
        let today = dt.date_naive();
        let cutoff_90 = (today - ChronoDuration::days(89)).format("%Y-%m-%d").to_string();

        let (merged, normal_samples, remote_samples) = {
            let inner = self.inner.lock().unwrap();
            if inner.closed {
                return json!({
                    "monitor_est_w": self.monitor_watts,
                    "saved_wh": 0.0,
                    "saved_won": 0.0,
                });
            }
            let mut merged: HashMap<String, Bucket> = HashMap::new();
            if let Ok(mut stmt) = inner.conn.prepare(
                "SELECT day, normal_ws, normal_sec, remote_ws, remote_sec, saved_wh FROM daily_power_stats WHERE day >= ?1",
            ) {
                if let Ok(rows) = stmt.query_map(params![cutoff_90], |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        Bucket {
                            normal_ws: row.get(1)?,
                            normal_sec: row.get(2)?,
                            remote_ws: row.get(3)?,
                            remote_sec: row.get(4)?,
                            saved_wh: row.get(5)?,
                        },
                    ))
                }) {
                    for (k, b) in rows.flatten() {
                        merged.insert(k, b);
                    }
                }
            }
            for (k, b) in &inner.pending_daily {
                if k.as_str() < cutoff_90.as_str() {
                    continue;
                }
                let e = merged.entry(k.clone()).or_default();
                e.normal_ws += b.normal_ws;
                e.normal_sec += b.normal_sec;
                e.remote_ws += b.remote_ws;
                e.remote_sec += b.remote_sec;
                e.saved_wh += b.saved_wh;
            }
            (merged, inner.normal_samples, inner.remote_samples)
        };

        let range_rows = |days: i64| -> Vec<(String, Bucket)> {
            let mut out = Vec::with_capacity(days as usize);
            for offset in (0..days).rev() {
                let key = (today - ChronoDuration::days(offset)).format("%Y-%m-%d").to_string();
                let b = merged.get(&key).copied().unwrap_or_default();
                out.push((key, b));
            }
            out
        };

        let today_rows = range_rows(1);
        let week_rows = range_rows(7);
        let month_rows = range_rows(30);
        let quarter_rows = range_rows(90);

        let today_sum = self.summarize(&today_rows.iter().map(|r| r.1).collect::<Vec<_>>());
        let mut week_sum = self.summarize(&week_rows.iter().map(|r| r.1).collect::<Vec<_>>());
        week_sum.insert(
            "days".into(),
            Value::Array(
                week_rows
                    .iter()
                    .map(|(k, b)| json!({"day": k, "saved_wh": (b.saved_wh * 10.0).round() / 10.0, "remote_sec": (b.remote_sec * 10.0).round() / 10.0}))
                    .collect(),
            ),
        );
        let mut month_sum = self.summarize(&month_rows.iter().map(|r| r.1).collect::<Vec<_>>());
        month_sum.insert(
            "days".into(),
            Value::Array(
                month_rows
                    .iter()
                    .map(|(k, b)| json!({"day": k, "saved_wh": (b.saved_wh * 10.0).round() / 10.0, "remote_sec": (b.remote_sec * 10.0).round() / 10.0}))
                    .collect(),
            ),
        );
        let quarter_sum = self.summarize(&quarter_rows.iter().map(|r| r.1).collect::<Vec<_>>());

        let baseline = if today_sum.contains_key("normal_avg_w") && today_sum.contains_key("remote_avg_w") {
            &today_sum
        } else if week_sum.contains_key("normal_avg_w") {
            &week_sum
        } else {
            &quarter_sum
        };

        let mut out = serde_json::Map::new();
        out.insert("monitor_est_w".into(), json!((self.monitor_watts * 10.0).round() / 10.0));
        out.insert("saved_wh".into(), today_sum["saved_wh"].clone());
        out.insert("saved_won".into(), today_sum["saved_won"].clone());
        out.insert("normal_samples".into(), json!(normal_samples));
        out.insert("remote_samples".into(), json!(remote_samples));
        for key in ["normal_avg_w", "remote_avg_w", "delta_w", "delta_percent"] {
            if let Some(v) = today_sum.get(key).or_else(|| baseline.get(key)) {
                out.insert(key.into(), v.clone());
            }
        }
        out.insert(
            "history".into(),
            json!({
                "today": Value::Object(today_sum),
                "week": Value::Object(week_sum),
                "month": Value::Object(month_sum),
                "quarter": Value::Object(quarter_sum),
            }),
        );
        Value::Object(out)
    }

    pub fn close(&self) {
        self.flush(None);
        let mut inner = self.inner.lock().unwrap();
        inner.closed = true;
    }
}

#[async_trait]
pub trait PowerController: Send + Sync {
    async fn enter_remote(&self) -> Result<()>;
    async fn enter_normal(&self) -> Result<()>;
    fn set_power_profile_mode(&self, _profile_mode: &str, _is_remote: bool) -> Result<String> {
        Ok("none".into())
    }
    fn set_fan(&self, _fan_id: &str, _mode: &str, _percent: Option<u8>) -> Result<()> {
        Err(anyhow!("Fan control not supported"))
    }
    fn telemetry(&self) -> Value {
        json!({})
    }
    fn start_monitoring(&self, _get_mode: Arc<dyn Fn() -> String + Send + Sync>, _on_update: Arc<dyn Fn() + Send + Sync>) {}
    fn stop_monitoring(&self) {}
    async fn cleanup(&self) {}
}

#[derive(Default, Clone)]
struct SavedGnomePower {
    idle_delay: Option<String>,
    sleep_ac_type: Option<String>,
    sleep_battery_type: Option<String>,
    lock_enabled: Option<String>,
    idle_activation_enabled: Option<String>,
}

#[cfg(target_os = "linux")]
async fn dbus_power_profile_get() -> Option<String> {
    let conn = zbus::Connection::system().await.ok()?;
    for (dest, path, iface) in [
        ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles", "org.freedesktop.UPower.PowerProfiles"),
        ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles"),
    ] {
        if let Ok(proxy) = zbus::Proxy::new(&conn, dest, path, iface).await {
            if let Ok(val) = proxy.get_property::<String>("ActiveProfile").await {
                if !val.is_empty() {
                    return Some(val);
                }
            }
        }
    }
    None
}

#[cfg(target_os = "linux")]
async fn dbus_power_profile_set(profile: &str) -> bool {
    let Ok(conn) = zbus::Connection::system().await else {
        return false;
    };
    for (dest, path, iface) in [
        ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles", "org.freedesktop.UPower.PowerProfiles"),
        ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles"),
    ] {
        if let Ok(proxy) = zbus::Proxy::new(&conn, dest, path, iface).await {
            if proxy.set_property("ActiveProfile", profile).await.is_ok() {
                return true;
            }
        }
    }
    false
}

#[cfg(target_os = "linux")]
async fn dbus_login1_inhibit() -> Option<zbus::zvariant::OwnedFd> {
    let conn = zbus::Connection::system().await.ok()?;
    let proxy = zbus::Proxy::new(
        &conn,
        "org.freedesktop.login1",
        "/org/freedesktop/login1",
        "org.freedesktop.login1.Manager",
    )
    .await
    .ok()?;
    proxy
        .call(
            "Inhibit",
            &(
                "idle:sleep:handle-lid-switch",
                "away-mode",
                "Remote control mode active (Always On)",
                "block",
            ),
        )
        .await
        .ok()
}

#[cfg(not(target_os = "linux"))]
async fn dbus_power_profile_get() -> Option<String> {
    None
}

#[cfg(not(target_os = "linux"))]
async fn dbus_power_profile_set(_profile: &str) -> bool {
    false
}

fn gsettings_get(schema: &str, key: &str) -> Option<String> {
    let out = Command::new("gsettings").args(["get", schema, key]).output().ok()?;
    if out.status.success() {
        Some(String::from_utf8_lossy(&out.stdout).trim().to_string())
    } else {
        None
    }
}

fn gsettings_set(schema: &str, key: &str, val: &str) {
    let _ = Command::new("gsettings").args(["set", schema, key, val]).output();
}

struct PowerState {
    cfg: PowerConfig,
    saved_gnome: Option<SavedGnomePower>,
    saved_profile: Option<String>,
    last_profile: Option<String>,
    last_cpu_percent: Option<f64>,
    last_cpu_times: Option<(u64, u64)>,
    last_cpu_power_w: Option<f64>,
    last_rapl: Option<(u64, u64, Instant)>,
    #[cfg(target_os = "linux")]
    inhibit_fd: Option<zbus::zvariant::OwnedFd>,
}

pub struct PowerManager {
    state: Arc<Mutex<PowerState>>,
    history: Arc<PowerHistoryStore>,
    fans: Arc<FanManager>,
    adaptive_stop: Mutex<Option<watch::Sender<bool>>>,
    monitor_stop: Mutex<Option<watch::Sender<bool>>>,
    on_update: Mutex<Option<Arc<dyn Fn() + Send + Sync>>>,
}

impl PowerManager {
    pub fn new(cfg: PowerConfig, history_db_path: Option<&Path>) -> Result<Self> {
        let initial_rapl = read_cpu_rapl_uj(Path::new("/sys/class/powercap"))
            .map(|(uj, max_r)| (uj, max_r, Instant::now()));
        let history = Arc::new(PowerHistoryStore::new(history_db_path, 30.0, 200.0, 60.0)?);
        let fans = Arc::new(FanManager::new(
            PathBuf::from("/sys/class/hwmon"),
            cfg.fan_failsafe_temp_c,
            cfg.fan_restore_auto_on_exit,
        ));
        let initial_times = read_cpu_times(Path::new("/proc/stat"));
        Ok(Self {
            state: Arc::new(Mutex::new(PowerState {
                cfg,
                saved_gnome: None,
                saved_profile: None,
                last_profile: None,
                last_cpu_percent: None,
                last_cpu_times: initial_times,
                last_cpu_power_w: None,
                last_rapl: initial_rapl,
                #[cfg(target_os = "linux")]
                inhibit_fd: None,
            })),
            history,
            fans,
            adaptive_stop: Mutex::new(None),
            monitor_stop: Mutex::new(None),
            on_update: Mutex::new(None),
        })
    }

    pub fn new_default(cfg: PowerConfig) -> Result<Self> {
        let path = default_power_db_path();
        Self::new(cfg, Some(&path))
    }

    fn start_adaptive_task(&self) {
        self.stop_adaptive_task();
        let (tx, mut rx) = watch::channel(false);
        *self.adaptive_stop.lock().unwrap() = Some(tx);

        let (poll_sec, boost, high_pct, low_pct, hold_sec, cool_sec) = {
            let st = self.state.lock().unwrap();
            (
                st.cfg.adaptive_poll_sec.max(1.0),
                st.cfg.adaptive_boost_profile.clone(),
                st.cfg.adaptive_cpu_high_percent,
                st.cfg.adaptive_cpu_low_percent,
                st.cfg.adaptive_boost_hold_sec,
                st.cfg.adaptive_cooldown_sec,
            )
        };
        let state = Arc::clone(&self.state);
        let on_upd = self.on_update.lock().unwrap().clone();

        tokio::spawn(async move {
            let mut ctrl = AdaptiveProfileController::new(
                "power-saver",
                if boost.is_empty() { "balanced" } else { &boost },
                high_pct,
                low_pct,
                hold_sec,
                cool_sec,
            );
            let mut prev = read_cpu_times(Path::new("/proc/stat"));
            let start = Instant::now();
            loop {
                tokio::select! {
                    _ = tokio::time::sleep(Duration::from_secs_f64(poll_sec)) => {
                        let curr = read_cpu_times(Path::new("/proc/stat"));
                        if let (Some(p), Some(c)) = (prev, curr) {
                            let pct = compute_cpu_percent(p, c);
                            state.lock().unwrap().last_cpu_percent = Some(pct);
                            if let Some(next) = ctrl.update(pct, start.elapsed().as_secs_f64()) {
                                if dbus_power_profile_set(&next).await {
                                    state.lock().unwrap().last_profile = Some(next.clone());
                                    info!("Adaptive power profile switched to '{}' (cpu={:.1}%)", next, pct);
                                    if let Some(cb) = &on_upd {
                                        cb();
                                    }
                                }
                            }
                        }
                        prev = curr;
                    }
                    _ = rx.changed() => {
                        if *rx.borrow() { break; }
                    }
                }
            }
        });
    }

    fn stop_adaptive_task(&self) {
        if let Some(tx) = self.adaptive_stop.lock().unwrap().take() {
            let _ = tx.send(true);
        }
    }
}

#[async_trait]
impl PowerController for PowerManager {
    async fn enter_remote(&self) -> Result<()> {
        let (inhibit_sleep, manage_gnome, profile_mode, boost_profile) = {
            let st = self.state.lock().unwrap();
            (
                st.cfg.inhibit_sleep,
                st.cfg.manage_gnome_power,
                st.cfg.remote_power_profile.trim().to_lowercase(),
                st.cfg.adaptive_boost_profile.clone(),
            )
        };

        #[cfg(target_os = "linux")]
        if inhibit_sleep {
            let has_fd = self.state.lock().unwrap().inhibit_fd.is_some();
            if !has_fd {
                if let Some(fd) = dbus_login1_inhibit().await {
                    self.state.lock().unwrap().inhibit_fd = Some(fd);
                    info!("Acquired systemd-logind D-Bus inhibitor lock");
                }
            }
        }

        if manage_gnome {
            let need_save = self.state.lock().unwrap().saved_gnome.is_none();
            if need_save {
                let saved = SavedGnomePower {
                    idle_delay: gsettings_get("org.gnome.desktop.session", "idle-delay"),
                    sleep_ac_type: gsettings_get("org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type"),
                    sleep_battery_type: gsettings_get("org.gnome.settings-daemon.plugins.power", "sleep-inactive-battery-type"),
                    lock_enabled: gsettings_get("org.gnome.desktop.screensaver", "lock-enabled"),
                    idle_activation_enabled: gsettings_get("org.gnome.desktop.screensaver", "idle-activation-enabled"),
                };
                if saved.idle_delay.is_some() {
                    gsettings_set("org.gnome.desktop.session", "idle-delay", "uint32 0");
                }
                if saved.sleep_ac_type.is_some() {
                    gsettings_set("org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type", "'nothing'");
                }
                if saved.sleep_battery_type.is_some() {
                    gsettings_set("org.gnome.settings-daemon.plugins.power", "sleep-inactive-battery-type", "'nothing'");
                }
                if saved.lock_enabled.is_some() {
                    gsettings_set("org.gnome.desktop.screensaver", "lock-enabled", "false");
                }
                if saved.idle_activation_enabled.is_some() {
                    gsettings_set("org.gnome.desktop.screensaver", "idle-activation-enabled", "false");
                }
                self.state.lock().unwrap().saved_gnome = Some(saved);
                info!("Applied GNOME Always-On power settings");
            }
        }

        if profile_mode != "none" {
            let need_profile = self.state.lock().unwrap().saved_profile.is_none();
            if need_profile {
                if let Some(cur) = dbus_power_profile_get().await {
                    let mut st = self.state.lock().unwrap();
                    st.saved_profile = Some(cur.clone());
                    st.last_profile = Some(cur);
                }
            }
            if profile_mode == "adaptive" {
                if dbus_power_profile_set("power-saver").await {
                    self.state.lock().unwrap().last_profile = Some("power-saver".into());
                    info!("Applied adaptive REMOTE power profile (idle='power-saver', boost='{}')", boost_profile);
                }
                self.start_adaptive_task();
            } else if dbus_power_profile_set(&profile_mode).await {
                self.state.lock().unwrap().last_profile = Some(profile_mode.clone());
                info!("Applied REMOTE power profile: {}", profile_mode);
            }
        }
        Ok(())
    }

    async fn enter_normal(&self) -> Result<()> {
        self.stop_adaptive_task();
        let saved_profile = self.state.lock().unwrap().saved_profile.take();
        if let Some(prof) = saved_profile {
            if dbus_power_profile_set(&prof).await {
                self.state.lock().unwrap().last_profile = Some(prof.clone());
                info!("Restored original power profile: {}", prof);
            }
        }

        #[cfg(target_os = "linux")]
        {
            if self.state.lock().unwrap().inhibit_fd.take().is_some() {
                info!("Released systemd-logind inhibitor lock");
            }
        }

        let (manage_gnome, saved_gnome) = {
            let mut st = self.state.lock().unwrap();
            (st.cfg.manage_gnome_power, st.saved_gnome.take())
        };
        if manage_gnome {
            if let Some(s) = saved_gnome {
                if let Some(v) = &s.idle_delay {
                    gsettings_set("org.gnome.desktop.session", "idle-delay", v);
                }
                if let Some(v) = &s.sleep_ac_type {
                    gsettings_set("org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type", v);
                }
                if let Some(v) = &s.sleep_battery_type {
                    gsettings_set("org.gnome.settings-daemon.plugins.power", "sleep-inactive-battery-type", v);
                }
                if let Some(v) = &s.lock_enabled {
                    gsettings_set("org.gnome.desktop.screensaver", "lock-enabled", v);
                }
                if let Some(v) = &s.idle_activation_enabled {
                    gsettings_set("org.gnome.desktop.screensaver", "idle-activation-enabled", v);
                }
                info!("Restored original GNOME power settings");
            }
        }
        Ok(())
    }

    fn set_power_profile_mode(&self, profile_mode: &str, is_remote: bool) -> Result<String> {
        let mode = profile_mode.trim().to_lowercase();
        if !VALID_POWER_PROFILES.contains(&mode.as_str()) {
            return Err(anyhow!("Unsupported power profile mode: {profile_mode}"));
        }
        {
            let mut st = self.state.lock().unwrap();
            st.cfg.remote_power_profile = mode.clone();
        }
        if is_remote {
            self.stop_adaptive_task();
            let state = Arc::clone(&self.state);
            let mode_clone = mode.clone();
            if mode == "adaptive" {
                self.start_adaptive_task();
            }
            tokio::spawn(async move {
                if mode_clone == "none" {
                    let saved = state.lock().unwrap().saved_profile.clone();
                    if let Some(p) = saved {
                        if dbus_power_profile_set(&p).await {
                            state.lock().unwrap().last_profile = Some(p);
                        }
                    }
                } else {
                    let target = if mode_clone == "adaptive" {
                        "power-saver".to_string()
                    } else {
                        mode_clone
                    };
                    if dbus_power_profile_set(&target).await {
                        state.lock().unwrap().last_profile = Some(target);
                    }
                }
            });
        }
        Ok(mode)
    }

    fn set_fan(&self, fan_id: &str, mode: &str, percent: Option<u8>) -> Result<()> {
        self.fans.set_fan(fan_id, mode, percent)?;
        Ok(())
    }

    fn telemetry(&self) -> Value {
        let curr_times = read_cpu_times(Path::new("/proc/stat"));
        let hw = read_hwmon_telemetry(Path::new("/sys/class/hwmon"));
        let mem = read_mem_used_percent(Path::new("/proc/meminfo"));
        let rapl_avail = is_rapl_readable(Path::new("/sys/class/powercap"));

        let (profile_mode, cached_profile, cpu_pct, cpu_w) = {
            let mut st = self.state.lock().unwrap();
            let pct = if let Some(p) = st.last_cpu_percent {
                Some(p)
            } else if let (Some(prev), Some(curr)) = (st.last_cpu_times, curr_times) {
                Some(compute_cpu_percent(prev, curr))
            } else {
                None
            };
            if curr_times.is_some() {
                st.last_cpu_times = curr_times;
            }
            let pm = st.cfg.remote_power_profile.trim().to_lowercase();
            (pm, st.last_profile.clone(), pct, st.last_cpu_power_w)
        };

        let mut map = serde_json::Map::new();
        map.insert("profile_mode".into(), json!(profile_mode));
        map.insert("cpu_rapl_available".into(), json!(rapl_avail));
        if let Some(prof) = cached_profile {
            map.insert("profile".into(), json!(prof));
        }
        if let Some(pct) = cpu_pct {
            map.insert("cpu_percent".into(), json!(pct));
        }
        if let Some(m) = mem {
            map.insert("mem_used_percent".into(), json!(m));
        }
        for (k, v) in &hw {
            map.insert(k.clone(), json!(v));
        }
        if let Some(cw) = cpu_w {
            map.insert("cpu_power_w".into(), json!(cw));
        }
        let gpu_w = hw.get("gpu_power_w").copied();
        if cpu_w.is_some() || gpu_w.is_some() {
            let total = ((cpu_w.unwrap_or(0.0) + gpu_w.unwrap_or(0.0)) * 10.0).round() / 10.0;
            map.insert("total_power_w".into(), json!(total));
        }
        map.insert("fans".into(), json!(self.fans.list_fans()));
        map.insert("fan_failsafe_temp_c".into(), json!(self.fans.failsafe_temp_c()));
        if self.fans.failsafe_triggered() {
            map.insert("fan_failsafe_triggered".into(), json!(true));
        }
        map.insert("stats".into(), self.history.snapshot(None));
        Value::Object(map)
    }

    fn start_monitoring(
        &self,
        get_mode: Arc<dyn Fn() -> String + Send + Sync>,
        on_update: Arc<dyn Fn() + Send + Sync>,
    ) {
        self.stop_monitoring();
        *self.on_update.lock().unwrap() = Some(Arc::clone(&on_update));
        let (tx, mut rx) = watch::channel(false);
        *self.monitor_stop.lock().unwrap() = Some(tx);

        let state = Arc::clone(&self.state);
        let history = Arc::clone(&self.history);
        let fans = Arc::clone(&self.fans);

        tokio::spawn(async move {
            // Prime initial profile synchronously in background task via D-Bus
            if let Some(p) = dbus_power_profile_get().await {
                state.lock().unwrap().last_profile = Some(p);
            }
            let mut last_t = Instant::now();
            loop {
                tokio::select! {
                    _ = tokio::time::sleep(Duration::from_secs(10)) => {
                        let now = Instant::now();
                        let dt = now.duration_since(last_t).as_secs_f64().max(0.5);
                        last_t = now;
                        if let Some(p) = dbus_power_profile_get().await {
                            state.lock().unwrap().last_profile = Some(p);
                        }
                        let curr_times = read_cpu_times(Path::new("/proc/stat"));
                        let rapl_now = read_cpu_rapl_uj(Path::new("/sys/class/powercap"));
                        let hw = read_hwmon_telemetry(Path::new("/sys/class/hwmon"));
                        let cpu_w = {
                            let mut st = state.lock().unwrap();
                            if let (Some(prev), Some(curr)) = (st.last_cpu_times, curr_times) {
                                st.last_cpu_percent = Some(compute_cpu_percent(prev, curr));
                            }
                            if curr_times.is_some() {
                                st.last_cpu_times = curr_times;
                            }
                            if let Some((curr_uj, curr_max)) = rapl_now {
                                if let Some((prev_uj, prev_max, prev_t)) = st.last_rapl {
                                    let rdt = now.duration_since(prev_t).as_secs_f64();
                                    if let Some(w) = compute_rapl_watts(prev_uj, curr_uj, rdt, if curr_max > 0 { curr_max } else { prev_max }) {
                                        st.last_cpu_power_w = Some(w);
                                    }
                                }
                                st.last_rapl = Some((curr_uj, curr_max, now));
                            }
                            st.last_cpu_power_w
                        };
                        let gpu_w = hw.get("gpu_power_w").copied();
                        if cpu_w.is_some() || gpu_w.is_some() {
                            let total = ((cpu_w.unwrap_or(0.0) + gpu_w.unwrap_or(0.0)) * 10.0).round() / 10.0;
                            history.record(&get_mode(), total, dt, None);
                        }
                        let max_temp = [hw.get("cpu_temp_c"), hw.get("gpu_temp_c")]
                            .into_iter()
                            .flatten()
                            .copied()
                            .reduce(f64::max);
                        fans.check_thermal_failsafe(max_temp);
                        debug!("Power telemetry sampled (mode={})", get_mode());
                        on_update();
                    }
                    _ = rx.changed() => {
                        if *rx.borrow() { break; }
                    }
                }
            }
        });
    }

    fn stop_monitoring(&self) {
        if let Some(tx) = self.monitor_stop.lock().unwrap().take() {
            let _ = tx.send(true);
        }
        self.history.flush(None);
    }

    async fn cleanup(&self) {
        self.stop_monitoring();
        self.fans.restore_all_auto();
        let _ = self.enter_normal().await;
        self.history.close();
    }
}

#[cfg(test)]
#[derive(Default)]
pub struct MockPowerManager {
    pub inhibited: Mutex<bool>,
    pub profile_mode: Mutex<String>,
    pub fan_mode: Mutex<String>,
    pub fan_percent: Mutex<u8>,
}

#[cfg(test)]
#[async_trait]
impl PowerController for MockPowerManager {
    async fn enter_remote(&self) -> Result<()> {
        *self.inhibited.lock().unwrap() = true;
        Ok(())
    }

    async fn enter_normal(&self) -> Result<()> {
        *self.inhibited.lock().unwrap() = false;
        Ok(())
    }

    fn set_power_profile_mode(&self, profile_mode: &str, _is_remote: bool) -> Result<String> {
        let mode = profile_mode.trim().to_lowercase();
        if !VALID_POWER_PROFILES.contains(&mode.as_str()) {
            return Err(anyhow!("Invalid profile: {profile_mode}"));
        }
        *self.profile_mode.lock().unwrap() = mode.clone();
        Ok(mode)
    }

    fn set_fan(&self, fan_id: &str, mode: &str, percent: Option<u8>) -> Result<()> {
        let id = fan_id.trim();
        if id != "amdgpu:1" && !id.eq_ignore_ascii_case("all") {
            return Err(anyhow!("Fan '{id}' not found"));
        }
        let m = mode.trim().to_lowercase();
        if m != "auto" && m != "manual" {
            return Err(anyhow!("Invalid fan mode: {mode}"));
        }
        if m == "manual" {
            let p = percent.ok_or_else(|| anyhow!("percent required"))?;
            if p > 100 {
                return Err(anyhow!("percent out of range"));
            }
            *self.fan_percent.lock().unwrap() = p;
        } else {
            *self.fan_percent.lock().unwrap() = 0;
        }
        *self.fan_mode.lock().unwrap() = m;
        Ok(())
    }

    fn telemetry(&self) -> Value {
        let mode = self.profile_mode.lock().unwrap().clone();
        let fan_mode = self.fan_mode.lock().unwrap().clone();
        let fan_mode_str = if fan_mode.is_empty() { "auto" } else { &fan_mode };
        let fan_pct = *self.fan_percent.lock().unwrap();
        let rpm = if fan_mode_str == "manual" && fan_pct > 0 {
            (fan_pct as u32) * 30
        } else {
            0
        };
        let fan = FanInfo {
            id: "amdgpu:1".into(),
            name: "GPU Fan".into(),
            driver: "amdgpu".into(),
            channel: 1,
            rpm: Some(rpm),
            min_rpm: Some(0),
            max_rpm: Some(3300),
            percent: Some(fan_pct),
            mode: fan_mode_str.into(),
            pwm_enable: Some(if fan_mode_str == "manual" { 1 } else { 2 }),
            controllable: true,
            writable: true,
        };
        json!({
            "profile_mode": if mode.is_empty() { "adaptive" } else { &mode },
            "profile": "power-saver",
            "fans": [fan],
            "fan_failsafe_temp_c": 85.0,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use chrono::TimeZone;
    use std::env;

    #[test]
    fn rapl_watts_and_wraparound() {
        assert_eq!(compute_rapl_watts(1_000_000, 11_000_000, 1.0, 0), Some(10.0));
        assert_eq!(compute_rapl_watts(95_000_000, 5_000_000, 2.0, 100_000_000), Some(5.0));
        assert_eq!(compute_rapl_watts(100, 200, 0.0, 0), None);
    }

    #[test]
    fn adaptive_controller_hysteresis() {
        let mut ctrl = AdaptiveProfileController::new("power-saver", "balanced", 40.0, 15.0, 10.0, 60.0);
        assert_eq!(ctrl.update(55.0, 0.0), None);
        assert_eq!(ctrl.update(10.0, 5.0), None);
        assert_eq!(ctrl.update(60.0, 10.0), None);
        assert_eq!(ctrl.update(65.0, 20.0), Some("balanced".into()));
        assert_eq!(ctrl.update(5.0, 30.0), None);
        assert_eq!(ctrl.update(30.0, 50.0), None);
        assert_eq!(ctrl.update(10.0, 100.0), None);
        assert_eq!(ctrl.update(8.0, 160.0), Some("power-saver".into()));
    }

    #[test]
    fn sqlite_history_persistence_and_pruning() {
        let dir = env::temp_dir().join(format!("away_mode_rust_hist_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let db = dir.join("power_history.db");
        let now = Local.with_ymd_and_hms(2026, 12, 2, 12, 0, 0).unwrap();

        let s1 = PowerHistoryStore::new(Some(&db), 30.0, 200.0, 3600.0).unwrap();
        s1.record("REMOTE", 20.0, 3600.0, Some(now - ChronoDuration::days(95)));
        s1.record("REMOTE", 20.0, 3600.0, Some(now - ChronoDuration::days(10)));
        s1.record("NORMAL", 40.0, 60.0, Some(now));
        s1.record("REMOTE", 20.0, 1800.0, Some(now));
        s1.close();

        let s2 = PowerHistoryStore::new(Some(&db), 30.0, 200.0, 60.0).unwrap();
        let snap = s2.snapshot(Some(now));
        assert_eq!(snap["normal_avg_w"], json!(40.0));
        assert_eq!(snap["remote_avg_w"], json!(20.0));
        assert_eq!(snap["delta_w"], json!(50.0));
        assert_eq!(snap["delta_percent"], json!(71));
        assert_eq!(snap["history"]["today"]["saved_wh"], json!(25.0));
        assert_eq!(snap["history"]["week"]["days"].as_array().unwrap().len(), 7);
        assert_eq!(snap["history"]["month"]["days"].as_array().unwrap().len(), 30);
        s2.close();

        let _ = fs::remove_dir_all(&dir);
    }
}
