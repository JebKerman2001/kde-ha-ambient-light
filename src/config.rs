use std::path::{Path, PathBuf};

use serde::Deserialize;

#[derive(Debug, Clone, Deserialize)]
#[serde(default)]
pub struct HomeAssistantConfig {
    pub enabled: bool,
    pub url: String,
    pub token: String,
    pub entity_id: String,
    pub pastel: bool,
    pub rolling_window_sec: f64,
    pub dispatch_interval_sec: f64,
    pub color_threshold: i32,
    pub transition_sec: f64,
}

impl Default for HomeAssistantConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            url: "http://homeassistant.local:8123".to_string(),
            token: String::new(),
            entity_id: "light.ambient_strip".to_string(),
            pastel: true,
            rolling_window_sec: 5.0,
            dispatch_interval_sec: 0.8,
            color_threshold: 8,
            transition_sec: 0.5,
        }
    }
}

#[derive(Debug, Clone, Deserialize)]
#[serde(default)]
pub struct ScreenConfig {
    pub enabled: bool,
    pub sample_interval_sec: f64,
    pub output_name: String,
}

impl Default for ScreenConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            sample_interval_sec: 0.5,
            output_name: "auto".to_string(),
        }
    }
}

#[derive(Debug, Clone, Deserialize, Default)]
#[serde(default)]
pub struct AppConfig {
    pub home_assistant: HomeAssistantConfig,
    pub screen: ScreenConfig,
    #[serde(skip)]
    pub config_path: PathBuf,
}

pub fn default_config_path() -> PathBuf {
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    home.join(".config/kde-ha-ambient/config.toml")
}

pub fn resolve_config_path(explicit: Option<&Path>) -> PathBuf {
    if let Some(p) = explicit {
        return p.to_path_buf();
    }
    if let Ok(env_p) = std::env::var("AMBIENT_SYNC_CONFIG") {
        let trimmed = env_p.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }
    default_config_path()
}

pub fn load_config(explicit: Option<&Path>) -> AppConfig {
    let path = resolve_config_path(explicit);
    let mut cfg = match std::fs::read_to_string(&path) {
        Ok(raw) => toml::from_str::<AppConfig>(&raw).unwrap_or_default(),
        Err(_) => AppConfig::default(),
    };
    cfg.config_path = path;

    if let Ok(v) = std::env::var("HA_URL") {
        if !v.trim().is_empty() {
            cfg.home_assistant.url = v.trim().to_string();
        }
    }
    if let Ok(v) = std::env::var("HA_TOKEN") {
        if !v.trim().is_empty() {
            cfg.home_assistant.token = v.trim().to_string();
        }
    }
    if let Ok(v) = std::env::var("HA_ENTITY") {
        if !v.trim().is_empty() {
            cfg.home_assistant.entity_id = v.trim().to_string();
        }
    }
    cfg
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn missing_config_returns_defaults() {
        let missing = std::env::temp_dir().join("kde-ha-missing-config.toml");
        let cfg = load_config(Some(&missing));
        assert!(cfg.home_assistant.enabled);
        assert_eq!(cfg.home_assistant.token, "");
        assert_eq!(cfg.screen.output_name, "auto");
    }

    #[test]
    fn toml_loading_works() {
        let tmp = std::env::temp_dir().join(format!("kde-ha-cfg-{}.toml", std::process::id()));
        fs::write(
            &tmp,
            "[home_assistant]\nurl = \"http://127.0.0.1:8123\"\ntoken = \"tok\"\nentity_id = \"light.test\"\n[screen]\noutput_name = \"DP-1\"\n",
        )
        .unwrap();
        let cfg = load_config(Some(&tmp));
        let _ = fs::remove_file(&tmp);
        assert_eq!(cfg.home_assistant.url, "http://127.0.0.1:8123");
        assert_eq!(cfg.home_assistant.entity_id, "light.test");
        assert_eq!(cfg.screen.output_name, "DP-1");
    }
}
