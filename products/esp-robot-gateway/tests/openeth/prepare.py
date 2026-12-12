"""Build a temporary native IDF network test with an ephemeral local test CA."""
from pathlib import Path
import shutil
import subprocess
import time


def setup(folder, root, port):
    def run(*cmd):
        subprocess.run(cmd, cwd=folder, check=True)

    inputs = Path(__file__).resolve().parent
    test = folder / "local"
    test.mkdir(mode=0o700)
    (test / "extensions").write_text(
        "subjectAltName=IP:10.0.2.2,DNS:10.0.2.2,IP:127.0.0.1,DNS:localhost\n"
        "extendedKeyUsage=serverAuth\n"
    )
    run("openssl", "req", "-nodes", "-new", "-newkey", "rsa:2048", "-x509", "-days", "2",
        "-keyout", "local/ca.key", "-out", "ca.pem", "-subj", "/CN=XPlat Local Only")
    run("openssl", "req", "-nodes", "-new", "-newkey", "rsa:2048", "-keyout", "local/server.key",
        "-out", "local/server.csr", "-subj", "/CN=10.0.2.2")
    run("openssl", "x509", "-req", "-days", "2", "-in", "local/server.csr", "-CA", "ca.pem",
        "-CAkey", "local/ca.key", "-CAcreateserial", "-out", "local/server.pem", "-extfile", "local/extensions")
    (test / "ca.key").unlink()
    run("openssl", "req", "-nodes", "-new", "-newkey", "rsa:2048", "-x509", "-days", "2",
        "-keyout", "local/untrusted.key", "-out", "local/untrusted.pem", "-subj", "/CN=10.0.2.2",
        "-addext", "subjectAltName=IP:10.0.2.2,DNS:10.0.2.2,IP:127.0.0.1,DNS:localhost")
    main = folder / "main"
    main.mkdir()
    (main / "settings.h").write_text(f"#define TEST_PORT {port}\n#define TEST_TIME {int(time.time()) + 120}\n")
    shutil.copyfile(inputs / "openeth.c", main / "main.c")
    shutil.copyfile(inputs / "sdkconfig.defaults", folder / "sdkconfig.defaults")
    (folder / "CMakeLists.txt").write_text(
        'cmake_minimum_required(VERSION 3.20)\nset(COMPONENTS main)\n'
        'include($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(connect)\n'
    )
    portable = root / "platform/components/connectivity"
    native = root / "platform/providers/service/esp-network"
    (main / "CMakeLists.txt").write_text(
        f'idf_component_register(SRCS main.c "{portable}/src/connection.c" "{native}/src/network.c"\n'
        f'  INCLUDE_DIRS "{portable}/include" "{native}/include"\n'
        '  PRIV_REQUIRES mqtt esp_wifi esp_netif esp_event mbedtls freertos lwip nvs_flash esp_eth)\n'
    )
    run("idf.py", "-DIDF_TARGET=esp32s3", "reconfigure")
    run("cmake", "--build", "build", "--parallel", "1")
