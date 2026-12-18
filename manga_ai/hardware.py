"""Conservative, capability-driven ONNX Runtime provider selection.

CoreML may assign only part of a graph and may use CPU, GPU or ANE. Availability
is not proof of hardware execution. Set MANGA_ACCEL=cpu to roll back.
"""

from .runtime.resources import sha256_file
import logging
import os
import platform
from pathlib import Path

LOG=logging.getLogger(__name__)
COREML_VALIDATED_MODELS=frozenset(('balloon','ctd','head'))
SESSION_REPORTS={}


class ResilientSession:
    def __init__(self, session, ort, path, options, model, accelerated):
        self._session=session;self._ort=ort;self._path=path;self._options=options;self._model=model;self._accelerated=accelerated

    def __getattr__(self, name):return getattr(self._session,name)

    def run(self, *args, **kwargs):
        try:return self._session.run(*args,**kwargs)
        except Exception as exc:
            if not self._accelerated:raise
            LOG.warning('%s accelerated inference failed; retrying on CPU',self._model,exc_info=True)
            # Drop the failed device session before allocating CPU weights.
            self._session=None
            self._session=self._ort.InferenceSession(str(self._path),sess_options=self._options,providers=['CPUExecutionProvider']);self._accelerated=False
            SESSION_REPORTS[self._model]={'requested':'accelerated','registered':self._session.get_providers(),'fallback':True,'reason':str(exc)[:2048]}
            return self._session.run(*args,**kwargs)


def select_providers(system, machine, available, model, policy='auto'):
    available=set(available);machine=machine.lower();system=system.lower();policy=policy.lower()
    if policy not in ('auto','cpu','coreml','cuda','mps'):raise ValueError('MANGA_ACCEL phải là auto, cpu, coreml, cuda hoặc mps')
    if policy=='cpu':return ['CPUExecutionProvider']
    if policy in ('coreml','mps'):
        # Only models validated on CoreML: forcing the rest through it makes
        # partitioned graphs + per-process recompiles slower than plain CPU.
        if 'CoreMLExecutionProvider' in available and model in COREML_VALIDATED_MODELS:
            return [('CoreMLExecutionProvider',{'ModelFormat':'MLProgram','MLComputeUnits':'ALL'}),'CPUExecutionProvider']
        return ['CPUExecutionProvider']
    if policy=='cuda':
        if 'CUDAExecutionProvider' in available:
            return ['CUDAExecutionProvider','CPUExecutionProvider']
        return ['CPUExecutionProvider']
    if system=='darwin' and machine in ('arm64','aarch64'):
        if 'CoreMLExecutionProvider' in available and model in COREML_VALIDATED_MODELS:
            return [('CoreMLExecutionProvider',{'ModelFormat':'MLProgram','MLComputeUnits':'ALL'}),'CPUExecutionProvider']
        return ['CPUExecutionProvider']
    if 'CUDAExecutionProvider' in available:
        return ['CUDAExecutionProvider','CPUExecutionProvider']
    return ['CPUExecutionProvider']


def get_torch_device(policy=None, *, allow_mps=False):
    if policy is None:
        policy=os.environ.get('MANGA_ACCEL','auto')
    policy=str(policy).lower()
    if policy=='cpu':return 'cpu'
    try:
        import torch
        if policy in ('cuda','auto') and torch.cuda.is_available():
            return 'cuda'
        if allow_mps and policy in ('mps','auto','coreml') and getattr(torch.backends, 'mps', None) and torch.backends.mps.is_available():
            return 'mps'
    except Exception:pass
    return 'cpu'


def runtime_info():
    import onnxruntime as ort
    system=platform.system();machine=platform.machine();available=ort.get_available_providers();policy=os.environ.get('MANGA_ACCEL','auto').lower()
    return {'system':system,'machine':machine,'available_onnx_providers':available,'policy':policy,
            'selection_by_model':{m:select_providers(system,machine,available,m,policy) for m in ('balloon','text','ctd','head','lama','koharu')},
            'note':'Provider registration does not prove execution on GPU/ANE; individual nodes may fall back.'}


_CUDA_PRELOADED=False
def _preload_cuda_libs():
    global _CUDA_PRELOADED
    if _CUDA_PRELOADED:return
    _CUDA_PRELOADED=True
    try:
        import sys, glob, ctypes
        prefix=sys.prefix
        libs=glob.glob(os.path.join(prefix,'lib','python*','site-packages','nvidia','*','lib','*.so*'))
        for lib in sorted(libs):
            # NVBLAS interposes CPU BLAS globally; when it has no CPU BLAS
            # configuration it can crash PyTorch/MAGI after ONNX initializes.
            # CUDA execution does not require preloading this optional shim.
            if os.path.basename(lib).lower().startswith('libnvblas'):continue
            try:ctypes.CDLL(lib,mode=ctypes.RTLD_GLOBAL)
            except Exception:pass
    except Exception:pass


_TOTAL_MEM_BYTES = None


def windows_memory():
    """Return total RAM, available RAM and current process working set in bytes."""
    import ctypes
    from ctypes import wintypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [('length', wintypes.DWORD), ('load', wintypes.DWORD)] + [
            (name, ctypes.c_ulonglong) for name in
            ('total', 'available', 'total_page', 'free_page', 'total_virtual', 'free_virtual', 'extended')]

    class ProcessCounters(ctypes.Structure):
        _fields_ = [('length', wintypes.DWORD), ('faults', wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in
            ('peak', 'working_set', 'peak_paged', 'paged', 'peak_nonpaged', 'nonpaged', 'pagefile', 'peak_pagefile')]

    status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
    counters = ProcessCounters(length=ctypes.sizeof(ProcessCounters))
    try:
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.GlobalMemoryStatusEx(ctypes.byref(status))
        get_counters = ctypes.windll.psapi.GetProcessMemoryInfo
        get_counters.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessCounters), wintypes.DWORD]
        get_counters(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.length)
    except (OSError, AttributeError):
        pass
    return status.total, status.available, counters.working_set


def total_physical_memory_bytes():
    """Return total physical RAM in bytes, or None if unavailable."""
    global _TOTAL_MEM_BYTES
    if _TOTAL_MEM_BYTES is not None:
        return _TOTAL_MEM_BYTES or None
    total = 0
    try:
        system = platform.system()
        if system == 'Windows':
            total, _, _ = windows_memory()
        elif hasattr(os, 'sysconf') and 'SC_PAGE_SIZE' in os.sysconf_names and 'SC_PHYS_PAGES' in os.sysconf_names:
            total = int(os.sysconf('SC_PAGE_SIZE')) * int(os.sysconf('SC_PHYS_PAGES'))
        elif system == 'Darwin':
            import subprocess
            total = int(subprocess.check_output(['/usr/sbin/sysctl', '-n', 'hw.memsize'], text=True, timeout=3).strip())
    except Exception:
        total = 0
    _TOTAL_MEM_BYTES = max(0, total)
    return _TOTAL_MEM_BYTES or None


def is_low_memory_machine(threshold_gib=20):
    total = total_physical_memory_bytes()
    return bool(total is not None and total <= threshold_gib * (1024 ** 3))


def default_volume_batch_size():
    total = total_physical_memory_bytes()
    return 2 if total and total < 16 * 1024**3 else 4


def bounded_cpu_thread_count(max_threads=4):
    """Return a P-core-friendly bounded CPU thread count (avoids E-core contention)."""
    return min(max_threads, max(1, (os.cpu_count() or 4) // 2))


def _apply_ort_memory_and_cpu_tuning(options, *, shrink_arena=False):
    """Apply safe optional ONNX Runtime config entries without breaking mock options."""
    add_entry = getattr(options, 'add_session_config_entry', None)
    if not callable(add_entry):
        return
    entries = [
        ('session.set_denormal_as_zero', '1'),
        ('session.intra_op.allow_spinning', '0'),
    ]
    if shrink_arena:
        entries.append(('memory.enable_memory_arena_shrinkage', 'cpu:0'))
    for key, value in entries:
        try:
            add_entry(key, value)
        except (AttributeError, TypeError, ValueError):
            pass


def _safe_set_option(options, name, value):
    try:
        setattr(options, name, value)
    except (AttributeError, TypeError):
        pass


def configure_low_memory_session_options(options, max_threads=2):
    if options is None:
        return options
    _safe_set_option(options, 'enable_cpu_mem_arena', False)
    _safe_set_option(options, 'enable_mem_pattern', False)
    current_intra = getattr(options, 'intra_op_num_threads', 0) or 0
    if current_intra <= 0 or current_intra > max_threads:
        _safe_set_option(options, 'intra_op_num_threads', max_threads)
    _safe_set_option(options, 'inter_op_num_threads', 1)
    _apply_ort_memory_and_cpu_tuning(options, shrink_arena=False)
    return options


def configure_bounded_session_options(options, max_threads=4, ram_threshold_gib=24):
    """Configure small/autoregressive ONNX models with mem-pattern reuse and bounded P-core threads."""
    if options is None:
        return options
    _safe_set_option(options, 'enable_mem_pattern', True)
    if is_low_memory_machine(ram_threshold_gib):
        threads = bounded_cpu_thread_count(max_threads)
        _safe_set_option(options, 'intra_op_num_threads', threads)
        _safe_set_option(options, 'inter_op_num_threads', 1)
        _safe_set_option(options, 'enable_cpu_mem_arena', False)
        _apply_ort_memory_and_cpu_tuning(options, shrink_arena=False)
    else:
        _apply_ort_memory_and_cpu_tuning(
            options,
            shrink_arena=bool(getattr(options, 'enable_cpu_mem_arena', False)),
        )
    return options


_PERF_CORES = None


def torch_thread_count():
    """Return optimal CPU thread count for PyTorch (matches P-cores on Apple Silicon, capped at 4)."""
    global _PERF_CORES
    if _PERF_CORES is None:
        detected = 0
        if platform.system() == 'Darwin':
            try:
                import subprocess
                detected = int(subprocess.check_output(['/usr/sbin/sysctl', '-n', 'hw.perflevel0.physicalcpu'], text=True, timeout=2).strip())
            except Exception:
                detected = 0
        _PERF_CORES = detected or max(1, (os.cpu_count() or 4) // 2)
    return max(2, min(4, _PERF_CORES))


def performance_thread_count():
    cores = os.cpu_count() or 4
    if cores >= 8 and (total_physical_memory_bytes() or 0) >= 16 * 1024**3:
        return min(6, cores - 2)
    return None


def configure_worker_session_options(options):
    if options is None:
        return options
    threads = performance_thread_count()
    if threads is not None:
        _safe_set_option(options, 'intra_op_num_threads', threads)
        _safe_set_option(options, 'inter_op_num_threads', 1)
        _safe_set_option(options, 'enable_cpu_mem_arena', True)
        _safe_set_option(options, 'enable_mem_pattern', True)
        _apply_ort_memory_and_cpu_tuning(options, shrink_arena=is_low_memory_machine(24))
    elif is_low_memory_machine(20):
        configure_low_memory_session_options(options)
    else:
        _apply_ort_memory_and_cpu_tuning(
            options,
            shrink_arena=bool(getattr(options, 'enable_cpu_mem_arena', False)) and is_low_memory_machine(24),
        )
    return options


def create_session(ort, model_path, options, model):
    if options is None:
        options = ort.SessionOptions()
    if model == 'lama' and is_low_memory_machine(20):
        # LaMa runs variable-sized crops. Keep its original CPU thread cap
        # and release scratch allocations between crops on memory-limited hosts.
        cap = 4 if performance_thread_count() else 2
        configure_low_memory_session_options(options, max_threads=cap)
    else:
        configure_worker_session_options(options)
    selected=select_providers(platform.system(),platform.machine(),ort.get_available_providers(),model,os.environ.get('MANGA_ACCEL','auto').lower())
    if any((p[0] if isinstance(p,tuple) else p)=='CUDAExecutionProvider' for p in selected):
        _preload_cuda_libs()
    if isinstance(selected[0],tuple) and selected[0][0]=='CoreMLExecutionProvider':
        digest=sha256_file(model_path)
        cache=Path.home()/'Library/Caches/MangaTypesetterLite/CoreML'/str(ort.__version__)/(platform.release()+'-'+platform.machine())/digest
        try:
            cache.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        selected[0][1]['ModelCacheDirectory']=str(cache)
    try:
        result=ort.InferenceSession(str(model_path),sess_options=options,providers=selected)
        requested=selected[0][0] if isinstance(selected[0],tuple) else selected[0]
        if requested!='CPUExecutionProvider' and requested not in result.get_providers():
            LOG.warning('%s provider %s unavailable after initialization; CPU fallback',model,requested)
        SESSION_REPORTS[model]={'requested':requested,'registered':result.get_providers(),'fallback':requested not in result.get_providers()}
        return ResilientSession(result,ort,model_path,options,model,requested!='CPUExecutionProvider' and requested in result.get_providers())
    except Exception as exc:
        if selected==['CPUExecutionProvider']:raise
        LOG.warning('%s accelerated initialization failed; retrying on CPU',model,exc_info=True)
        result=ort.InferenceSession(str(model_path),sess_options=options,providers=['CPUExecutionProvider'])
        SESSION_REPORTS[model]={'requested':selected[0][0] if isinstance(selected[0],tuple) else selected[0],'registered':result.get_providers(),'fallback':True,'reason':str(exc)[:2048]}
        return result
