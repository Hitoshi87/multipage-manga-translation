import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from manga_ai.hardware import ResilientSession,select_providers,create_session,SESSION_REPORTS,get_torch_device

class FakeSession:
 def __init__(self,providers,fail=False):self.providers=providers;self.fail=fail
 def get_providers(self):return self.providers
 def run(self,*args,**kw):
  if self.fail:raise RuntimeError('device error')
  return ['cpu result']
class FakeOrt:
 __version__='1.0'
 SessionOptions=SimpleNamespace
 def __init__(self,fail_init=False):self.calls=[];self.fail_init=fail_init
 def get_available_providers(self):return ['CUDAExecutionProvider','CPUExecutionProvider']
 def InferenceSession(self,path,sess_options,providers):
  self.calls.append(providers)
  self.last_options=sess_options
  if self.fail_init and providers[0]=='CUDAExecutionProvider':raise RuntimeError('cuda init failure')
  return FakeSession(providers,fail=providers[0]=='CUDAExecutionProvider')

class HardwareDispatchTests(unittest.TestCase):
 def test_cuda_preload_excludes_nvblas_shim(self):
  import manga_ai.hardware as hardware
  with patch.object(hardware,'_CUDA_PRELOADED',False), patch('glob.glob',return_value=['/tmp/libnvblas.so.13','/tmp/libcublas.so.12']), patch('ctypes.CDLL') as load:
   hardware._preload_cuda_libs()
   self.assertEqual(load.call_count,1)
   self.assertEqual(load.call_args.args[0],'/tmp/libcublas.so.12')
 def test_detection_is_capability_based_and_cpu_safe(self):
  p=['CoreMLExecutionProvider','CPUExecutionProvider'];self.assertEqual(select_providers('Darwin','arm64',p,'text'),['CPUExecutionProvider']);self.assertEqual(select_providers('Darwin','arm64',p,'balloon')[0][0],'CoreMLExecutionProvider')
  self.assertEqual(select_providers('Darwin','x86_64',p,'balloon'),['CPUExecutionProvider'])
  self.assertEqual(select_providers('Windows','AMD64',['CUDAExecutionProvider','CPUExecutionProvider'],'ctd')[0],'CUDAExecutionProvider')
  self.assertEqual(select_providers('Linux','x86_64',['CPUExecutionProvider'],'ctd'),['CPUExecutionProvider'])
  self.assertEqual(select_providers('Linux','x86_64',['CUDAExecutionProvider','CPUExecutionProvider'],'ctd','cpu'),['CPUExecutionProvider'])
  self.assertEqual(select_providers('Linux','x86_64',['CUDAExecutionProvider','CPUExecutionProvider'],'ctd','cuda')[0],'CUDAExecutionProvider')
  self.assertEqual(select_providers('Linux','x86_64',['CPUExecutionProvider'],'ctd','cuda'),['CPUExecutionProvider'])
  self.assertEqual(select_providers('Darwin','arm64',['CoreMLExecutionProvider','CPUExecutionProvider'],'balloon','coreml')[0][0],'CoreMLExecutionProvider')
  self.assertEqual(select_providers('Linux','x86_64',['CPUExecutionProvider'],'ctd','coreml'),['CPUExecutionProvider'])
  self.assertEqual(select_providers('Darwin','arm64',['CoreMLExecutionProvider','CPUExecutionProvider'],'koharu','coreml'),['CPUExecutionProvider'])
  with self.assertRaises(ValueError):
   select_providers('Linux','x86_64',['CPUExecutionProvider'],'ctd','invalid')
  self.assertEqual(get_torch_device('cpu'),'cpu')
 def test_failed_cuda_initialization_and_inference_retry_on_cpu(self):
  for init in (True,False):
   ort=FakeOrt(init)
   with patch.dict('os.environ',{'MANGA_ACCEL':'auto'}),patch('manga_ai.hardware.platform.system',return_value='Linux'),patch('manga_ai.hardware.platform.machine',return_value='x86_64'):
    sess=create_session(ort,'model',None,'ctd');self.assertEqual(sess.run(None,{}),['cpu result']);self.assertEqual(ort.calls[-1],['CPUExecutionProvider']);self.assertTrue(SESSION_REPORTS['ctd']['fallback'])
 def test_low_ram_limits_ort_arenas_and_threads(self):
  ort=FakeOrt()
  opts=SimpleNamespace(intra_op_num_threads=4,inter_op_num_threads=3,enable_cpu_mem_arena=True,enable_mem_pattern=True)
  with patch('manga_ai.hardware.total_physical_memory_bytes',return_value=12*1024**3),patch.dict('os.environ',{'MANGA_ACCEL':'cpu'}):
   create_session(ort,'model',opts,'lama')
  self.assertIs(ort.last_options,opts)
  self.assertFalse(opts.enable_cpu_mem_arena)
  self.assertFalse(opts.enable_mem_pattern)
  self.assertEqual((opts.intra_op_num_threads,opts.inter_op_num_threads),(2,1))
 def test_performance_threads_require_both_ram_and_cores(self):
  for cores, expected in [(4, 2), (8, 6), (12, 6)]:
   with self.subTest(cores=cores), patch('manga_ai.hardware.os.cpu_count',return_value=cores), patch('manga_ai.hardware.total_physical_memory_bytes',return_value=16*1024**3):
    ort=FakeOrt()
    create_session(ort,'model',None,'text')
    self.assertEqual((ort.last_options.intra_op_num_threads,ort.last_options.inter_op_num_threads),(expected,1))
    self.assertEqual(ort.last_options.enable_cpu_mem_arena,cores>=8)
    self.assertEqual(ort.last_options.enable_mem_pattern,cores>=8)
 def test_lama_on_a_16_gib_workstation_does_not_retain_a_cpu_arena(self):
  opts=SimpleNamespace(intra_op_num_threads=4,inter_op_num_threads=3,enable_cpu_mem_arena=True,enable_mem_pattern=True)
  with (patch('manga_ai.hardware.total_physical_memory_bytes',return_value=16*1024**3),
        patch('manga_ai.hardware.os.cpu_count',return_value=10),
        patch.dict('os.environ',{'MANGA_ACCEL':'cpu'})):
   create_session(FakeOrt(),'model',opts,'lama')
  self.assertFalse(opts.enable_cpu_mem_arena)
  self.assertFalse(opts.enable_mem_pattern)
  self.assertEqual((opts.intra_op_num_threads,opts.inter_op_num_threads),(4,1))
