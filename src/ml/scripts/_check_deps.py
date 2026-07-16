import importlib
need = ['tensorflow', 'librosa', 'soundfile', 'numpy', 'scipy', 'sklearn', 'matplotlib', 'seaborn', 'pandas', 'tqdm', 'torch']
for m in need:
    try:
        x = importlib.import_module(m)
        print(f'OK   {m:12s} {getattr(x, "__version__", "?")}')
    except ImportError as e:
        print(f'MISS {m:12s} ({e})')
import tensorflow as tf
print()
print('TF devices:', [d.device_type for d in tf.config.list_physical_devices()])
import torch
print('Torch CUDA:', torch.cuda.is_available())
