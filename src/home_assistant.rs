use std::collections::VecDeque;
use std::sync::{Arc, Condvar, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use crate::config::HomeAssistantConfig;

const TICK_INTERVAL_SEC: f64 = 0.1;
const IDLE_RGB: (f64, f64, f64) = (240.0, 235.0, 225.0);

#[derive(Debug, Clone)]
struct LightCommand {
    r: u8,
    g: u8,
    b: u8,
    transition: f64,
}

#[derive(Default)]
struct SenderQueue {
    latest: Option<LightCommand>,
    stop: bool,
    url: String,
    token: String,
    entity_id: String,
}

pub trait LightSink: Send {
    fn send_color(&self, r: u8, g: u8, b: u8, transition: f64);
    fn turn_off(&self, stop_worker: bool);
    fn update_target(&self, cfg: &HomeAssistantConfig);
}

pub fn turn_off_home_assistant(cfg: &HomeAssistantConfig) {
    if !cfg.enabled || cfg.url.trim().is_empty() || cfg.entity_id.trim().is_empty() {
        return;
    }
    let base = cfg.url.trim().trim_end_matches('/');
    let agent = ureq::AgentBuilder::new().timeout(Duration::from_secs(2)).build();
    let _ = agent
        .post(&format!("{base}/api/services/light/turn_off"))
        .set("Authorization", &format!("Bearer {}", cfg.token))
        .set("Content-Type", "application/json")
        .send_json(serde_json::json!({
            "entity_id": cfg.entity_id,
            "transition": 0
        }));
}

pub struct LightSender {
    state: Arc<(Mutex<SenderQueue>, Condvar)>,
    handle: Option<JoinHandle<()>>,
}

impl LightSender {
    pub fn new(cfg: &HomeAssistantConfig) -> Self {
        let state = Arc::new((
            Mutex::new(SenderQueue {
                latest: None,
                stop: false,
                url: cfg.url.trim().trim_end_matches('/').to_string(),
                token: cfg.token.clone(),
                entity_id: cfg.entity_id.clone(),
            }),
            Condvar::new(),
        ));
        let worker_state = Arc::clone(&state);
        let handle = thread::spawn(move || {
            let agent = ureq::AgentBuilder::new().timeout(Duration::from_secs(2)).build();
            loop {
                let (cmd, url, token, entity_id) = {
                    let (lock, cvar) = &*worker_state;
                    let mut guard = lock.lock().unwrap();
                    while guard.latest.is_none() && !guard.stop {
                        guard = cvar.wait(guard).unwrap();
                    }
                    if guard.stop && guard.latest.is_none() {
                        break;
                    }
                    (
                        guard.latest.take(),
                        guard.url.clone(),
                        guard.token.clone(),
                        guard.entity_id.clone(),
                    )
                };
                if let Some(c) = cmd {
                    let _ = agent
                        .post(&format!("{url}/api/services/light/turn_on"))
                        .set("Authorization", &format!("Bearer {token}"))
                        .set("Content-Type", "application/json")
                        .send_json(serde_json::json!({
                            "entity_id": entity_id,
                            "rgb_color": [c.r, c.g, c.b],
                            "transition": c.transition,
                        }));
                    thread::sleep(Duration::from_millis(50));
                }
            }
        });
        Self {
            state,
            handle: Some(handle),
        }
    }
}

impl LightSink for LightSender {
    fn send_color(&self, r: u8, g: u8, b: u8, transition: f64) {
        let (lock, cvar) = &*self.state;
        if let Ok(mut g_q) = lock.lock() {
            g_q.latest = Some(LightCommand { r, g, b, transition });
            cvar.notify_one();
        }
    }

    fn turn_off(&self, stop_worker: bool) {
        let (url, token, entity_id) = {
            let (lock, cvar) = &*self.state;
            let mut g_q = lock.lock().unwrap();
            g_q.latest = None;
            if stop_worker {
                g_q.stop = true;
            }
            cvar.notify_one();
            (g_q.url.clone(), g_q.token.clone(), g_q.entity_id.clone())
        };

        let agent = ureq::AgentBuilder::new()
            .timeout(Duration::from_millis(1500))
            .build();
        let _ = agent
            .post(&format!("{url}/api/services/light/turn_off"))
            .set("Authorization", &format!("Bearer {token}"))
            .set("Content-Type", "application/json")
            .send_json(serde_json::json!({
                "entity_id": entity_id,
                "transition": 0
            }));
    }

    fn update_target(&self, cfg: &HomeAssistantConfig) {
        let (lock, _) = &*self.state;
        if let Ok(mut g_q) = lock.lock() {
            g_q.url = cfg.url.trim().trim_end_matches('/').to_string();
            g_q.token = cfg.token.clone();
            g_q.entity_id = cfg.entity_id.clone();
        }
    }
}

impl Drop for LightSender {
    fn drop(&mut self) {
        {
            let (lock, cvar) = &*self.state;
            if let Ok(mut g_q) = lock.lock() {
                g_q.stop = true;
                g_q.latest = None;
                cvar.notify_one();
            }
        }
        if let Some(h) = self.handle.take() {
            let _ = h.join();
        }
    }
}

pub struct HomeAssistantLightOutput {
    cfg: HomeAssistantConfig,
    sender: Box<dyn LightSink>,
    window_size: usize,
    color_history: VecDeque<(f64, f64, f64)>,
    hist_sum_r: f64,
    hist_sum_g: f64,
    hist_sum_b: f64,
    last_r: i32,
    last_g: i32,
    last_b: i32,
    last_sent_tick: Option<Instant>,
}

impl HomeAssistantLightOutput {
    pub fn new(cfg: HomeAssistantConfig) -> Self {
        let sender = Box::new(LightSender::new(&cfg));
        Self::with_sender(cfg, sender)
    }

    pub fn with_sender(cfg: HomeAssistantConfig, sender: Box<dyn LightSink>) -> Self {
        let window_size = Self::compute_window_size(cfg.rolling_window_sec);
        Self {
            cfg,
            sender,
            window_size,
            color_history: VecDeque::with_capacity(window_size),
            hist_sum_r: 0.0,
            hist_sum_g: 0.0,
            hist_sum_b: 0.0,
            last_r: -1,
            last_g: -1,
            last_b: -1,
            last_sent_tick: None,
        }
    }

    fn compute_window_size(rolling_window_sec: f64) -> usize {
        ((rolling_window_sec.max(0.1) / TICK_INTERVAL_SEC).round() as usize).max(1)
    }

    pub fn update_config(&mut self, cfg: HomeAssistantConfig) {
        self.sender.update_target(&cfg);
        let new_window = Self::compute_window_size(cfg.rolling_window_sec);
        if new_window != self.window_size {
            self.on_wake();
            self.window_size = new_window;
        }
        self.cfg = cfg;
    }

    pub fn compute_target_rgb(&self, screen_rgb: (f64, f64, f64), has_sample: bool) -> (f64, f64, f64) {
        if !has_sample {
            return IDLE_RGB;
        }
        let (mut r, mut g, mut b) = screen_rgb;
        if self.cfg.pastel {
            r = r * 0.75 + 240.0 * 0.25;
            g = g * 0.75 + 240.0 * 0.25;
            b = b * 0.75 + 245.0 * 0.25;
        }
        (r, g, b)
    }

    pub fn update(&mut self, screen_rgb: (f64, f64, f64), has_sample: bool, now: Instant) {
        if !has_sample {
            return;
        }

        let (tr, tg, tb) = self.compute_target_rgb(screen_rgb, has_sample);
        if self.color_history.is_empty() {
            for _ in 0..self.window_size {
                self.color_history.push_back((tr, tg, tb));
            }
            self.hist_sum_r = tr * self.window_size as f64;
            self.hist_sum_g = tg * self.window_size as f64;
            self.hist_sum_b = tb * self.window_size as f64;
        } else {
            if self.color_history.len() == self.window_size {
                if let Some((or, og, ob)) = self.color_history.pop_front() {
                    self.hist_sum_r -= or;
                    self.hist_sum_g -= og;
                    self.hist_sum_b -= ob;
                }
            }
            self.color_history.push_back((tr, tg, tb));
            self.hist_sum_r += tr;
            self.hist_sum_g += tg;
            self.hist_sum_b += tb;
        }

        let n = self.color_history.len().max(1) as f64;
        let r = (self.hist_sum_r / n).round().clamp(0.0, 255.0) as i32;
        let g = (self.hist_sum_g / n).round().clamp(0.0, 255.0) as i32;
        let b = (self.hist_sum_b / n).round().clamp(0.0, 255.0) as i32;

        let elapsed_ok = match self.last_sent_tick {
            Some(last) => now.saturating_duration_since(last).as_secs_f64() >= self.cfg.dispatch_interval_sec,
            None => true,
        };
        let delta = (r - self.last_r).abs() + (g - self.last_g).abs() + (b - self.last_b).abs();

        if delta >= self.cfg.color_threshold && elapsed_ok {
            self.sender.send_color(r as u8, g as u8, b as u8, self.cfg.transition_sec);
            self.last_r = r;
            self.last_g = g;
            self.last_b = b;
            self.last_sent_tick = Some(now);
        }
    }

    pub fn turn_off(&self) {
        self.sender.turn_off(false);
    }

    pub fn on_wake(&mut self) {
        self.color_history.clear();
        self.hist_sum_r = 0.0;
        self.hist_sum_g = 0.0;
        self.hist_sum_b = 0.0;
        self.last_r = -1;
        self.last_g = -1;
        self.last_b = -1;
    }

    pub fn close(&self) {
        self.sender.turn_off(true);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Arc, Mutex};

    struct FakeSink {
        sent: Arc<Mutex<Vec<(u8, u8, u8, f64)>>>,
    }

    impl LightSink for FakeSink {
        fn send_color(&self, r: u8, g: u8, b: u8, transition: f64) {
            self.sent.lock().unwrap().push((r, g, b, transition));
        }
        fn turn_off(&self, _stop_worker: bool) {}
        fn update_target(&self, _cfg: &HomeAssistantConfig) {}
    }

    #[test]
    fn pastel_smoothing_threshold_and_wake() {
        let sent = Arc::new(Mutex::new(Vec::new()));
        let cfg = HomeAssistantConfig {
            enabled: true,
            pastel: true,
            rolling_window_sec: 0.5,
            dispatch_interval_sec: 0.8,
            color_threshold: 8,
            transition_sec: 0.5,
            ..Default::default()
        };
        let mut out = HomeAssistantLightOutput::with_sender(
            cfg,
            Box::new(FakeSink {
                sent: Arc::clone(&sent),
            }),
        );

        let t0 = Instant::now();
        out.update((100.0, 100.0, 100.0), true, t0);
        assert_eq!(sent.lock().unwrap().as_slice(), &[(135, 135, 136, 0.5)]);

        out.update((0.0, 0.0, 0.0), true, t0 + Duration::from_millis(200));
        assert_eq!(sent.lock().unwrap().len(), 1);

        out.update((0.0, 0.0, 0.0), true, t0 + Duration::from_secs(1));
        assert_eq!(sent.lock().unwrap().len(), 2);

        out.on_wake();
        assert_eq!(out.last_r, -1);
    }
}
