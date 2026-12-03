"""Run the two distributed target ELFs on the board-derived Renode model."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[2] / 'evidence' / 'g474'
BAD = bytes.fromhex('7e 00 e1 f1 7e')
EMPTY = bytes.fromhex('7e 00 e1 f0 7e')
STUFFED = bytes.fromhex('7e 02 7d 5d 7d 5e 43 a0 7e')


def check(renode, variant, folder):
    elf = EVIDENCE / ('g474-' + variant) / 'app.elf'
    shutil.copyfile(elf, folder / 'app.elf')
    shutil.copyfile(HERE / 'nucleo-g474re.repl', folder / 'board.repl')
    commands = ['mach create', 'machine LoadPlatformDescription @board.repl',
                'sysbus LoadELF @app.elf', 'emulation RunFor "0.005"']
    cases = [('bad', BAD, b''), ('empty', EMPTY, EMPTY), ('escaped', STUFFED, STUFFED)]
    for name, frame, _ in cases:
        commands.append(f'usart2 CreateFileBackend @{folder}/{name}.bin true')
        for octet in frame:
            commands.extend([f'usart2 WriteChar {octet}', 'emulation RunFor "0.001"'])
        commands.extend(['emulation RunFor "0.002"', f'usart2 CloseFileBackend @{folder}/{name}.bin'])
    commands.append('quit')
    (folder / 'run.resc').write_text('\n'.join(commands) + '\n')
    run = subprocess.run([renode, '--disable-gui', '--console', '-p', 'run.resc'],
                         cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, timeout=45)
    for name, _, expected in cases:
        capture = folder / (name + '.bin')
        if run.returncode or not capture.exists() or capture.read_bytes() != expected:
            raise SystemExit(f'{variant}/{name} capture={capture.exists()} rc={run.returncode} files={list(folder.iterdir())} failed\n{run.stdout.decode(errors="replace")}')
    print(f'{variant} {hashlib.sha256(elf.read_bytes()).hexdigest()}')
    for name, _, _ in cases:
        actual = (folder / (name + '.bin')).read_bytes()
        print(f'  {name}: {len(actual)} octets [{actual.hex(" ")}]')
    print('PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--renode', default='renode')
    args = parser.parse_args()
    renode = shutil.which(args.renode)
    if not renode:
        parser.error('Renode executable not found')
    renode = str(Path(renode).resolve())
    print(subprocess.check_output([renode, '--version'], text=True).splitlines()[0])
    for variant in ['bare', 'freertos']:
        with tempfile.TemporaryDirectory() as folder:
            check(renode, variant, Path(folder))


if __name__ == '__main__':
    main()
