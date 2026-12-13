"""Validate evidence from an executor against an immutable image and plan."""
from hashlib import sha256
import json
import re

from xplat_engine.infrastructure.files import encoded, sha, shipped_root


REPORT_METADATA = {"level", "passed", "executor", "model", "model_version", "runner", "scope", "version", "command"}
IDENTITY_FIELDS = {"target", "board", "revision", "profile", "image"}
OBSERVATION_METADATA = REPORT_METADATA | IDENTITY_FIELDS | {
    "exit_code", "sha256", "cpu", "id", "case", "kind", "type", "sample_count", "execution",
}


def execution_identity(plan, files, executor):
    """Bind the observer to exactly the inputs and bytes available at execution."""
    late = {"manifest.json", "test-result.json", "platform.lock", "composition.json", "build-ir.json"}
    return {"plan_sha256": sha(encoded(plan)), "executor_sha256": sha(encoded(executor)),
            "artifacts_sha256": sha(encoded({k: v for k, v in files.items() if k not in late}))}


def check_application(test, report, window, unit="ms"):
    outcome = report["application"]
    mode = test.get("completion", "returned")
    samples = outcome["progress"]
    code = outcome["exit_code"]
    if (type(report.get("exit_code")) is not int or report["exit_code"] or outcome["state"] != mode
            or outcome["window_" + unit] != window):
        raise ValueError(f"application did not reach {mode}: {outcome}")
    if mode == "returned":
        if type(code) is not int or code != 0 or samples != [] or "progress" in test:
            raise ValueError(f"unsuccessful application exit: {code}")
    elif mode == "running":
        if (not test.get("progress") or code is not None or not isinstance(samples, list) or len(samples) != 2
                or not all(type(n) is int and 0 <= n < 2**32 for n in samples)
                or not 0 < (samples[1] - samples[0]) % 2**32 < 2**31):
            raise ValueError("no application progress within the observation window")
    else:
        raise ValueError("unknown application completion contract")


def contains_observation(value, metadata=frozenset()):
    if isinstance(value, dict):
        return any(contains_observation(item, metadata) for key, item in value.items()
                   if key not in metadata and not (metadata is OBSERVATION_METADATA and key.endswith("_sha256")))
    if isinstance(value, list):
        return any(contains_observation(item, metadata) for item in value)
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def qemu_outcome(test):
    mode = test.get("completion", "running" if "vectors" in test["files"] else "returned")
    if mode not in ("returned", "running"):
        raise ValueError("unknown ESP completion contract")
    return {"state": mode, "post_observation_ms": 500, "fault_or_restart": False}


def check_qemu(report, plan, locked, legacy):
    test = plan["test"]
    config = plan["build"]["config"]
    machine = config["board"]
    if (report["level"] != "model" or report["model"] != machine or plan["abi"]["soc_id"] != machine or
            config["framework"] != "esp-idf" or (legacy and machine != "esp32s3") or
            locked["machine"] != machine or locked["version"] != report["model_version"] or
            report["exit_code"] != 0):
        raise ValueError("executor model differs from frozen ESP target")
    for tool in ("qemu", "rom", "app_rom") if machine == "esp32" else ("qemu", "rom"):
        if not re.fullmatch("[0-9a-f]{64}", locked[tool]) or report[tool + "_sha256"] != locked[tool]:
            raise ValueError(f"executor {tool} differs from the frozen toolchain")
    if (report.get("application") != qemu_outcome(test)
            or report["application"]["fault_or_restart"] is not False):
        raise ValueError("incomplete ESP application outcome")
    observed = report["observations"]
    if not isinstance(observed, list) or not observed:
        raise ValueError("executor supplied no QEMU observations")
    if not legacy:
        marker = test["expect"]
        if not marker.strip() or not observed[0]["console"].startswith(marker):
            raise ValueError("executor did not observe the expected application console")
        observed = observed[1:]
    vectors = test["files"].get("vectors")
    if not vectors:
        if legacy or observed or "vector_sha256" in report:
            raise ValueError("executor QEMU vectors differ from the test plan")
        return
    # Older receipts for the bundled link suite have a digest but no inline input.
    if "vector_source" in report:
        raw = report["vector_source"].encode("utf-8")
    elif vectors == "platform/tests/vectors/link-v1.json":
        raw = (shipped_root() / "tests/vectors/link-v1.json").read_bytes()
    else:
        raise ValueError("executor is missing its locked QEMU vector suite")
    if sha256(raw).hexdigest() != report["vector_sha256"] or report["vector_sha256"] != plan["inputs"][vectors]:
        raise ValueError("executor QEMU vector source differs from the locked input")
    suite = json.loads(raw)
    wanted = []
    for row in suite["vectors"]:
        if row["payload"] is None:
            wanted.append({"case": row["id"], "echo": "", "quiet_ms": 400})
        else:
            wanted.append({"case": row["id"], "echo": bytes.fromhex(row["wire"]).hex()})
    if suite["schema"] != 1 or not any(row["echo"] for row in wanted) or observed != wanted:
        raise ValueError("executor QEMU observations differ from the locked vector sequence")


def check_builtin(executor, report, plan, tools):
    test = plan["test"]
    locked = tools.get("executor")
    if executor in ("esp_qemu", "esp32s3_qemu"):
        check_qemu(report, plan, locked, executor == "esp32s3_qemu")
        return
    models = {"link_posix": "linux-posix", "zephyr_native": "zephyr-native-sim",
              "link_avr": "simavr-atmega328p", "avr_pins": "simavr-atmega328p",
              "renode_cortex": "renode-" + plan.get("board", ""), "link_renode": "renode-nucleo-g474re", "dual_uart_renode": "renode-nucleo-g474re"}
    if executor in models and report.get("model") != models[executor]:
        raise ValueError("executor model differs from the frozen test plan")
    if executor in ("ucsim", "avr_pins", "link_avr", "dual_uart_renode", "link_renode",
                    "renode_cortex", "renode_rv32", "zephyr_native") and report["level"] != "model":
        raise ValueError("executor requires model evidence")
    if executor == "host":
        if report.get("observed") != {"kind": "process-exit"} or report.get("exit_code") != 0:
            raise ValueError("executor missing successful host exit")
    elif executor == "zephyr_native":
        if report["observed"] != test["success_line"] or report["exit_code"] != 0:
            raise ValueError("executor missing native_sim observation for the expected success marker")
    elif executor == "ucsim":
        if (report["executor"] != "ucsim" or report["cpu"] != test["cpu"] or not report["cases"] or
                report["executable_sha256"] != locked["sha256"]):
            raise ValueError("executor 8051 CPU, tool or observations differ")
    elif executor in ("renode_rv32", "renode_cortex"):
        check_application(test, report, 41 if executor == "renode_cortex" else 2)
        if executor == "renode_cortex" and report["vector_base"] != plan["build"]["layout"]["origin"]:
            raise ValueError("model vector base differs from selected partition")
        if report["symbols"] != {name: row[1] for name, row in test["probes"].items()}:
            raise ValueError("executor symbol observations differ")
    elif executor == "avr_pins":
        check_application(test, report, 10000, "cycles")
        if type(report["cycles"]) is not int or not 0 < report["cycles"] <= 10000:
            raise ValueError("AVR application did not exit within its cycle budget")
        if report["observed"] != {key: test[key] for key in ("port", "value", "ddr")}:
            raise ValueError("executor pin observation differs")
    elif executor == "dual_uart_renode":
        check_application(test, report, 5)
        bindings = plan["device_bindings"]
        for alias, octet in (("debug", 0x44), ("motor", 0x4d)):
            device = bindings["instances"][bindings["ports"]["product.diagnostics"][alias]]
            if report["uart" + str(device["selector"])] != {"octet": octet, "divisor": device["divisor"]}:
                raise ValueError("executor UART observation differs from the bound device")
    elif executor in ("link_avr", "link_renode"):
        vector = plan["inputs"][test["files"]["vectors"]]
        label = "vectors " if executor == "link_renode" else "vector_set_sha256 "
        terminal = ("PASS FreeRTOS IRQ/notification session, fragment timeout and recovery"
                    if executor == "link_renode" else "continuous_session PASS")
        lines = report["vector_results"]
        if (not isinstance(lines, list) or not lines or label + vector not in lines or lines[-1] != terminal
                or any("FAIL" in line for line in lines)
                or (executor == "link_avr" and report["activity_result"] !=
                    "PASS Timer0 150 ms stale prefix rejected, PB5 output 1/1/1/0, echo recovered")):
            raise ValueError("executor missing locked link vector results")
    elif executor in ("link_posix", "stream_vectors"):
        if report["vectors_sha256"] != plan["inputs"][test["files"]["vectors"]]:
            raise ValueError("executor missing locked vector identity")


def validate_report(report, *, require_status=False, plan=None, historical=False, tools=None):
    """Check an execution report against its plan, or an archived report in its original format."""
    if not isinstance(report, dict) or report.get("level") not in ("host", "model", "physical"):
        raise ValueError("executor must return test evidence with an execution level")
    if "passed" in report and report["passed"] is not True:
        raise ValueError("executor reported an unsuccessful test")
    if any(report.get(key, False) is not False for key in ("timed_out", "timeout", "aborted")):
        raise ValueError("executor reported a timeout or interruption")
    if "exit_code" in report and (type(report["exit_code"]) is not int or report["exit_code"] != 0):
        raise ValueError(f"executor reported an unsuccessful exit_code: {report['exit_code']!r}")
    if require_status and not report.keys() & {"passed", "exit_code"}:
        raise ValueError("executor must report passed=true or exit_code=0")
    try:
        if json.loads(json.dumps(report, allow_nan=False, sort_keys=True)) != report:
            raise ValueError("non-JSON values in executor report")
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError("executor must return valid JSON evidence") from error

    stream_capture = False
    if plan is not None:
        test = plan["test"]
        if not isinstance(test, dict) or not isinstance(test.get("executor"), str):
            raise ValueError("missing executor for a tested image")
        executor = test["executor"].replace("-", "_")
        expected_level = test.get("fixture", {}).get("scope")
        if expected_level is None:
            expected_level = {"host": "host", "link_posix": "host",
                              "stream_vectors": "host", "zephyr_native": "model"}.get(executor)
        if expected_level is not None and report["level"] != expected_level:
            raise ValueError(f"executor reported {report['level']} evidence for a {expected_level} test")
        if executor == "stream_vectors":
            captures = report.get("captures")
            if (report.get("runner") != test.get("runner") or
                    not isinstance(captures, list) or not captures or not all(isinstance(sample, str) for sample in captures)):
                raise ValueError("executor must report captured windows from the selected stream runner")
            stream_capture = True  # A window can legitimately capture zero octets.
        for field in IDENTITY_FIELDS & report.keys():
            if report[field] != plan.get(field):
                raise ValueError(f"executor reported a different {field} than the frozen test plan")
        vectors = test.get("files", {}).get("vectors")
        if vectors:
            for field in ("vector_sha256", "vectors_sha256"):
                if field in report and report[field] != plan["inputs"][vectors]:
                    raise ValueError("executor observed a different vector input than the frozen test plan")
    if historical or not require_status:
        metadata = REPORT_METADATA if require_status else {"level", "passed"}
        observed = any(contains_observation(value) for key, value in report.items() if key not in metadata)
    else:
        process_exit = (report["level"] == "host" and "exit_code" in report and
                        report.get("observed") == {"kind": "process-exit"})
        observed = process_exit or stream_capture or contains_observation(report, OBSERVATION_METADATA)
    if not observed:
        raise ValueError("executor returned no test observation")
    if plan is not None and require_status and not historical:
        try:
            check_builtin(executor, report, plan, tools or {})
        except (KeyError, TypeError, IndexError, AttributeError, OSError) as exc:
            raise ValueError(f"incomplete {executor} executor observation or frozen identity: {exc}") from exc
