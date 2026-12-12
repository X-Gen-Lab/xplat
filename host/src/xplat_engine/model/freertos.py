"""Select the pinned GCC Cortex-M kernel port before the archive is frozen."""
from xplat_engine.model.manifest import ProjectError, strings


# FreeRTOS V11.1.0 GCC ARM_CM4F/port.c also serves later M7 revisions.
# r0p0 and r0p1 need the separate GCC ARM_CM7 workaround for erratum 837070.
KERNEL_FILE = "@xplat/platform/dependencies/cache/FreeRTOS-Kernel-V11.1.0.tar.gz"
_PORTS = {
    "cortex-m0plus": ("ARM_CM0", None),
    "cortex-m3": ("ARM_CM3", None),
    "cortex-m4": ("ARM_CM4F", "fpv4-sp-d16"),
    "cortex-m7": ("ARM_CM4F", "fpv5-d16"),
    "cortex-m33": ("ARM_CM33_NTZ/non_secure", "fpv5-sp-d16"),
}


def irq_policy(cpu, bits):
    """Logical NVIC levels, shared by admission and the compiled port."""
    if cpu not in _PORTS or bits != (2 if cpu == "cortex-m0plus" else 4):
        raise ProjectError("unsupported Cortex kernel priority configuration")
    return {"priority": (1 << bits) - 1, "kernel_priority_min": 0 if cpu == "cortex-m0plus" else 5}


def kernel_config(cpu, bits):
    policy = irq_policy(cpu, bits)
    values = {"configKERNEL_INTERRUPT_PRIORITY": policy["priority"]}
    if policy["kernel_priority_min"]:
        values["configMAX_SYSCALL_INTERRUPT_PRIORITY"] = policy["kernel_priority_min"]
    return "".join(f"#define {key} {level << (8 - bits)}\n" for key, level in values.items()) + (
        '#include "xp_cortex_config.h"\n')


def cortex_kernel(cpu, abi, *, mpu=False, trustzone=False, revision=None):
    """Return a source archive for a single image without MPU isolation.

    The MPU and TrustZone flags describe execution policy, not silicon features.
    This selector is for the GCC backend, not a native SDK's private kernel.
    """
    flags = strings(abi, "FreeRTOS GCC ABI")
    if not isinstance(cpu, str) or cpu not in _PORTS or mpu is not False or trustzone is not False:
        raise ProjectError("unsupported FreeRTOS CPU, MPU or TrustZone policy")
    port, fpu = _PORTS[cpu]
    if cpu == "cortex-m7":
        if revision in ("r0p0", "r0p1"):
            port = "ARM_CM7/r0p1"
        elif revision not in ("r1p0", "r1p1", "r1p2"):
            raise ProjectError("FreeRTOS needs a supported Cortex-M7 revision")
    elif revision is not None:
        raise ProjectError("unexpected FreeRTOS CPU revision selector")
    forbidden = ("-march", "-marm", "-mcmse", "-mbig-endian", "-msoft-float", "-mhard-float")
    cpu_flags = {flag for flag in flags if flag.startswith("-mcpu")}
    if (cpu_flags != {"-mcpu=" + cpu} or "-mthumb" not in flags
            or any(flag.startswith(forbidden) for flag in flags)):
        raise ProjectError("FreeRTOS CPU, Thumb or security domain disagrees with the GCC ABI")
    selected = {flag for flag in flags if flag.startswith("-mfpu")}
    float_abi = {flag for flag in flags if flag.startswith("-mfloat")}
    if fpu:
        if selected != {"-mfpu=" + fpu} or float_abi not in ({"-mfloat-abi=softfp"}, {"-mfloat-abi=hard"}):
            raise ProjectError("FreeRTOS port requires a matching hardware FPU and floating-point ABI")
    elif selected or float_abi not in (set(), {"-mfloat-abi=soft"}):
        raise ProjectError("FreeRTOS port has no FPU")
    prefix = f"portable/GCC/{port}/"
    sources = ["tasks.c", "list.c", "queue.c", "timers.c", prefix + "port.c"]
    headers = ["include/" + name + ".h" for name in (
        "FreeRTOS", "atomic", "croutine", "deprecated_definitions", "event_groups", "list",
        "message_buffer", "mpu_prototypes", "mpu_syscall_numbers", "mpu_wrappers",
        "newlib-freertos", "picolibc-freertos", "portable", "projdefs", "queue", "semphr",
        "stack_macros", "stream_buffer", "task", "timers")]
    headers.append(prefix + "portmacro.h")
    if cpu in ("cortex-m0plus", "cortex-m33"):
        sources.append(prefix + "portasm.c")
        headers.append(prefix + "portasm.h")
    if cpu == "cortex-m33":
        headers.append(prefix + "portmacrocommon.h")
    return {
        "id": "freertos-kernel",
        "file": KERNEL_FILE,
        "sha256": "31e570365bc3feb7fbbfa36b93cbc4e2da22f4d02801a1b1513b0f25594f1cea",
        "prefix": "FreeRTOS-Kernel-dbf70559b27d39c1fdb68dfb9a32140b6a6777a0",
        "sources": sources,
        "headers": headers,
    }
