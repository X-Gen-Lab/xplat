"""Exercise a separate Cube-owned consumer and compare it with a locked native-backend build."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[3]


def replay(work, client):
    consumer = work / "consumer"
    project = consumer / "project.json"
    native, export, image = work / "native", work / "export", work / "image"
    subprocess.run([*client, "init", consumer, "--template", "cube-project"], cwd=work, check=True)
    sdk = json.loads(subprocess.check_output([*client, "sdk", "verify", "stm32cube-g4@1.6.3"], cwd=work))
    compiler = shutil.which(os.getenv("CROSS", "arm-none-eabi-") + "gcc")
    if not compiler:
        raise RuntimeError("install the GNU Arm Embedded toolchain first")

    def invoke(*args, reject=None):
        command = [*client, *args, "--project", project]
        if not reject:
            subprocess.run(command, cwd=work, check=True)
            return
        result = subprocess.run(command, cwd=work, capture_output=True, text=True)
        if result.returncode != 1 or reject not in result.stderr:
            raise RuntimeError(f"expected rejection {reject}, got {result.returncode}: {result.stderr}")
        print("rejected:", reject)

    invoke("doctor")
    invoke("component", "export", "--out-dir", export)
    subprocess.run(["cmake", "-S", consumer, "-B", native, "-GNinja", "-DCMAKE_SYSTEM_NAME=Generic",
                    "-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
                    "-DCMAKE_C_COMPILER=" + compiler, "-DCMAKE_ASM_COMPILER=" + compiler,
                    "-DXPLAT_EXPORT=" + str(export), "-DSTM32CUBE_ROOT=" + sdk["root"]], cwd=work, check=True)
    subprocess.run(["cmake", "--build", native, "--parallel", "4"], cwd=work, check=True)
    invoke("configure", "--out-dir", image)
    invoke("build", "--locked", "--out-dir", image)
    invoke("verify", "--out-dir", image)
    compare = ["component", "verify", "--out-dir", export, "--native-build", native, "--image-dir", image]
    invoke(*compare)
    for name in ("app.elf", "compile_commands.json", "link.map"):
        path = native / name
        data = path.read_bytes()
        path.write_bytes(data + b"drift\n")
        invoke(*compare, reject="native Cube consumer differs from frozen image: " + name)
        path.write_bytes(data)
    main = consumer / "main.c"
    content = main.read_bytes()
    main.write_bytes(content + b"\n")
    invoke("build", "--locked", "--out-dir", image, reject="lock input digest changed")
    main.write_bytes(content)
    cmake = consumer / "CMakeLists.txt"
    valid = cmake.read_text()
    cmake.write_text(valid.replace("STM32G474xx", "STM32G471xx"))
    invoke("build", "--out-dir", work / "wrong-part", reject="Cube CPU, part or floating-point ABI differs")
    cmake.write_text(valid)
    invoke(*compare)
    linker = consumer / "app.ld"
    contract = linker.read_text()
    offset = contract.replace("0x08000000, LENGTH = 512K", "0x08008000, LENGTH = 480K")
    for label, source, error in (
            ("shifted", offset, None),
            ("load-prefix", offset.replace("rom PT_LOAD", "rom PT_LOAD FILEHDR PHDRS"), "PT_LOAD outside"),
            ("wrong-load", contract.replace("LOADADDR(.data);", "LOADADDR(.data) + 4;"), "startup symbols disagree"),
            ("odd-copy", contract.replace("LOADADDR(.data);", "LOADADDR(.data) + 1;").replace("_sidata | ", ""),
             "unaligned startup word transfer"),
            ("restored", contract, None)):
        linker.write_text(source)
        dest = work / label
        invoke("configure", "--out-dir", dest)
        invoke("build", "--locked", "--out-dir", dest, reject=error)
        if not error:
            invoke("verify", "--out-dir", dest)
    invoke(*compare)
    print("Cube project-owned replay passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed", action="store_true", help="use the installed xplat entry point")
    with tempfile.TemporaryDirectory(prefix="xplat-cube-") as folder:
        replay(Path(folder).resolve(), ["xplat"] if parser.parse_args().installed else [sys.executable, ROOT / "xplat.py"])
