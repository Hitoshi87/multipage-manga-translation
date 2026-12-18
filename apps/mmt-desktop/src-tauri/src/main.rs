mod export_job;
mod mmt_worker;

use export_job::Jobs;
use serde_json::{json, Value};
use std::{fs, path::PathBuf, sync::Mutex};
use tauri::{AppHandle, Manager, State};

#[derive(Default)]
struct RuntimeOverride(Mutex<Option<PathBuf>>);

fn runtime_config_path(app: &AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_local_data_dir()
        .map(|dir| dir.join("runtime.json"))
        .map_err(|e| e.to_string())
}

fn load_saved_override(app: &AppHandle) -> Option<PathBuf> {
    let file = runtime_config_path(app).ok()?;
    let raw = fs::read(file).ok()?;
    let parsed: Value = serde_json::from_slice(&raw).ok()?;
    let text = parsed["root"].as_str()?.trim();
    if text.is_empty() {
        None
    } else {
        Some(PathBuf::from(text))
    }
}

fn resolved_runtime(runtime: &State<'_, RuntimeOverride>) -> mmt_worker::RuntimeRoot {
    let saved = runtime.0.lock().ok().and_then(|g| g.clone());
    mmt_worker::resolve_root(saved.as_deref())
}

async fn worker(root: PathBuf, value: Value) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || mmt_worker::request_at(&root, &value))
        .await
        .map_err(|e| e.to_string())?
}

fn job_root(app: &AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_local_data_dir()
        .map(|dir| dir.join("jobs"))
        .map_err(|e| e.to_string())
}

async fn inspect_full(
    resolved: mmt_worker::RuntimeRoot,
    fonts: Option<Vec<String>>,
) -> Result<Value, String> {
    let mut report = mmt_worker::inspect_runtime(&resolved);
    if report["python_ok"] == true && report["entrypoint_ok"] == true {
        let req = json!({
            "operation": "desktop_environment",
            "fonts": fonts.unwrap_or_default(),
        });
        match worker(resolved.path.clone(), req).await {
            Ok(detail) => {
                if let Some(obj) = report.as_object_mut() {
                    if let Some(missing) = detail["missing"].as_array() {
                        let list = obj["missing"].as_array_mut().unwrap();
                        for item in missing {
                            if !list.contains(item) {
                                list.push(item.clone());
                            }
                        }
                    }
                    if let Some(warnings) = detail["warnings"].as_array() {
                        let list = obj["warnings"].as_array_mut().unwrap();
                        for item in warnings {
                            if !list.contains(item) {
                                list.push(item.clone());
                            }
                        }
                    }
                    obj.insert("engines_ready".into(), detail["engines_ready"].clone());
                    obj.insert("engines_total".into(), detail["engines_total"].clone());
                    obj.insert("doctor".into(), detail["doctor"].clone());
                    let all_ok = obj["missing"].as_array().map(|m| m.is_empty()).unwrap_or(false)
                        && detail["ready"] != false;
                    obj.insert("ready".into(), json!(all_ok));
                }
            }
            Err(err) => {
                if let Some(obj) = report.as_object_mut() {
                    obj["missing"]
                        .as_array_mut()
                        .unwrap()
                        .push(json!(format!("Worker không phản hồi: {err}")));
                    obj.insert("ready".into(), json!(false));
                }
            }
        }
    }
    Ok(report)
}

#[tauri::command]
async fn check_environment(
    runtime: State<'_, RuntimeOverride>,
    fonts: Option<Vec<String>>,
) -> Result<Value, String> {
    inspect_full(resolved_runtime(&runtime), fonts).await
}

#[tauri::command]
async fn set_runtime_root(
    app: AppHandle,
    runtime: State<'_, RuntimeOverride>,
    path: Option<String>,
    fonts: Option<Vec<String>>,
) -> Result<Value, String> {
    let file = runtime_config_path(&app)?;
    let trimmed = path.as_deref().map(str::trim).unwrap_or("");
    if trimmed.is_empty() {
        let _ = fs::remove_file(&file);
        if let Ok(mut slot) = runtime.0.lock() {
            *slot = None;
        }
    } else {
        let dir = PathBuf::from(trimmed);
        if !dir.is_dir() {
            return Err(format!("Thư mục runtime không tồn tại: {}", dir.display()));
        }
        if let Some(parent) = file.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        fs::write(&file, json!({"root": dir.to_string_lossy()}).to_string())
            .map_err(|e| e.to_string())?;
        if let Ok(mut slot) = runtime.0.lock() {
            *slot = Some(dir);
        }
    }
    inspect_full(resolved_runtime(&runtime), fonts).await
}

#[tauri::command]
async fn open_project(
    runtime: State<'_, RuntimeOverride>,
    project: String,
) -> Result<Value, String> {
    let root = resolved_runtime(&runtime).path;
    worker(
        root,
        json!({"operation":"translation_output_desktop_project", "project":project}),
    )
    .await
}

#[tauri::command]
async fn preflight_export(
    runtime: State<'_, RuntimeOverride>,
    project: String,
    page_ids: Vec<String>,
    render: Value,
) -> Result<Value, String> {
    let root = resolved_runtime(&runtime).path;
    worker(
        root,
        json!({"operation":"translation_output_preflight", "project":project,
        "page_ids":page_ids, "render":render, "editable_only":true}),
    )
    .await
}

#[tauri::command]
async fn start_export(
    app: AppHandle,
    jobs: State<'_, Jobs>,
    runtime: State<'_, RuntimeOverride>,
    config: Value,
) -> Result<String, String> {
    let root = resolved_runtime(&runtime).path;
    worker(
        root.clone(),
        json!({"operation":"translation_output_preflight", "project":config["project"],
        "page_ids":config["page_ids"], "render":config["render"], "editable_only":true}),
    )
    .await?;
    jobs.start_at(&job_root(&app)?, config, &root)
}

#[tauri::command]
fn cancel_export(app: AppHandle, jobs: State<'_, Jobs>, job_id: String) -> Result<(), String> {
    jobs.cancel(&job_root(&app)?, &job_id)
}

#[tauri::command]
fn resume_export(
    app: AppHandle,
    jobs: State<'_, Jobs>,
    runtime: State<'_, RuntimeOverride>,
    job_id: String,
) -> Result<(), String> {
    let root = resolved_runtime(&runtime).path;
    jobs.resume_at(&job_root(&app)?, &job_id, &root)
}

#[tauri::command]
fn read_export_status(
    app: AppHandle,
    jobs: State<'_, Jobs>,
    job_id: String,
) -> Result<Value, String> {
    jobs.status(&job_root(&app)?, &job_id)
}

fn main() {
    let app = tauri::Builder::default()
        .manage(Jobs::default())
        .manage(RuntimeOverride::default())
        .setup(|app| {
            if let Some(saved) = load_saved_override(app.handle()) {
                if let Ok(mut slot) = app.state::<RuntimeOverride>().0.lock() {
                    *slot = Some(saved);
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            check_environment,
            set_runtime_root,
            open_project,
            preflight_export,
            start_export,
            cancel_export,
            resume_export,
            read_export_status
        ])
        .build(tauri::generate_context!())
        .expect("Không thể mở MMT Desktop");
    app.run(|handle, event| {
        if let tauri::RunEvent::Exit = event {
            if let Ok(base) = job_root(handle) {
                handle.state::<Jobs>().cancel_active(&base);
            }
        }
    });
}
