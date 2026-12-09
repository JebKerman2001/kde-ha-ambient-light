use std::sync::{Arc, Mutex};
use std::thread;

use zbus::blocking::{Connection, MessageIterator, Proxy};
use zbus::zvariant::OwnedFd;
use zbus::MatchRule;

#[derive(Debug, Clone, Copy)]
pub enum PowerEvent {
    Sleep(bool),
    Shutdown(bool),
}

pub struct PowerManager {
    inhibit_fd: Arc<Mutex<Option<OwnedFd>>>,
}

impl PowerManager {
    pub fn start<F>(who: &str, why: &str, mut on_event: F) -> Self
    where
        F: FnMut(PowerEvent) + Send + 'static,
    {
        let inhibit_fd = Arc::new(Mutex::new(None));
        let who_owned = who.to_string();
        let why_owned = why.to_string();

        if let Ok(conn) = Connection::system() {
            acquire_lock(&conn, &inhibit_fd, &who_owned, &why_owned);

            let fd_ref = Arc::clone(&inhibit_fd);
            thread::spawn(move || {
                let rule = MatchRule::builder()
                    .msg_type(zbus::message::Type::Signal)
                    .interface("org.freedesktop.login1.Manager")
                    .unwrap()
                    .path("/org/freedesktop/login1")
                    .unwrap()
                    .build();

                if let Ok(iter) = MessageIterator::for_match_rule(rule, &conn, None) {
                    for msg in iter.flatten() {
                        let header = msg.header();
                        let Some(member) = header.member() else {
                            continue;
                        };
                        let Ok(flag) = msg.body().deserialize::<bool>() else {
                            continue;
                        };
                        match member.as_str() {
                            "PrepareForSleep" => {
                                if !flag {
                                    acquire_lock(&conn, &fd_ref, &who_owned, &why_owned);
                                }
                                on_event(PowerEvent::Sleep(flag));
                                if flag {
                                    release_lock(&fd_ref);
                                }
                            }
                            "PrepareForShutdown" => {
                                on_event(PowerEvent::Shutdown(flag));
                                if flag {
                                    release_lock(&fd_ref);
                                }
                            }
                            _ => {}
                        }
                    }
                }
            });
        }

        Self { inhibit_fd }
    }

    pub fn release(&self) {
        release_lock(&self.inhibit_fd);
    }
}

fn acquire_lock(
    conn: &Connection,
    slot: &Arc<Mutex<Option<OwnedFd>>>,
    who: &str,
    why: &str,
) {
    if let Ok(mut g) = slot.lock() {
        if g.is_some() {
            return;
        }
        if let Ok(proxy) = Proxy::new(
            conn,
            "org.freedesktop.login1",
            "/org/freedesktop/login1",
            "org.freedesktop.login1.Manager",
        ) {
            if let Ok(fd) = proxy.call::<_, _, OwnedFd>(
                "Inhibit",
                &("sleep:shutdown", who, why, "delay"),
            ) {
                *g = Some(fd);
            }
        }
    }
}

fn release_lock(slot: &Arc<Mutex<Option<OwnedFd>>>) {
    if let Ok(mut g) = slot.lock() {
        *g = None;
    }
}
