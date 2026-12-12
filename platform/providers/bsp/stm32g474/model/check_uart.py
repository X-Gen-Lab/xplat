"""Run the two distributed target ELFs on the board-derived Renode model."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[4] / 'engineering/records/g474'
BAD = bytes.fromhex('7e 00 e1 f1 7e')
EMPTY = bytes.fromhex('7e 00 e1 f0 7e')
STUFFED = bytes.fromhex('7e 02 7d 5d 7d 5e 43 a0 7e')


def read_vectors(path):
    manifest = json.loads(path.read_bytes())
    if manifest.get('schema') != 1 or not manifest.get('vectors'):
        raise ValueError('expected schema 1 and a nonempty vector list')
    cases = []
    seen = set()
    for vector in manifest['vectors']:
        name = vector['id']
        if not isinstance(name, str) or not name or name in seen:
            raise ValueError('vector IDs must be nonempty unique strings')
        seen.add(name)
        wire = bytes.fromhex(vector['wire'])
        if not wire:
            raise ValueError(f'{name}: empty input')
        payload = vector['payload']
        if payload is not None:
            bytes.fromhex(payload)
        cases.append((name, wire, b'' if payload is None else wire))
    return cases


def check(renode, variant, folder, cases):
    elf = EVIDENCE / ('g474-' + variant) / 'app.elf'
    shutil.copyfile(elf, folder / 'app.elf')
    shutil.copyfile(HERE / 'nucleo-g474re.repl', folder / 'board.repl')
    commands = ['mach create', 'machine LoadPlatformDescription @board.repl',
                'sysbus LoadELF @app.elf', 'emulation RunFor "0.005"']
    for index, (_, frame, _) in enumerate(cases):
        commands.append(f'usart2 CreateFileBackend @{folder}/{index}.bin true')
        for octet in frame:
            commands.extend([f'usart2 WriteChar {octet}', 'emulation RunFor "0.001"'])
        commands.extend(['emulation RunFor "0.002"', f'usart2 CloseFileBackend @{folder}/{index}.bin'])
    commands.append('quit')
    (folder / 'run.resc').write_text('\n'.join(commands) + '\n')
    run = subprocess.run([renode, '--disable-gui', '--console', '-p', 'run.resc'],
                         cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, timeout=45)
    for index, (name, _, expected) in enumerate(cases):
        capture = folder / f'{index}.bin'
        if run.returncode or not capture.exists() or capture.read_bytes() != expected:
            raise SystemExit(f'{variant}/{name} capture={capture.exists()} rc={run.returncode} files={list(folder.iterdir())} failed\n{run.stdout.decode(errors="replace")}')
    print(f'{variant} {hashlib.sha256(elf.read_bytes()).hexdigest()}')
    for index, (name, _, _) in enumerate(cases):
        actual = (folder / f'{index}.bin').read_bytes()
        print(f'  {name}: {len(actual)} octets [{actual.hex(" ")}]')
    print('PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--renode', default='renode')
    parser.add_argument('--vectors', type=Path, help='schema 1 shared wire vectors (JSON)')
    args = parser.parse_args()
    cases = [('bad', BAD, b''), ('empty', EMPTY, EMPTY), ('escaped', STUFFED, STUFFED)]
    if args.vectors:
        cases = read_vectors(args.vectors)
        print(f'vectors {args.vectors.name} sha256={hashlib.sha256(args.vectors.read_bytes()).hexdigest()}')
    renode = shutil.which(args.renode)
    if not renode:
        parser.error('Renode executable not found')
    renode = str(Path(renode).resolve())
    print(subprocess.check_output([renode, '--version'], text=True).splitlines()[0])
    for variant in ['bare', 'freertos']:
        with tempfile.TemporaryDirectory() as folder:
            check(renode, variant, Path(folder), cases)


if __name__ == '__main__':
    main()
