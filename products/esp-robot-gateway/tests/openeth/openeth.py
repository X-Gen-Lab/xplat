"""Use QEMU OpenETH for a TLS MQTT reconnect and paired UDP delivery test."""
import argparse
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import tempfile

from amqtt.broker import Broker
import paho.mqtt.client as mqtt

from prepare import setup


async def start_broker(folder, port, identity="server"):
    instance = Broker({
        "listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{port}",
                                   "ssl": True, "certfile": str(folder / "local" / f"{identity}.pem"),
                                   "keyfile": str(folder / "local" / f"{identity}.key")}},
        "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
    })
    await instance.start()
    return instance


async def subscriber(folder, port, queue):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="host-observer", reconnect_on_failure=False)
    client.tls_set(ca_certs=str(folder / "ca.pem"))
    loop = asyncio.get_running_loop()
    sub = asyncio.Event()

    def ready(client, userdata, flags, reason_code, properties):
        if not reason_code.is_failure:
            client.subscribe("robot/telemetry", qos=1)

    def subscribed(client, userdata, mid, codes, properties):
        if codes and not codes[0].is_failure:
            loop.call_soon_threadsafe(sub.set)

    def receive(client, userdata, message):
        loop.call_soon_threadsafe(queue.put_nowait, (message.topic, message.payload, message.qos))

    client.on_message = receive
    client.on_connect = ready
    client.on_subscribe = subscribed
    client.connect_async("127.0.0.1", port, keepalive=15)
    client.loop_start()
    try:
        await asyncio.wait_for(sub.wait(), 10)
        return client
    except BaseException:
        client.disconnect()
        client.loop_stop()
        raise


def launch(args, flash, console):
    return subprocess.Popen([args.qemu, "-machine", "esp32s3", "-display", "none", "-monitor", "none",
                             "-drive", f"file={flash},if=mtd,format=raw", "-serial", f"file:{console}",
                             "-L", str(args.rom.parent), "-nic", "user,model=open_eth"])


async def reject_untrusted(folder, args, probe, udp):
    # The endpoint name is correct, but its issuer is not the device's private test CA.
    broker = await start_broker(folder, udp.getsockname()[1], identity="untrusted")
    flash, console = folder / "first.bin", folder / "first.txt"
    flash.write_bytes(probe.flash_image(folder / "build"))
    proc = launch(args, flash, console)
    try:
        for _ in range(900):
            if console.is_file():
                text = console.read_text(errors="replace").partition("Calling app_main()")[2]
                if "Submitted" in text or "Certificate validated" in text:
                    raise RuntimeError("accepted untrusted broker")
                if text.count("Failed to verify certificate") >= 2 and "No matching trusted root" in text:
                    probe.finish_model(proc)
                    try:
                        unexpected = udp.recv(64)
                    except BlockingIOError:
                        return
                    raise RuntimeError(f"unexpected datagram {unexpected!r}")
            await asyncio.sleep(.1)
        raise RuntimeError("missing expected TLS trust failures")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if console.is_file():
            print(console.read_text(errors="replace")[-1100:])
        await broker.shutdown()


async def verify(folder, args, probe, udp):
    await reject_untrusted(folder, args, probe, udp)
    loop = asyncio.get_running_loop()
    messages = asyncio.Queue()
    observations = []
    flash = folder / "flash.bin"
    flash.write_bytes(probe.flash_image(folder / "build"))
    console = folder / "console.txt"
    port = udp.getsockname()[1]
    broker = client = proc = None
    try:
        for index in (1, 2, 3):
            if broker is None:
                broker = await start_broker(folder, port)
                client = await subscriber(folder, port, messages)
            if proc is None:
                proc = launch(args, flash, console)
            expected = f"round-{index}".encode()
            record = await asyncio.wait_for(messages.get(), 90)
            datagram = await asyncio.wait_for(loop.sock_recv(udp, 64), 10)
            if record != ("robot/telemetry", expected, 1) or datagram != expected:
                raise RuntimeError((record, datagram))
            observations.append({"topic": record[0], "mqtt": record[1].decode(), "qos": record[2],
                                 "udp": datagram.decode()})
            await asyncio.sleep(.3)
            if index == 1:
                client.disconnect()
                client.loop_stop()
                client = None
                await broker.shutdown()
                broker = None
                offline = await asyncio.wait_for(loop.sock_recv(udp, 64), 25)
                if offline != b"offline":
                    raise RuntimeError(f"independent UDP failed {offline!r}")
                observations.append({"broker": False, "mqtt": "rejected", "udp": offline.decode()})
        deadline = loop.time() + 40
        while loop.time() < deadline:
            text = console.read_text(errors="replace").partition("Calling app_main()")[2]
            if "Recovery PASS" in text:
                if "Broker disconnected" not in text or text.count("Certificate validated") < 3:
                    raise RuntimeError("missing broker disconnect or repeated TLS verification")
                probe.finish_model(proc)
                image = hashlib.sha256((folder / "build/connect.bin").read_bytes()).hexdigest()
                print(json.dumps({"scope": "model OpenETH via host loopback", "sha256": image,
                                  "rejected_untrusted": True, "restarted": True,
                                  "observations": observations}, sort_keys=True))
                return
            await asyncio.sleep(.2)
        raise RuntimeError("missing recovery result")
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        if console.is_file():
            print(console.read_text(errors="replace")[-1900:])
        if client is not None:
            client.disconnect()
            client.loop_stop()
        if broker is not None:
            await broker.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="XPlat checkout")
    parser.add_argument("--qemu", required=True)
    parser.add_argument("--rom", type=Path, required=True)
    options = parser.parse_args()
    options.rom = options.rom.resolve(strict=True)
    root = options.root.resolve(strict=True)
    probe_path = root / "platform/providers/native/esp-idf/tests/qemu_probe.py"
    spec = importlib.util.spec_from_file_location("qemu_probe", probe_path)
    support = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(support)
    with tempfile.TemporaryDirectory() as temp, socket.socket(type=socket.SOCK_DGRAM) as udp:
        path = Path(temp).resolve()
        with socket.socket() as tcp:
            tcp.bind(("127.0.0.1", 0))
            udp.bind(tcp.getsockname())
            udp.setblocking(False)
            setup(path, root, udp.getsockname()[1])
        asyncio.run(verify(path, options, support, udp))
