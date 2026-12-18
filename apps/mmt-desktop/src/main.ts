import { invoke } from '@tauri-apps/api/core';
import './style.css';

type Project = {project: string; pages: {page_id: string}[]; runs: {id: string}[]};
type PageStatus = {state: string; reason?: string; files?: Record<string, string>};
type Status = {state: string; running: boolean; current?: string; reason?: string; pages?: Record<string, PageStatus>};

function get<T extends HTMLElement>(id: string): T {
  return document.getElementById(id) as T;
}

const projectInput = get<HTMLInputElement>('project');
const runInput = get<HTMLSelectElement>('run');
const renderInput = get<HTMLTextAreaElement>('render');
const pages = get('pages');
const message = get('message');
const start = get<HTMLButtonElement>('start');
const check = get<HTMLButtonElement>('check');
const cancel = get<HTMLButtonElement>('cancel');
const resume = get<HTMLButtonElement>('resume');
const allowHidden = get<HTMLInputElement>('allowHidden');
const reviewDraft = get<HTMLInputElement>('reviewDraft');
let project: Project | undefined;
let job = localStorage.getItem('job');
let working = false;
let polling = false;
let pollTimer: number | undefined;

function schedulePoll() {
  if (pollTimer !== undefined || !job) return;
  pollTimer = window.setInterval(() => { void refresh(); }, 1200);
}

function stopPoll() {
  if (pollTimer !== undefined) {
    window.clearInterval(pollTimer);
    pollTimer = undefined;
  }
}

renderInput.value = localStorage.getItem('render') ?? JSON.stringify({
  version: 1, formats: ['pdf'], pdfLayers: true, previewOnly: false,
  engine: {id: 'baseline', version: 'baseline-1'}, color: 0, alreadyClean: false,
  typography: {
    fonts: {dialogue: 'ArialMT', box: 'ArialMT', shout: 'ArialMT'}, font: 'ArialMT',
    automatic: true, uppercase: false, min: 12, max: 36, autoLayout: true,
    sizePolicy: 'uniform', standardSize: 18, leading: 1.3, autoLeading: true
  }
}, null, 2);
projectInput.value = localStorage.getItem('project') ?? '';
get<HTMLInputElement>('source').value = localStorage.getItem('source') ?? '';

function selection() {
  if (!project || !runInput.value) throw new Error('Cần mở một project có lượt dịch.');
  const pageIds = Array.from(pages.querySelectorAll<HTMLInputElement>('input:checked'), input => input.value);
  if (!pageIds.length) throw new Error('Chọn ít nhất một trang.');
  const render = JSON.parse(renderInput.value);
  localStorage.setItem('render', renderInput.value);
  return {project: project.project, pageIds, render};
}

async function refresh() {
  if (!job || polling) return;
  polling = true;
  const id = job;
  try {
    const data = await invoke<Status>('read_export_status', {jobId: id});
    if (job !== id) return;
    const labels: Record<string, string> = {
      starting:'Đang khởi động', running:'Đang xuất', cancelled:'Đã dừng',
      complete:'Đã xác minh', attention:'Cần xử lý', failed:'Xuất thất bại',
      interrupted:'Đã gián đoạn', verified:'Đã xác minh', draft_review:'Bản nháp chờ rà',
      incomplete:'Thiếu dữ liệu', ready:'Sẵn sàng'
    };
    get('status').textContent = [labels[data.state] ?? data.state, data.current, data.reason].filter(Boolean).join(' · ');
    get('results').replaceChildren(...Object.entries(data.pages ?? {}).map(([page, row]) => {
      const li = document.createElement('li');
      li.textContent = [page, labels[row.state] ?? row.state, row.reason, ...Object.values(row.files ?? {})]
        .filter(Boolean).join(' · ');
      return li;
    }));
    cancel.disabled = !data.running;
    resume.disabled = data.running || data.state === 'complete';
    start.disabled = data.running || !project;
    if (data.running || data.state === 'running' || data.state === 'starting') {
      schedulePoll();
    } else {
      stopPoll();
    }
  } catch (error) {
    stopPoll();
    const errText = String(error);
    if (errText.includes('Không tìm thấy lượt xuất')) {
      job = null;
      localStorage.removeItem('job');
      cancel.disabled = resume.disabled = true;
      start.disabled = !project;
      get('status').textContent = 'Chưa có lượt xuất.';
    } else {
      message.textContent = errText;
    }
  } finally { polling = false; }
}

async function action(operation: () => Promise<void>) {
  if (working) return;
  working = true;
  message.textContent = '';
  try { await operation(); } catch (error) { message.textContent = String(error); }
  finally { working = false; }
}

get<HTMLFormElement>('open').onsubmit = event => {
  event.preventDefault();
  void action(async () => {
    project = await invoke<Project>('open_project', { project: projectInput.value });
    localStorage.setItem('project', project.project);
    runInput.replaceChildren(...project.runs.slice().reverse().map(run => new Option(run.id, run.id)));
    pages.replaceChildren(...project.pages.map(page => {
      const label = document.createElement('label');
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.value = page.page_id;
      label.append(input, document.createTextNode(page.page_id));
      return label;
    }));
    check.disabled = false;
    if (job) {
      await refresh();
    } else {
      start.disabled = false;
    }
  });
};
get('all').onclick = () => {
  const inputs = Array.from(pages.querySelectorAll<HTMLInputElement>('input'));
  const checked = inputs.every(input => input.checked);
  inputs.forEach(input => { input.checked = !checked; });
};
get('check').onclick = () => void action(async () => {
  const result = await invoke<{recoverable: string[]}>('preflight_export', selection());
  message.textContent = result.recoverable.length
    ? 'Trang có lượt công bố dở · ' + result.recoverable.join(', ') : 'Ổ đích sẵn sàng để xuất.';
});
start.onclick = () => void action(async () => {
  const selected = selection();
  const sourceDir = get<HTMLInputElement>('source').value;
  localStorage.setItem('source', sourceDir);
  job = await invoke<string>('start_export', {config: {
    project: selected.project, page_ids: selected.pageIds, render: selected.render,
    run_id: runInput.value, source_dir: sourceDir,
    allow_hidden_draft: allowHidden.checked, review_draft: reviewDraft.checked
  }});
  localStorage.setItem('job', job);
  schedulePoll();
  await refresh();
});
cancel.onclick = () => void action(async () => {
  if (job) await invoke('cancel_export', {jobId:job});
  message.textContent = 'Đã yêu cầu dừng.';
});
resume.onclick = () => void action(async () => {
  if (job) await invoke('resume_export', {jobId:job});
  schedulePoll();
  await refresh();
});
check.disabled = start.disabled = cancel.disabled = resume.disabled = true;
void refresh();
