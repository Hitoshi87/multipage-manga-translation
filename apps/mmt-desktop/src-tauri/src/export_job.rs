use crate::mmt_worker;
use fs2::FileExt;
use serde_json::{json, Value};
use std::{
    fs::{self, File, OpenOptions},
    path::{Path, PathBuf},
    process::{Child, Stdio},
    sync::Mutex,
};

#[derive(Default)]
pub struct Jobs(Mutex<Option<(String, Child)>>);

fn path(base: &Path, id: &str) -> Result<PathBuf, String> {
    if id.len() < 6 || id.len() > 40 || !id.bytes().all(|c| c.is_ascii_alphanumeric()) {
        return Err("Mã lượt xuất không hợp lệ".into());
    }
    let folder = base.join(id);
    if !folder.join("job.json").is_file() {
        return Err("Không tìm thấy lượt xuất".into());
    }
    Ok(folder)
}

fn read(file: &Path) -> Result<Value, String> {
    let bytes = fs::read(file).map_err(|e| e.to_string())?;
    serde_json::from_slice(&bytes).map_err(|e| e.to_string())
}

fn lease(folder: &Path) -> Result<Option<File>, String> {
    let file = OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(folder.join("job.lock"))
        .map_err(|e| e.to_string())?;
    match file.try_lock_exclusive() {
        Ok(()) => Ok(Some(file)),
        Err(err) if err.raw_os_error() == fs2::lock_contended_error().raw_os_error() => Ok(None),
        Err(err) => Err(err.to_string()),
    }
}

impl Jobs {
    pub fn start(&self, base: &Path, config: Value) -> Result<String, String> {
        self.start_at(base, config, &mmt_worker::root())
    }

    pub fn start_at(&self, base: &Path, config: Value, root: &Path) -> Result<String, String> {
        fs::create_dir_all(base).map_err(|e| e.to_string())?;
        let folder = tempfile::Builder::new()
            .prefix("export")
            .tempdir_in(base)
            .map_err(|e| e.to_string())?;
        let name = folder
            .path()
            .file_name()
            .unwrap()
            .to_string_lossy()
            .into_owned();
        fs::write(folder.path().join("job.json"), config.to_string()).map_err(|e| e.to_string())?;
        self.launch(folder.path(), &name, root)?;
        let _persisted_path = folder.keep();
        Ok(name)
    }

    pub fn resume(&self, base: &Path, id: &str) -> Result<(), String> {
        self.resume_at(base, id, &mmt_worker::root())
    }

    pub fn resume_at(&self, base: &Path, id: &str, root: &Path) -> Result<(), String> {
        self.launch(&path(base, id)?, id, root)
    }

    fn launch(&self, folder: &Path, id: &str, root: &Path) -> Result<(), String> {
        let mut slot = self.0.lock().map_err(|e| e.to_string())?;
        if let Some((_, child)) = slot.as_mut() {
            if child.try_wait().map_err(|e| e.to_string())?.is_none() {
                return Err("Đã có lượt xuất đang chạy".into());
            }
        }
        let lock = lease(folder)?.ok_or("Lượt xuất này vẫn đang chạy")?;
        match fs::remove_file(folder.join("cancel")) {
            Ok(()) => {}
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => {}
            Err(err) => return Err(err.to_string()),
        }
        let log = File::create(folder.join("worker.log")).map_err(|e| e.to_string())?;
        let stderr = log.try_clone().map_err(|e| e.to_string())?;
        drop(lock);
        let child = mmt_worker::python_at(root)
            .args(["-m", "manga_ai.desktop_export"])
            .arg(folder.join("job.json"))
            .stdin(Stdio::null())
            .stdout(log)
            .stderr(stderr)
            .spawn()
            .map_err(|e| e.to_string())?;
        *slot = Some((id.into(), child));
        Ok(())
    }

    pub fn cancel(&self, base: &Path, id: &str) -> Result<(), String> {
        fs::write(path(base, id)?.join("cancel"), b"cancel").map_err(|e| e.to_string())
    }

    pub fn cancel_active(&self, base: &Path) {
        if let Ok(mut slot) = self.0.lock() {
            if let Some((active, child)) = slot.as_mut() {
                if child.try_wait().ok().flatten().is_none() {
                    let _ = fs::write(base.join(active).join("cancel"), b"cancel");
                }
            }
        }
    }

    pub fn status(&self, base: &Path, id: &str) -> Result<Value, String> {
        let folder = path(base, id)?;
        let mut slot = self.0.lock().map_err(|e| e.to_string())?;
        let child_running = if let Some((active, child)) = slot.as_mut() {
            active == id && child.try_wait().map_err(|e| e.to_string())?.is_none()
        } else {
            false
        };
        let running = child_running || lease(&folder)?.is_none();
        let file = folder.join("status.json");
        let mut status = if file.is_file() {
            read(&file)?
        } else {
            json!({"state":"starting"})
        };
        if running && !matches!(status["state"].as_str(), Some("running" | "starting")) {
            status["state"] = json!("starting");
        } else if !running && matches!(status["state"].as_str(), Some("running" | "starting")) {
            status["state"] = json!("interrupted");
            if status["reason"].is_null() {
                if let Ok(log_text) = fs::read_to_string(folder.join("worker.log")) {
                    let tail = log_text.trim();
                    if !tail.is_empty() {
                        let snippet: String = tail.chars().rev().take(300).collect::<String>().chars().rev().collect();
                        status["reason"] = json!(snippet);
                    }
                }
            }
        }
        status["running"] = json!(running);
        Ok(status)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn interrupted_status_can_be_read_by_a_new_instance() {
        let root = tempfile::tempdir().unwrap();
        let id = "export123";
        let folder = root.path().join(id);
        fs::create_dir(&folder).unwrap();
        fs::write(folder.join("job.json"), b"{}").unwrap();
        fs::write(
            folder.join("status.json"),
            br#"{"state":"running","pages":{}}"#,
        )
        .unwrap();

        let active = lease(&folder).unwrap().unwrap();
        let jobs = Jobs::default();
        assert_eq!(jobs.status(root.path(), id).unwrap()["running"], true);
        assert!(jobs.resume(root.path(), id).is_err());
        jobs.cancel(root.path(), id).unwrap();
        assert!(folder.join("cancel").exists());

        drop(active);
        let status = Jobs::default().status(root.path(), id).unwrap();
        assert_eq!(status["state"], "interrupted");
        assert_eq!(status["running"], false);
    }

    #[test]
    fn job_id_cannot_escape_the_job_directory() {
        let root = tempfile::tempdir().unwrap();
        assert!(path(root.path(), "../export123").is_err());
        assert!(path(root.path(), "/export123").is_err());
    }

    #[test]
    #[ignore = "requires Photoshop and MMT_NATIVE_TEST_JOB pointing to a disposable project"]
    fn native_export_via_worker() {
        use std::{
            thread,
            time::{Duration, Instant},
        };

        let config_path = std::env::var_os("MMT_NATIVE_TEST_JOB").expect("MMT_NATIVE_TEST_JOB");
        let config = read(Path::new(&config_path)).unwrap();
        let project = mmt_worker::request(&json!({
            "operation":"translation_output_desktop_project", "project":config["project"],
        }))
        .unwrap();
        assert!(!project["pages"].as_array().unwrap().is_empty());
        mmt_worker::request(&json!({
            "operation":"translation_output_preflight", "project":config["project"],
            "page_ids":config["page_ids"], "render":config["render"], "editable_only":true,
        }))
        .unwrap();
        let root = tempfile::tempdir().unwrap();
        let jobs = Jobs::default();
        let id = jobs.start(root.path(), config.clone()).unwrap();
        let deadline = Instant::now() + Duration::from_secs(90);
        loop {
            let status = jobs.status(root.path(), &id).unwrap();
            if status["running"] == false {
                assert_eq!(status["state"], "complete", "{status}");
                for page in config["page_ids"].as_array().unwrap() {
                    let receipt = &status["pages"][page.as_str().unwrap()];
                    assert_eq!(receipt["state"], "verified");
                    for format in config["render"]["formats"].as_array().unwrap() {
                        assert_eq!(
                            receipt["native_checks"][format.as_str().unwrap()]["mode"],
                            "type_layers"
                        );
                    }
                }
                break;
            }
            assert!(Instant::now() < deadline, "Timed out with state {status}");
            thread::sleep(Duration::from_millis(100));
        }
    }
}
