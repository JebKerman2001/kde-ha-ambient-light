use std::collections::HashMap;
use std::fs::File;
use std::io::Read;
use std::os::fd::{FromRawFd, OwnedFd};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use zbus::blocking::{Connection, Proxy};
use zbus::zvariant::{Fd, OwnedValue, Value};

#[derive(Debug, Clone)]
struct SharedScreenState {
    latest_rgb: (f64, f64, f64),
    has_sample: bool,
    sample_interval_ms: u64,
    output_name: String,
}

pub struct ScreenSampler {
    shared: Arc<Mutex<SharedScreenState>>,
    running: Arc<AtomicBool>,
    paused: Arc<AtomicBool>,
    handle: Option<JoinHandle<()>>,
}

impl ScreenSampler {
    pub fn new(sample_interval_sec: f64, output_name: &str) -> Self {
        let interval_ms = (sample_interval_sec.max(0.05) * 1000.0) as u64;
        Self {
            shared: Arc::new(Mutex::new(SharedScreenState {
                latest_rgb: (128.0, 128.0, 128.0),
                has_sample: false,
                sample_interval_ms: interval_ms,
                output_name: if output_name.is_empty() {
                    "auto".to_string()
                } else {
                    output_name.to_string()
                },
            })),
            running: Arc::new(AtomicBool::new(true)),
            paused: Arc::new(AtomicBool::new(false)),
            handle: None,
        }
    }

    pub fn set_paused(&self, paused: bool) {
        self.paused.store(paused, Ordering::Relaxed);
    }

    pub fn update_config(&self, sample_interval_sec: f64, output_name: &str) {
        if let Ok(mut g) = self.shared.lock() {
            g.sample_interval_ms = (sample_interval_sec.max(0.05) * 1000.0) as u64;
            g.output_name = if output_name.is_empty() {
                "auto".to_string()
            } else {
                output_name.to_string()
            };
        }
    }

    pub fn get_color(&self) -> (bool, (f64, f64, f64)) {
        self.shared
            .lock()
            .map(|g| (g.has_sample, g.latest_rgb))
            .unwrap_or((false, (128.0, 128.0, 128.0)))
    }

    pub fn start(&mut self) {
        if self.handle.is_some() {
            return;
        }
        let shared = Arc::clone(&self.shared);
        let running = Arc::clone(&self.running);
        let paused = Arc::clone(&self.paused);
        self.handle = Some(thread::spawn(move || {
            wayland_loop(shared, running, paused);
        }));
    }

    pub fn stop(&mut self) {
        self.running.store(false, Ordering::Relaxed);
        self.paused.store(true, Ordering::Relaxed);
        if let Some(h) = self.handle.take() {
            let _ = h.join();
        }
    }
}

impl Drop for ScreenSampler {
    fn drop(&mut self) {
        self.stop();
    }
}

fn build_sample_offsets(w_px: usize, h_px: usize, stride: usize) -> Vec<usize> {
    let grid_x = 16usize;
    let grid_y = 9usize;
    let mut offsets = Vec::with_capacity(grid_x * grid_y);
    for gy in 1..=grid_y {
        let row_off = (((gy as f64 - 0.5) * h_px as f64 / grid_y as f64) as usize) * stride;
        for gx in 1..=grid_x {
            let col_off = (((gx as f64 - 0.5) * w_px as f64 / grid_x as f64) as usize) * 4;
            offsets.push(row_off + col_off);
        }
    }
    offsets
}

fn value_to_usize(v: &OwnedValue) -> usize {
    match &**v {
        Value::U32(n) => *n as usize,
        Value::I32(n) => (*n).max(0) as usize,
        Value::U64(n) => *n as usize,
        Value::I64(n) => (*n).max(0) as usize,
        _ => 0,
    }
}

fn create_pipe() -> std::io::Result<(File, OwnedFd)> {
    let mut fds = [0i32; 2];
    let ret = unsafe { libc::pipe(fds.as_mut_ptr()) };
    if ret < 0 {
        return Err(std::io::Error::last_os_error());
    }
    let read_file = unsafe { File::from_raw_fd(fds[0]) };
    let write_fd = unsafe { OwnedFd::from_raw_fd(fds[1]) };
    Ok((read_file, write_fd))
}

fn query_active_output(conn: &Connection, configured: &str) -> String {
    if !configured.eq_ignore_ascii_case("auto") && !configured.is_empty() {
        return configured.to_string();
    }
    if let Ok(proxy) = Proxy::new(conn, "org.kde.KWin", "/KWin", "org.kde.KWin") {
        if let Ok(active) = proxy.call::<_, _, String>("activeOutputName", &()) {
            if !active.is_empty() {
                return active;
            }
        }
    }
    "DP-3".to_string()
}

fn wayland_loop(
    shared: Arc<Mutex<SharedScreenState>>,
    running: Arc<AtomicBool>,
    paused: Arc<AtomicBool>,
) {
    let mut conn: Option<Connection> = None;
    let mut buf: Vec<u8> = Vec::new();
    let mut cached_dims = (0usize, 0usize, 0usize);
    let mut offsets: Vec<usize> = Vec::new();
    let mut screen_name = String::from("DP-3");

    while running.load(Ordering::Relaxed) {
        if paused.load(Ordering::Relaxed) {
            thread::sleep(Duration::from_millis(250));
            continue;
        }

        let (interval_ms, configured_out) = shared
            .lock()
            .map(|g| (g.sample_interval_ms, g.output_name.clone()))
            .unwrap_or((500, "auto".into()));

        if conn.is_none() {
            match Connection::session() {
                Ok(c) => {
                    screen_name = query_active_output(&c, &configured_out);
                    conn = Some(c);
                }
                Err(_) => {
                    thread::sleep(Duration::from_secs(1));
                    continue;
                }
            }
        }

        let active_conn = conn.as_ref().unwrap();
        let Ok(proxy) = Proxy::new(
            active_conn,
            "org.kde.KWin",
            "/org/kde/KWin/ScreenShot2",
            "org.kde.KWin.ScreenShot2",
        ) else {
            conn = None;
            thread::sleep(Duration::from_secs(1));
            continue;
        };

        let Ok((mut read_file, write_fd)) = create_pipe() else {
            thread::sleep(Duration::from_secs(1));
            continue;
        };

        let empty_opts: HashMap<&str, Value> = HashMap::new();
        let call_res: Result<HashMap<String, OwnedValue>, _> =
            proxy.call("CaptureScreen", &(&screen_name, &empty_opts, Fd::from(&write_fd)));
        drop(write_fd);

        let Ok(meta) = call_res else {
            conn = None;
            thread::sleep(Duration::from_secs(1));
            continue;
        };

        let stride = meta.get("stride").map(value_to_usize).unwrap_or(0);
        let w_px = meta.get("width").map(value_to_usize).unwrap_or(0);
        let h_px = meta.get("height").map(value_to_usize).unwrap_or(0);
        let expected = stride * h_px;

        if expected > 0 {
            let dims = (w_px, h_px, stride);
            if dims != cached_dims {
                buf.resize(expected, 0);
                offsets = build_sample_offsets(w_px, h_px, stride);
                cached_dims = dims;
            }

            let mut pos = 0usize;
            while pos < expected {
                match read_file.read(&mut buf[pos..]) {
                    Ok(0) => break,
                    Ok(n) => pos += n,
                    Err(_) => break,
                }
            }

            if pos == expected && !offsets.is_empty() {
                let mut tot_r = 0u64;
                let mut tot_g = 0u64;
                let mut tot_b = 0u64;
                for &idx in &offsets {
                    if idx + 2 < buf.len() {
                        tot_b += buf[idx] as u64;
                        tot_g += buf[idx + 1] as u64;
                        tot_r += buf[idx + 2] as u64;
                    }
                }
                let n = offsets.len() as f64;
                if let Ok(mut g) = shared.lock() {
                    g.latest_rgb = (tot_r as f64 / n, tot_g as f64 / n, tot_b as f64 / n);
                    g.has_sample = true;
                }
            }
        }

        thread::sleep(Duration::from_millis(interval_ms));
    }
}
