"""Installs the image and 3D models of picture_generate into one folder.  The person runs it once; the server never does.

    py -3.12 generator_setup.py D:\\generator                 all parts, about 41 GB
    py -3.12 generator_setup.py D:\\generator --parts model   only picture -> 3D, about 12 GB (others: views, normals, layers)
    py -3.12 generator_setup.py D:\\generator --check         says what is there

Then start the server with BOUNDED_MCP_GENERATOR_DIR set to that folder.  Deleting the folder removes everything.
It needs Python 3.10 to 3.13 and a network connection; an NVIDIA GPU is meant (8 GB or more for model; views ask for more), a processor alone is very slow.

  views   MV-Adapter (Apache 2.0), Stable Diffusion XL base 1.0 (CreativeML Open RAIL++-M), its fp16 VAE (MIT)
  model   TripoSG (MIT); its demo's background remover is not free for commercial use and is not fetched
  normals Lotus normal-d v1-1 (Apache 2.0)
  layers  See-through (Apache 2.0), its weights (CreativeML Open RAIL++-M)
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import venv
import zipfile

READY = 'READY.json'
PARTS = ('views', 'model', 'normals', 'layers')
# Fixed revisions, so that an update elsewhere changes nothing here.
SOURCES = {'views': ('huanngzh/MV-Adapter', 'MV-Adapter', '4277e0018232bac82bb2c103caf0893cedb711be', 'mvadapter'),
           'model': ('VAST-AI-Research/TripoSG', 'TripoSG', 'a2fce33522cebc080247ad35ab811aeeedc19581', 'triposg'),
           'layers': ('shitagaki-lab/see-through', 'See-through', 'fc4440db7c076518e313f378e28b1504e9886a95', 'common')}
SDXL = ['model_index.json', 'scheduler/*', 'tokenizer/*', 'tokenizer_2/*', 'text_encoder/config.json', 'text_encoder/model.fp16.safetensors',
        'text_encoder_2/config.json', 'text_encoder_2/model.fp16.safetensors', 'unet/config.json', 'unet/diffusion_pytorch_model.fp16.safetensors', 'vae/config.json']
WEIGHTS = {'views': [('stabilityai/stable-diffusion-xl-base-1.0', 'sdxl', SDXL),
                     ('madebyollin/sdxl-vae-fp16-fix', 'sdxl-vae', ['config.json', 'diffusion_pytorch_model.safetensors']),
                     ('huanngzh/mv-adapter', 'mv-adapter', ['mvadapter_i2mv_sdxl.safetensors', 'mvadapter_ig2mv_sdxl.safetensors'])],
           'model': [('VAST-AI/TripoSG', 'triposg', ['*.json', '*/*.json', '*/*.safetensors'])],
           'normals': [('jingheya/lotus-normal-d-v1-1', 'lotus', ['*.json', '*/*.json', 'tokenizer/*', '*/*.safetensors'])],
           'layers': [('layerdifforg/seethroughv0.0.2_layerdiff3d', 'see-through', ['*.json', '*/*.json', 'tokenizer/*', 'tokenizer_2/*', '*/*.safetensors'])]}
TORCH = {'cu126': 'https://download.pytorch.org/whl/cu126', 'cu128': 'https://download.pytorch.org/whl/cu128', 'cpu': 'https://download.pytorch.org/whl/cpu'}
PACKAGES = ['diffusers==0.35.2', 'transformers>=4.49,<5', 'accelerate', 'einops', 'safetensors', 'pillow', 'numpy', 'scipy', 'scikit-image', 'trimesh',
            'jaxtyping', 'typeguard', 'omegaconf', 'fast-simplification', 'peft', 'huggingface_hub', 'sentencepiece', 'opencv-python-headless', 'pycocotools', 'requests']
FETCH = '''
import json, sys, time
from huggingface_hub import snapshot_download
for repo, folder, files in json.loads(sys.argv[1]):
    print("weights:", repo, flush=True)
    for attempt in range(5):            # several GB: a lost connection goes on where it stopped
        try:
            snapshot_download(repo, local_dir=folder, allow_patterns=files)
            break
        except Exception as error:
            if attempt == 4:
                raise
            print("trying again:", type(error).__name__, flush=True)
            time.sleep(5 * 2 ** attempt)
'''


def python_of(folder):
    """The Python of the generator; the server starts this one and no other."""
    return os.path.join(folder, 'venv', 'Scripts', 'python.exe') if os.name == 'nt' else os.path.join(folder, 'venv', 'bin', 'python')


def fetch_source(folder, part):
    repo, name, commit, package = SOURCES[part]
    target = os.path.join(folder, 'source', name)
    if os.path.isfile(os.path.join(target, commit)):
        return
    print('source:', repo, commit[:8], flush=True)
    with urllib.request.urlopen('https://codeload.github.com/%s/zip/%s' % (repo, commit), timeout=120) as answer:
        archive = zipfile.ZipFile(io.BytesIO(answer.read()))
    shutil.rmtree(target, ignore_errors=True)
    for item in archive.infolist():
        inner = item.filename.split('/', 1)[1]
        # the package alone: no demos, pictures or scripts; and the licence that goes with it
        if item.is_dir() or not (inner.startswith(package + '/') or inner in ('LICENSE', 'NOTICE')) or inner.startswith(package + '/assets/') or '..' in inner or '\\' in inner:
            continue
        path = os.path.join(target, *inner.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as out:
            out.write(archive.read(item))
    open(os.path.join(target, commit), 'w').close()


def state(folder):
    """{part: installed} by what lies in the folder."""
    try:
        with open(os.path.join(folder, READY), encoding='utf-8') as source:
            listed = json.load(source)['parts']
    except (OSError, ValueError, KeyError, TypeError):
        listed = []
    return dict((part, part in listed and os.path.isfile(python_of(folder)) and (part not in SOURCES or os.path.isdir(os.path.join(folder, 'source', SOURCES[part][1])))
                 and all(os.path.isdir(os.path.join(folder, 'models', name)) for _, name, _ in WEIGHTS[part])) for part in PARTS)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('folder')
    parser.add_argument('--parts', nargs='+', choices=PARTS, default=list(PARTS))
    parser.add_argument('--torch', choices=sorted(TORCH), default='cu126', help='cu126 also runs on GTX 900 and 1000 cards; cu128 is for RTX 50 cards')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    folder = os.path.abspath(args.folder)
    if args.check:
        print(json.dumps(state(folder)))
        return 0
    if not (3, 10) <= sys.version_info[:2] <= (3, 13):
        raise SystemExit('Run this with Python 3.10 to 3.13')
    os.makedirs(folder, exist_ok=True)
    free, needed = shutil.disk_usage(folder).free / 1e9, 6 + sum({'views': 14, 'model': 6, 'normals': 5, 'layers': 11}[p] for p in args.parts if not state(folder)[p])
    if free < needed:
        raise SystemExit('%s has %.0f GB free; about %d GB are needed' % (folder, free, needed))
    python = python_of(folder)
    if not os.path.isfile(python):
        venv.create(os.path.join(folder, 'venv'), with_pip=True)
    # downloads stay in the folder, so that deleting it leaves nothing behind
    env = dict(os.environ, HF_HOME=os.path.join(folder, 'cache'), PIP_CACHE_DIR=os.path.join(folder, 'cache', 'pip'), HF_HUB_DISABLE_TELEMETRY='1')
    pip = [python, '-I', '-m', 'pip', 'install', '--disable-pip-version-check']
    subprocess.run(pip + ['torch', 'torchvision', '--index-url', TORCH[args.torch]], check=True, env=env)
    subprocess.run(pip + PACKAGES, check=True, env=env)
    wanted = []
    for part in args.parts:
        if part in SOURCES:
            fetch_source(folder, part)
        wanted += [(repo, os.path.join(folder, 'models', name), files) for repo, name, files in WEIGHTS[part]]
    subprocess.run([python, '-I', '-c', FETCH, json.dumps(wanted)], check=True, env=env)
    shutil.rmtree(os.path.join(folder, 'cache'), ignore_errors=True)
    parts = sorted(set(args.parts) | set(p for p, there in state(folder).items() if there))
    with open(os.path.join(folder, READY), 'w', encoding='utf-8') as out:
        json.dump({'parts': parts, 'torch': args.torch}, out)
    subprocess.run([python, '-I', '-c', 'import torch; print("GPU:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none found, it will be very slow")'], check=True)
    print('Ready. Start the server with BOUNDED_MCP_GENERATOR_DIR=' + folder)
    return 0


if __name__ == '__main__':
    sys.exit(main())
