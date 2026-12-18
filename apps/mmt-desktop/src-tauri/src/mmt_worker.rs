use serde_json::Value;
use std::{fs, path::PathBuf, process::Command};

pub fn root() -> PathBuf {
    std::env::var_os("MMT_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../.."))
}

pub fn python() -> Command {
    let root = root();
    let python = if cfg!(windows) {
        ".venv/Scripts/python.exe"
    } else {
        ".venv/bin/python"
    };
    let mut command = Command::new(root.join(python));
    command.current_dir(root);
    command
}

pub fn request(value: &Value) -> Result<Value, String> {
    let folder = tempfile::tempdir().map_err(|e| e.to_string())?;
    let request = folder.path().join("request.json");
    let response = folder.path().join("response.json");
    fs::write(&request, value.to_string()).map_err(|e| e.to_string())?;
    let output = python()
        .env("MTA_WORKER_INNER", "1")
        .arg(root().join("manga_typesetter.py"))
        .arg("--request")
        .arg(&request)
        .arg("--response")
        .arg(&response)
        .output()
        .map_err(|e| e.to_string())?;
    let raw = fs::read(response)
        .map_err(|_| format!("Worker MMT: {}", String::from_utf8_lossy(&output.stderr)))?;
    let envelope: Value = serde_json::from_slice(&raw).map_err(|e| e.to_string())?;
    if envelope["ok"] == true {
        Ok(envelope["result"].clone())
    } else {
        Err(envelope["error"]
            .as_str()
            .unwrap_or("Worker MMT gặp lỗi")
            .to_string())
    }
}
