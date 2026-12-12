"""Live simulator processes for the gateway system test. No firmware logic."""
from contextlib import contextmanager
import json
import os
import select
import shlex
import shutil
import socket
import subprocess
import time

from model_support import check


@contextmanager
def child(command, **kwargs):
    process = subprocess.Popen(command, **kwargs)
    try:
        yield process
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()


def build_avr_bridge(root, work):
    probe = root / "platform/providers/runtime/avr/tests/uart_sim.c"
    simulator = work / "uart-sim"
    flags = shlex.split(os.environ.get("SIM_CFLAGS", "-I/usr/include/simavr"))
    libraries = shlex.split(os.environ.get("SIM_LIBS", "-lsimavr"))
    subprocess.run(["cc", "-std=c99", *flags, probe, "-o", simulator, *libraries], check=True)
    return simulator


@contextmanager
def remote(simulator, elf):
    with child(["stdbuf", "-oL", simulator, elf, "--timed-replay"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
               bufsize=0) as process:
        def exchange(wire):
            process.stdin.write((50).to_bytes(2, "big") + len(wire).to_bytes(2, "big") + wire)
            deadline = time.monotonic() + 8
            data = b""
            while time.monotonic() < deadline:
                if not select.select([process.stdout], [], [], .1)[0]:
                    continue
                chunk = os.read(process.stdout.fileno(), 4096)
                check(chunk, "simavr closed before emitting a capture")
                data += chunk
                while b"\n" in data:
                    line, _, data = data.partition(b"\n")
                    if line.startswith(b"capture "):
                        return bytes.fromhex(line[8:].decode())
            raise TimeoutError("simavr did not complete a UART exchange")

        yield exchange
        process.stdin.close()
        check(process.wait(timeout=5) == 0, "simavr replay failed")


@contextmanager
def controller(root, work, elf):
    shutil.copyfile(root / "platform/providers/bsp/stm32g474/model/nucleo-g474re.repl", work / "board.repl")
    shutil.copyfile(elf, work / "controller.elf")
    marker = work / "complete"
    with (work / "renode.log").open("wb") as log, child(
            ["renode", "--disable-gui", "--console", "-p"], cwd=work, stdin=subprocess.PIPE,
            env=dict(os.environ, XPLAT_JOINT_COMPLETE=str(marker)), stdout=log, stderr=subprocess.STDOUT) as process:
        def run(commands):
            marker.unlink(missing_ok=True)
            commands.append('python "System.IO.File.WriteAllText(marker, \'complete\')"')
            process.stdin.write(("\n".join(commands) + "\n").encode())
            process.stdin.flush()
            deadline = time.monotonic() + 45
            while not marker.is_file():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError((work / "renode.log").read_text(errors="replace")[-1400:])
                time.sleep(.02)

        run(['python "marker = System.Environment.GetEnvironmentVariable(\'XPLAT_JOINT_COMPLETE\')"',
             "mach create", "machine LoadPlatformDescription @board.repl", "sysbus LoadELF @controller.elf",
             'emulation RunFor "0.01"'])

        def exchange(wire):
            output = work / "response.bin"
            output.unlink(missing_ok=True)
            commands = [f"usart2 CreateFileBackend @{output} true"]
            for octet in wire:
                commands.extend([f"usart2 WriteChar {octet}", 'emulation RunFor "0.001"'])
            commands.extend(['emulation RunFor "0.005"', f"usart2 CloseFileBackend @{output}"])
            run(commands)
            return output.read_bytes()

        yield exchange
        process.stdin.write(b"quit\n")
        process.stdin.flush()
        check(process.wait(timeout=10) == 0, "Renode stopped abnormally")


@contextmanager
def observer(work, elf):
    with socket.socket() as collector, socket.socket(type=socket.SOCK_DGRAM) as udp:
        collector.bind(("127.0.0.1", 0))
        collector.listen()
        collector.settimeout(8)
        config = work / "observer.bin"
        subprocess.run([elf, "config", config, str(collector.getsockname()[1]), "30000"], check=True, timeout=5)
        with child([elf, "serve", config], stdout=subprocess.PIPE, text=True) as process:
            check(select.select([process.stdout], [], [], 5)[0], "missing Linux observer startup")
            prefix = "Gateway ready port="
            line = process.stdout.readline()
            check(line.startswith(prefix), "Linux observer did not start")
            udp.connect(("127.0.0.1", int(line[len(prefix):])))
            udp.settimeout(5)
            with collector.accept()[0] as tcp, tcp.makefile("rb") as lines:
                tcp.settimeout(5)

                def status():
                    udp.send(b"STATUS")
                    return json.loads(udp.recv(512))

                def forward(wire, sample):
                    udp.send(wire)
                    check(udp.recv(128) == wire, "Linux frame acknowledgement differs")
                    data = json.loads(lines.readline())
                    check(data == sample, f"collector received {data}, expected {sample}")
                    return status()

                yield forward, status
            process.terminate()
            check(process.wait(timeout=5) == 0, "Linux observer failed to stop")
