from pathlib import Path
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import zipfile

from conda_build.config import Config
import zstandard

subdir = os.environ['TEST_SUBDIR']
root = Path(Config().croot) / subdir
out = Path('telox-validation')
out.mkdir(exist_ok=True)
packages = sorted(root.glob('teloxplorer-0.5.1-*.conda'))
assert len(packages) == 3, packages
assert '-fno-sized-deallocation' not in Path('recipes/teloxplorer/meta.yaml').read_text()


def read_member(package, prefix, wanted):
    part = next(n for n in package.namelist() if n.startswith(prefix))
    with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(package.read(part))) as reader:
        with tarfile.open(fileobj=reader, mode='r|') as tar:
            for member in tar:
                if member.name == wanted:
                    return tar.extractfile(member).read()
    raise AssertionError(f'Missing {wanted}')


rows = []
for path in packages:
    with zipfile.ZipFile(path) as package:
        index = json.loads(read_member(package, 'info-', 'info/index.json'))
        match = re.match(r'py(311|312|313)', index['build'])
        assert match, index
        minor = int(match.group(1)[1:])
        python = f'3.{minor}'
        assert index['version'] == '0.5.1' and index['subdir'] == subdir, index
        python_dep = next(d for d in index['depends'] if d.startswith('python '))
        assert f'>=3.{minor},<3.{minor + 1}' in python_dep, python_dep
        row = {'file': path.name, 'platform': subdir, 'python': python, 'python_dependency': python_dep,
               'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        if subdir == 'osx-64':
            binary = out / (index['build'] + '-telogrep')
            binary.write_bytes(read_member(package, 'pkg-', 'bin/telogrep'))
            symbols = subprocess.check_output(['nm', '-u', str(binary)], text=True)
            assert '__ZdlPvm' in symbols, symbols
            commands = subprocess.check_output(['otool', '-l', str(binary)], text=True)
            assert re.search(r'\bsdk\s+11\.3\b', commands), commands
            (out / (index['build'] + '-load-commands.txt')).write_text(commands)
            binary.unlink()
            row.update(sdk='11.3', uses_sized_delete=True)
    shutil.copy2(path, out / path.name)
    rows.append(row)
assert {row['python'] for row in rows} == {'3.11', '3.12', '3.13'}, rows
(out / 'package-checks.json').write_text(json.dumps(rows, indent=2) + '\n')
print(json.dumps(rows, indent=2))
