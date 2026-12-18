use serde_json::{json, Value};
use std::{
    fs,
    path::{Path, PathBuf},
    process::Command,
};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RuntimeRoot {
    pub path: PathBuf,
    pub source: &'static str,
}

pub fn python_bin(root: &Path) -> PathBuf {
    if cfg!(windows) {
        root.join(".venv/Scripts/python.exe")
    } else {
        root.join(".venv/bin/python")
    }
}

fn has_entrypoint(dir: &Path) -> bool {
    dir.join("manga_typesetter.py").is_file()
}

pub fn resolve_root_with(
    override_root: Option<&Path>,
    env_root: Option<&Path>,
    exe_path: Option<&Path>,
    compile_root: &Path,
) -> RuntimeRoot {
    if let Some(dir) = override_root {
        if !dir.as_os_str().is_empty() {
            return RuntimeRoot {
                path: dir.to_path_buf(),
                source: "override",
            };
        }
    }
    if let Some(dir) = env_root {
        if !dir.as_os_str().is_empty() {
            return RuntimeRoot {
                path: dir.to_path_buf(),
                source: "env",
            };
        }
    }
    if let Some(exe) = exe_path.and_then(Path::parent) {
        let bundled = [exe.join("../Resources/mmt"), exe.join("mmt")];
        for cand in bundled {
            if has_entrypoint(&cand) {
                return RuntimeRoot {
                    path: cand,
                    source: "bundled",
                };
            }
        }
        let mut cursor = Some(exe);
        for _ in 0..5 {
            if let Some(dir) = cursor {
                if has_entrypoint(dir) {
                    return RuntimeRoot {
                        path: dir.to_path_buf(),
                        source: "adjacent",
                    };
                }
                cursor = dir.parent();
            }
        }
    }
    RuntimeRoot {
        path: compile_root.to_path_buf(),
        source: "repo_fallback",
    }
}

pub fn resolve_root(override_root: Option<&Path>) -> RuntimeRoot {
    let env_root = std::env::var_os("MMT_ROOT").map(PathBuf::from);
    let exe_path = std::env::current_exe().ok();
    let compile_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..");
    resolve_root_with(
        override_root,
        env_root.as_deref(),
        exe_path.as_deref(),
        &compile_root,
    )
}

pub fn root() -> PathBuf {
    resolve_root(None).path
}

pub fn python_at(root: &Path) -> Command {
    let mut command = Command::new(python_bin(root));
    command.current_dir(root);
    command
}

pub fn discover_photoshop() -> Vec<String> {
    #[cfg(target_os = "macos")]
    {
        let mut found = Vec::new();
        if let Ok(entries) = fs::read_dir("/Applications") {
            for entry in entries.flatten() {
                let p = entry.path();
                let name = p
                    .file_name()
                    .and_then(|n| n.to_str())
                    .unwrap_or("")
                    .to_ascii_lowercase();
                if !name.contains("photoshop") {
                    continue;
                }
                if name.ends_with(".app") && p.is_dir() {
                    found.push(p.to_string_lossy().into_owned());
                } else if p.is_dir() {
                    if let Ok(sub) = fs::read_dir(&p) {
                        for child in sub.flatten() {
                            let cp = child.path();
                            let cname = cp
                                .file_name()
                                .and_then(|n| n.to_str())
                                .unwrap_or("")
                                .to_ascii_lowercase();
                            if cname.contains("photoshop") && cname.ends_with(".app") && cp.is_dir()
                            {
                                found.push(cp.to_string_lossy().into_owned());
                            }
                        }
                    }
                }
            }
        }
        found.sort();
        found.reverse();
        found
    }
    #[cfg(not(target_os = "macos"))]
    {
        Vec::new()
    }
}

pub fn inspect_runtime(resolved: &RuntimeRoot) -> Value {
    let root = &resolved.path;
    let root_exists = root.is_dir();
    let entrypoint = root.join("manga_typesetter.py");
    let entrypoint_ok = entrypoint.is_file();
    let python = python_bin(root);
    let python_ok = python.is_file();
    let photoshop_apps = discover_photoshop();
    let photoshop_ok = !photoshop_apps.is_empty();
    let mut missing = Vec::new();
    if !root_exists {
        missing.push(format!("Không thấy thư mục MMT tại {}", root.display()));
    } else {
        if !entrypoint_ok {
            missing.push(format!(
                "Thiếu manga_typesetter.py tại {}",
                entrypoint.display()
            ));
        }
        if !python_ok {
            missing.push(format!("Thiếu Python .venv tại {}", python.display()));
        }
    }
    if cfg!(target_os = "macos") {
        if !photoshop_ok {
            missing.push("Chưa tìm thấy Adobe Photoshop trong /Applications".into());
        }
    } else {
        missing.push("Cầu nối xuất Photoshop hiện chỉ hỗ trợ macOS".into());
    }
    let ready = root_exists && entrypoint_ok && python_ok && photoshop_ok;
    json!({
        "root": root.to_string_lossy(),
        "source": resolved.source,
        "root_exists": root_exists,
        "entrypoint": entrypoint.to_string_lossy(),
        "entrypoint_ok": entrypoint_ok,
        "python": python.to_string_lossy(),
        "python_ok": python_ok,
        "photoshop_apps": photoshop_apps,
        "photoshop_ok": photoshop_ok,
        "missing": missing,
        "warnings": [],
        "ready": ready,
    })
}

pub fn request_at(root: &Path, value: &Value) -> Result<Value, String> {
    let py = python_bin(root);
    let entry = root.join("manga_typesetter.py");
    if !entry.is_file() {
        return Err(format!(
            "Thiếu manga_typesetter.py tại {}. Hãy đặt MMT_ROOT hoặc chọn lại thư mục runtime.",
            entry.display()
        ));
    }
    if !py.is_file() {
        return Err(format!(
            "Thiếu Python .venv tại {}. Hãy chạy bộ cài hoặc chọn lại thư mục runtime.",
            py.display()
        ));
    }
    let folder = tempfile::tempdir().map_err(|e| e.to_string())?;
    let request = folder.path().join("request.json");
    let response = folder.path().join("response.json");
    fs::write(&request, value.to_string()).map_err(|e| e.to_string())?;
    let output = python_at(root)
        .env("MTA_WORKER_INNER", "1")
        .arg(&entry)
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

pub fn request(value: &Value) -> Result<Value, String> {
    request_at(&root(), value)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resolve_root_precedence_and_missing_diagnostics() {
        let tmp = tempfile::tempdir().unwrap();
        let bundled_base = tmp.path().join("App.app/Contents");
        let exe = bundled_base.join("MacOS/mmt-desktop");
        let res = bundled_base.join("Resources/mmt");
        fs::create_dir_all(exe.parent().unwrap()).unwrap();
        fs::create_dir_all(&res).unwrap();
        fs::write(res.join("manga_typesetter.py"), b"").unwrap();
        let compile = tmp.path().join("compile_repo");
        let env_dir = tmp.path().join("env_repo");
        let ovr_dir = tmp.path().join("ovr_repo");

        assert_eq!(
            resolve_root_with(Some(&ovr_dir), Some(&env_dir), Some(&exe), &compile),
            RuntimeRoot {
                path: ovr_dir.clone(),
                source: "override"
            }
        );
        assert_eq!(
            resolve_root_with(None, Some(&env_dir), Some(&exe), &compile),
            RuntimeRoot {
                path: env_dir.clone(),
                source: "env"
            }
        );
        assert_eq!(
            resolve_root_with(None, None, Some(&exe), &compile),
            RuntimeRoot {
                path: exe.parent().unwrap().join("../Resources/mmt"),
                source: "bundled"
            }
        );
        let fallback = resolve_root_with(None, None, None, &compile);
        assert_eq!(fallback.source, "repo_fallback");
        let report = inspect_runtime(&fallback);
        assert_eq!(report["ready"], false);
        assert!(!report["missing"].as_array().unwrap().is_empty());
        let err = request_at(&compile, &json!({"operation": "doctor"})).unwrap_err();
        assert!(err.contains("manga_typesetter.py"));
    }
}
