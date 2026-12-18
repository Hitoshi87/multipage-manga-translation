mod export_job;
mod mmt_worker;

use export_job::Jobs;
use serde_json::{json, Value};
use std::path::PathBuf;
use tauri::{AppHandle, Manager, State};

async fn worker(value: Value) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || mmt_worker::request(&value))
        .await
        .map_err(|e| e.to_string())?
}

fn job_root(app: &AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_local_data_dir()
        .map(|dir| dir.join("jobs"))
        .map_err(|e| e.to_string())
}

#[tauri::command]
async fn open_project(project: String) -> Result<Value, String> {
    worker(json!({"operation":"translation_output_desktop_project", "project":project})).await
}

#[tauri::command]
async fn preflight_export(
    project: String,
    page_ids: Vec<String>,
    render: Value,
) -> Result<Value, String> {
    worker(
        json!({"operation":"translation_output_preflight", "project":project,
        "page_ids":page_ids, "render":render, "editable_only":true}),
    )
    .await
}

#[tauri::command]
async fn start_export(
    app: AppHandle,
    jobs: State<'_, Jobs>,
    config: Value,
) -> Result<String, String> {
    worker(
        json!({"operation":"translation_output_preflight", "project":config["project"],
        "page_ids":config["page_ids"], "render":config["render"], "editable_only":true}),
    )
    .await?;
    jobs.start(&job_root(&app)?, config)
}

#[tauri::command]
fn cancel_export(app: AppHandle, jobs: State<'_, Jobs>, job_id: String) -> Result<(), String> {
    jobs.cancel(&job_root(&app)?, &job_id)
}

#[tauri::command]
fn resume_export(app: AppHandle, jobs: State<'_, Jobs>, job_id: String) -> Result<(), String> {
    jobs.resume(&job_root(&app)?, &job_id)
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
        .invoke_handler(tauri::generate_handler![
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
