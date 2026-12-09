use std::os::linux::net::SocketAddrExt;
use std::os::unix::net::SocketAddr;
use std::path::PathBuf;
use std::process::ExitCode;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use kde_ha_ambient_light::config::{load_config, AppConfig};
use kde_ha_ambient_light::home_assistant::{turn_off_home_assistant, HomeAssistantLightOutput};
use kde_ha_ambient_light::power::{PowerEvent, PowerManager};
use kde_ha_ambient_light::screen::ScreenSampler;
use ksni::blocking::TrayMethods;
use ksni::menu::{CheckmarkItem, RadioGroup, RadioItem, StandardItem};

#[derive(Clone, Copy, PartialEq, Eq)]
enum Mode {
    Screen,
    Off,
}

struct SharedDaemon {
    mode: Mode,
    is_suspended: bool,
    cfg: AppConfig,
    sampler: ScreenSampler,
    output: HomeAssistantLightOutput,
}

struct AmbientTray {
    shared: Arc<Mutex<SharedDaemon>>,
    quit_flag: Arc<AtomicBool>,
}

impl ksni::Tray for AmbientTray {
    fn id(&self) -> String {
        "kde-ha-ambient".into()
    }

    fn icon_name(&self) -> String {
        "monitor-symbolic".into()
    }

    fn title(&self) -> String {
        let mode = self
            .shared
            .lock()
            .map(|g| if g.mode == Mode::Screen { "SCREEN" } else { "OFF" })
            .unwrap_or("SCREEN");
        format!("KDE HA Ambient — {mode}")
    }

    fn menu(&self) -> Vec<ksni::MenuItem<Self>> {
        let selected = self
            .shared
            .lock()
            .map(|g| if g.mode == Mode::Screen { 0 } else { 1 })
            .unwrap_or(0);

        vec![
            RadioGroup {
                selected,
                select: Box::new(|this: &mut Self, idx| {
                    if let Ok(mut g) = this.shared.lock() {
                        if idx == 0 {
                            g.mode = Mode::Screen;
                            g.sampler.set_paused(false);
                        } else {
                            g.mode = Mode::Off;
                            g.sampler.set_paused(true);
                            g.output.turn_off();
                        }
                    }
                }),
                options: vec![
                    RadioItem {
                        label: "Screen Sync".into(),
                        ..Default::default()
                    },
                    RadioItem {
                        label: "Off".into(),
                        ..Default::default()
                    },
                ],
            }
            .into(),
            StandardItem {
                label: "Reload Config".into(),
                activate: Box::new(|this: &mut Self| {
                    if let Ok(mut g) = this.shared.lock() {
                        let new_cfg = load_config(Some(&g.cfg.config_path));
                        g.sampler.update_config(
                            new_cfg.screen.sample_interval_sec,
                            &new_cfg.screen.output_name,
                        );
                        g.output.update_config(new_cfg.home_assistant.clone());
                        g.cfg = new_cfg;
                    }
                }),
                ..Default::default()
            }
            .into(),
            ksni::MenuItem::Separator,
            CheckmarkItem {
                label: "Active".into(),
                checked: selected == 0,
                enabled: false,
                ..Default::default()
            }
            .into(),
            StandardItem {
                label: "Quit".into(),
                activate: Box::new(|this: &mut Self| {
                    this.quit_flag.store(true, Ordering::Relaxed);
                }),
                ..Default::default()
            }
            .into(),
        ]
    }
}

static STOP_SIGNAL: AtomicBool = AtomicBool::new(false);

extern "C" fn handle_sig(_: libc::c_int) {
    STOP_SIGNAL.store(true, Ordering::Relaxed);
}

fn bind_single_instance(name: &[u8]) -> Option<std::os::unix::net::UnixDatagram> {
    let addr = SocketAddr::from_abstract_name(name).ok()?;
    let sock = std::os::unix::net::UnixDatagram::unbound().ok()?;
    let fd = std::os::fd::AsRawFd::as_raw_fd(&sock);
    let raw = addr.as_abstract_name()?;
    let mut sun: libc::sockaddr_un = unsafe { std::mem::zeroed() };
    sun.sun_family = libc::AF_UNIX as libc::sa_family_t;
    sun.sun_path[0] = 0;
    for (i, &b) in raw.iter().enumerate().take(sun.sun_path.len() - 1) {
        sun.sun_path[i + 1] = b as libc::c_char;
    }
    let len = std::mem::offset_of!(libc::sockaddr_un, sun_path) + 1 + raw.len();
    let rc = unsafe { libc::bind(fd, (&sun as *const libc::sockaddr_un).cast(), len as libc::socklen_t) };
    if rc == 0 {
        Some(sock)
    } else {
        None
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut cfg_path: Option<PathBuf> = None;
    let mut off = false;
    let mut status = false;

    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--config" => {
                i += 1;
                if i < args.len() {
                    cfg_path = Some(PathBuf::from(&args[i]));
                }
            }
            "--off" => off = true,
            "--status" => status = true,
            "--debug" => {}
            "-h" | "--help" => {
                println!("Usage: kde-ha-ambient [--config PATH] [--off | --status]");
                return ExitCode::SUCCESS;
            }
            other => {
                eprintln!("Unknown argument: {other}");
                return ExitCode::from(2);
            }
        }
        i += 1;
    }

    let cfg = load_config(cfg_path.as_deref());
    if off {
        turn_off_home_assistant(&cfg.home_assistant);
        return ExitCode::SUCCESS;
    }
    if status {
        println!(
            "Config file: {} ({})",
            cfg.config_path.display(),
            if cfg.config_path.is_file() { "exists" } else { "using defaults" }
        );
        println!(
            "Home Assistant: {} | entity={} | token={}",
            cfg.home_assistant.url,
            cfg.home_assistant.entity_id,
            if cfg.home_assistant.token.is_empty() { "MISSING" } else { "set" }
        );
        println!(
            "Screen: interval={}s | output={}",
            cfg.screen.sample_interval_sec, cfg.screen.output_name
        );
        return ExitCode::SUCCESS;
    }

    let Some(_lock) = bind_single_instance(b"kde_ha_ambient_single_instance_lock") else {
        println!("Another instance is already running. Exiting.");
        return ExitCode::SUCCESS;
    };

    unsafe {
        libc::signal(libc::SIGTERM, handle_sig as *const () as libc::sighandler_t);
        libc::signal(libc::SIGINT, handle_sig as *const () as libc::sighandler_t);
        libc::signal(libc::SIGHUP, handle_sig as *const () as libc::sighandler_t);
    }

    let mut sampler = ScreenSampler::new(cfg.screen.sample_interval_sec, &cfg.screen.output_name);
    sampler.start();
    let output = HomeAssistantLightOutput::new(cfg.home_assistant.clone());

    let shared = Arc::new(Mutex::new(SharedDaemon {
        mode: Mode::Screen,
        is_suspended: false,
        cfg,
        sampler,
        output,
    }));

    let quit_flag = Arc::new(AtomicBool::new(false));
    let _tray_handle = AmbientTray {
        shared: Arc::clone(&shared),
        quit_flag: Arc::clone(&quit_flag),
    }
    .spawn();

    let power_shared = Arc::clone(&shared);
    let power = PowerManager::start(
        "KDE HA Ambient Light",
        "Turn off ambient lights before sleep/shutdown",
        move |ev| {
            if let Ok(mut g) = power_shared.lock() {
                match ev {
                    PowerEvent::Sleep(true) | PowerEvent::Shutdown(true) => {
                        g.is_suspended = true;
                        g.sampler.set_paused(true);
                        g.output.turn_off();
                    }
                    PowerEvent::Sleep(false) => {
                        g.is_suspended = false;
                        g.output.on_wake();
                        if g.mode != Mode::Off {
                            g.sampler.set_paused(false);
                        }
                    }
                    PowerEvent::Shutdown(false) => {}
                }
            }
        },
    );

    while !STOP_SIGNAL.load(Ordering::Relaxed) && !quit_flag.load(Ordering::Relaxed) {
        if let Ok(mut g) = shared.lock() {
            if g.mode != Mode::Off && !g.is_suspended {
                let (has_sample, rgb) = g.sampler.get_color();
                g.output.update(rgb, has_sample, Instant::now());
            }
        }
        thread::sleep(Duration::from_millis(100));
    }

    if let Ok(mut g) = shared.lock() {
        g.sampler.stop();
        g.output.close();
    }
    power.release();
    ExitCode::SUCCESS
}
