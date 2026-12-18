export type Project = { project: string; pages: { page_id: string }[]; runs: { id: string }[] };
export type PageStatus = { state: string; reason?: string; files?: Record<string, string> };
export type Status = { state: string; running: boolean; current?: string; reason?: string; pages?: Record<string, PageStatus> };
export type EnvReport = {
  root: string;
  source: string;
  ready: boolean;
  missing?: string[];
  warnings?: string[];
  photoshop_apps?: string[];
  engines_ready?: number;
  engines_total?: number;
};
export type InvokeFn = <T = unknown>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
export type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
export type TimerLike = {
  setInterval: (fn: () => void, ms: number) => number;
  clearInterval: (id: number) => void;
};

export const DEFAULT_RENDER = JSON.stringify({
  version: 1, formats: ['pdf'], pdfLayers: true, previewOnly: false,
  engine: { id: 'baseline', version: 'baseline-1' }, color: 0, alreadyClean: false,
  typography: {
    fonts: { dialogue: 'ArialMT', box: 'ArialMT', shout: 'ArialMT' }, font: 'ArialMT',
    automatic: true, uppercase: false, min: 12, max: 36, autoLayout: true,
    sizePolicy: 'uniform', standardSize: 18, leading: 1.3, autoLeading: true,
  },
}, null, 2);

export function projectDisplayName(path: string): string {
  const parts = String(path || '').split(/[/\\]+/).filter(Boolean);
  if (parts.length >= 2) return parts.slice(-2).join('/');
  return parts[0] ?? String(path || '');
}

export function mountApp(
  doc: Document,
  invoke: InvokeFn,
  storage: StorageLike,
  timers: TimerLike = window,
) {
  function get<T extends HTMLElement>(id: string): T {
    return doc.getElementById(id) as T;
  }
  function maybe<T extends HTMLElement>(id: string): T | null {
    return doc.getElementById(id) as T | null;
  }

  const openForm = get<HTMLFormElement>('open');
  const projectInput = get<HTMLInputElement>('project');
  const sourceInput = get<HTMLInputElement>('source');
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
  const exportTarget = maybe<HTMLElement>('exportTarget');
  const envPanel = maybe<HTMLDetailsElement>('envPanel');
  const envSummary = maybe<HTMLElement>('envSummary');
  const envIssues = maybe<HTMLElement>('envIssues');
  const runtimeRootInput = maybe<HTMLInputElement>('runtimeRoot');
  const saveRuntimeBtn = maybe<HTMLButtonElement>('saveRuntime');
  const checkEnvBtn = maybe<HTMLButtonElement>('checkEnv');

  let project: Project | undefined;
  let loadedProjectInput = '';
  let openSeq = 0;
  let job = storage.getItem('job');
  let jobRunning = false;
  let working = false;
  let polling = false;
  let pollTimer: number | undefined;

  function schedulePoll() {
    if (pollTimer !== undefined || !job) return;
    pollTimer = timers.setInterval(() => { void refresh(); }, 1200);
  }

  function stopPoll() {
    if (pollTimer !== undefined) {
      timers.clearInterval(pollTimer);
      pollTimer = undefined;
    }
  }

  function hasValidLoadedProject(): boolean {
    return Boolean(project && projectInput.value === loadedProjectInput && projectInput.value === project.project);
  }

  function syncButtons() {
    const valid = hasValidLoadedProject();
    check.disabled = !valid;
    start.disabled = !valid || !runInput.value || jobRunning;
  }

  function setTargetBadge(loaded?: Project) {
    if (!exportTarget) return;
    if (loaded) {
      exportTarget.textContent = 'Sẽ xuất: ' + projectDisplayName(loaded.project);
      exportTarget.setAttribute('title', loaded.project);
      exportTarget.dataset.loaded = 'true';
    } else {
      exportTarget.textContent = 'Chưa mở project';
      exportTarget.removeAttribute('title');
      delete exportTarget.dataset.loaded;
    }
  }

  function clearProject() {
    project = undefined;
    loadedProjectInput = '';
    runInput.replaceChildren();
    pages.replaceChildren(doc.createTextNode('Mở project để chọn trang.'));
    setTargetBadge(undefined);
    syncButtons();
  }

  renderInput.value = storage.getItem('render') ?? DEFAULT_RENDER;
  projectInput.value = storage.getItem('project') ?? '';
  sourceInput.value = storage.getItem('source') ?? '';

  function configuredFonts(): string[] {
    try {
      const parsed = JSON.parse(renderInput.value) as { typography?: { fonts?: Record<string, unknown>; font?: unknown } };
      const fonts = parsed?.typography?.fonts ?? {};
      const out = new Set<string>();
      for (const key of ['dialogue', 'box', 'shout']) {
        const v = fonts[key];
        if (typeof v === 'string' && v.trim()) out.add(v.trim());
      }
      if (typeof parsed?.typography?.font === 'string' && parsed.typography.font.trim()) {
        out.add(parsed.typography.font.trim());
      }
      return Array.from(out);
    } catch {
      return [];
    }
  }

  function renderEnv(report: EnvReport) {
    const section = envPanel?.parentElement ?? null;
    if (section) section.dataset.ready = report.ready ? 'true' : 'false';
    if (runtimeRootInput && runtimeRootInput.value === '' && report.root) {
      runtimeRootInput.placeholder = report.root;
    }
    if (envSummary) {
      const ps = report.photoshop_apps?.length ? 'Photoshop OK' : 'Chưa thấy Photoshop';
      const eng = typeof report.engines_ready === 'number' && typeof report.engines_total === 'number'
        ? ` · ${report.engines_ready}/${report.engines_total} engine` : '';
      envSummary.textContent = report.ready
        ? `Sẵn sàng (${report.source}) · ${ps}${eng}`
        : `Thiếu ${(report.missing ?? []).length || 1} thành phần (${report.source})`;
    }
    if (envIssues) {
      const lines = [
        ...(report.missing ?? []).map(item => 'Thiếu: ' + item),
        ...(report.warnings ?? []).map(item => 'Lưu ý: ' + item),
      ];
      envIssues.replaceChildren(...lines.map(text => {
        const li = doc.createElement('li');
        li.textContent = text;
        return li;
      }));
    }
    if (envPanel && !report.ready) {
      envPanel.open = true;
    }
  }

  async function refreshEnv() {
    if (!envSummary) return;
    try {
      const report = await invoke<EnvReport>('check_environment', { fonts: configuredFonts() });
      renderEnv(report);
    } catch (error) {
      envSummary.textContent = 'Không kiểm tra được môi trường: ' + String(error);
    }
  }

  function selection() {
    if (!hasValidLoadedProject() || !project) {
      throw new Error('Project trong ô đường dẫn chưa được mở thành công. Hãy bấm Mở trước.');
    }
    if (!runInput.value) throw new Error('Cần mở một project có lượt dịch.');
    const pageIds = Array.from(pages.querySelectorAll<HTMLInputElement>('input:checked'), input => input.value);
    if (!pageIds.length) throw new Error('Chọn ít nhất một trang.');
    const render = JSON.parse(renderInput.value);
    storage.setItem('render', renderInput.value);
    return { project: project.project, pageIds, render };
  }

  async function refresh() {
    if (!job || polling) return;
    polling = true;
    const id = job;
    try {
      const data = await invoke<Status>('read_export_status', { jobId: id });
      if (job !== id) return;
      const labels: Record<string, string> = {
        starting: 'Đang khởi động', running: 'Đang xuất', cancelled: 'Đã dừng',
        complete: 'Đã xác minh', attention: 'Cần xử lý', failed: 'Xuất thất bại',
        interrupted: 'Đã gián đoạn', verified: 'Đã xác minh', draft_review: 'Bản nháp chờ rà',
        incomplete: 'Thiếu dữ liệu', ready: 'Sẵn sàng',
      };
      get('status').textContent = [labels[data.state] ?? data.state, data.current, data.reason].filter(Boolean).join(' · ');
      get('results').replaceChildren(...Object.entries(data.pages ?? {}).map(([page, row]) => {
        const li = doc.createElement('li');
        li.textContent = [page, labels[row.state] ?? row.state, row.reason, ...Object.values(row.files ?? {})]
          .filter(Boolean).join(' · ');
        return li;
      }));
      jobRunning = Boolean(data.running);
      cancel.disabled = !jobRunning;
      resume.disabled = jobRunning || data.state === 'complete';
      syncButtons();
      if (jobRunning || data.state === 'running' || data.state === 'starting') {
        schedulePoll();
      } else {
        stopPoll();
      }
    } catch (error) {
      stopPoll();
      const errText = String(error);
      if (errText.includes('Không tìm thấy lượt xuất')) {
        job = null;
        jobRunning = false;
        storage.removeItem('job');
        cancel.disabled = resume.disabled = true;
        syncButtons();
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

  async function openCurrentProject() {
    openSeq += 1;
    const seq = openSeq;
    const requested = projectInput.value;
    clearProject();
    message.textContent = '';
    try {
      const opened = await invoke<Project>('open_project', { project: requested });
      if (seq !== openSeq || projectInput.value !== requested) return;
      project = opened;
      projectInput.value = opened.project;
      loadedProjectInput = opened.project;
      storage.setItem('project', opened.project);
      runInput.replaceChildren(...opened.runs.slice().reverse().map(run => {
        const opt = doc.createElement('option');
        opt.value = run.id;
        opt.textContent = run.id;
        return opt;
      }));
      pages.replaceChildren(...opened.pages.map(page => {
        const label = doc.createElement('label');
        const input = doc.createElement('input');
        input.type = 'checkbox';
        input.value = page.page_id;
        label.append(input, doc.createTextNode(page.page_id));
        return label;
      }));
      setTargetBadge(opened);
      syncButtons();
      if (job) {
        await refresh();
      }
    } catch (error) {
      if (seq !== openSeq) return;
      clearProject();
      message.textContent = String(error);
    }
  }

  projectInput.oninput = () => {
    openSeq += 1;
    if (project && projectInput.value !== loadedProjectInput) {
      clearProject();
      message.textContent = 'Đường dẫn đã thay đổi — bấm Mở để nạp project mới.';
    }
  };
  runInput.onchange = () => { syncButtons(); };

  openForm.onsubmit = event => {
    event.preventDefault();
    void openCurrentProject();
  };
  get('all').onclick = () => {
    const inputs = Array.from(pages.querySelectorAll<HTMLInputElement>('input'));
    const checked = inputs.every(input => input.checked);
    inputs.forEach(input => { input.checked = !checked; });
  };
  check.onclick = () => void action(async () => {
    if (!hasValidLoadedProject()) {
      syncButtons();
      throw new Error('Project trong ô đường dẫn chưa được mở thành công. Hãy bấm Mở trước.');
    }
    const result = await invoke<{ recoverable: string[] }>('preflight_export', selection());
    message.textContent = result.recoverable.length
      ? 'Trang có lượt công bố dở · ' + result.recoverable.join(', ') : 'Ổ đích sẵn sàng để xuất.';
  });
  start.onclick = () => void action(async () => {
    if (start.disabled || !hasValidLoadedProject()) {
      syncButtons();
      throw new Error('Chưa có project hợp lệ để xuất. Hãy bấm Mở trước.');
    }
    const selected = selection();
    const sourceDir = sourceInput.value;
    storage.setItem('source', sourceDir);
    job = await invoke<string>('start_export', {
      config: {
        project: selected.project, page_ids: selected.pageIds, render: selected.render,
        run_id: runInput.value, source_dir: sourceDir,
        allow_hidden_draft: allowHidden.checked, review_draft: reviewDraft.checked,
      },
    });
    storage.setItem('job', job);
    schedulePoll();
    await refresh();
  });
  cancel.onclick = () => void action(async () => {
    if (job) await invoke('cancel_export', { jobId: job });
    message.textContent = 'Đã yêu cầu dừng.';
  });
  resume.onclick = () => void action(async () => {
    if (job) await invoke('resume_export', { jobId: job });
    schedulePoll();
    await refresh();
  });
  if (saveRuntimeBtn && runtimeRootInput) {
    saveRuntimeBtn.onclick = () => void action(async () => {
      const value = runtimeRootInput.value.trim();
      const report = await invoke<EnvReport>('set_runtime_root', {
        path: value ? value : null,
        fonts: configuredFonts(),
      });
      renderEnv(report);
      message.textContent = value ? 'Đã lưu đường dẫn runtime MMT.' : 'Đã chuyển runtime MMT về chế độ tự dò.';
    });
  }
  if (checkEnvBtn) {
    checkEnvBtn.onclick = () => void action(async () => { await refreshEnv(); });
  }

  cancel.disabled = resume.disabled = true;
  clearProject();
  void refresh();
  void refreshEnv();

  return {
    openCurrentProject,
    clearProject,
    selection,
    refresh,
    refreshEnv,
    getLoadedProject: () => project,
  };
}
