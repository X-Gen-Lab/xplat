"""Single joint execution for CI and candidate selection."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def joint_trial(project):
    """Run the four firmware workers with separate static storage and a simulated device bus."""
    device = ROOT / "tests/device/cube"
    platform = ROOT / "platform"
    nexus = project / "vendor/nexus.algorithms.crc"
    xlink = project / "vendor/xlink.compact"
    includes = [project, project / "protocol", project / "endpoint", project / "gateway/bridge",
                nexus / "include", xlink / "include", platform / "components/adapters/link-v1/include",
                platform / "components/foundation.crc16/include", platform / "components/foundation.fsm/include",
                platform / "providers/service/xlink-velocity/include", platform / "providers/device/g4-motor/include"]
    includes.extend(platform / "contracts" / p for p in
                    ("device/motor", "device/output", "device/staging", "device/serial", "execution/periodic", "service/crc16"))
    sources = [nexus / "src/crc.c", xlink / "src/codec/compact/sample.c",
               platform / "components/adapters/link-v1/src/xplat_link.c",
               platform / "providers/service/checksum/nexus-crc/src/crc16.c",
               platform / "providers/service/xlink-velocity/src/velocity.c",
               platform / "providers/device/g4-motor/src/loop.c",
               project / "protocol/drive.c", project / "gateway/bridge/bridge.c"]
    cc = ["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic", *["-I" + str(p) for p in includes]]
    with tempfile.TemporaryDirectory() as work:
        for node in ("power", "chassis", "left", "right"):
            axis = node in ("left", "right")
            entry = f"motor/{node}.c" if axis else f"{node}/main.c"
            obj = Path(work) / (node + ".o")
            options = ["-DAXIS"] if axis else []
            subprocess.run([*cc, f"-DIMAGE={node}", f'-DENTRY="{entry}"', *options,
                            "-c", device / "robot_node.c", "-o", obj], check=True)
            sources.append(obj)
        image = Path(work) / "joint"
        subprocess.run([*cc, device / "robot_joint.c", *sources, "-o", image], check=True)
        run = subprocess.run([image], check=True, timeout=10, text=True, stdout=subprocess.PIPE)
    return dict(level="host-sil", replaced=["scheduler", "UART", "registers"], observations=run.stdout.splitlines())
