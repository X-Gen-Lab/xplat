"""Verify installed plugins' declared files, commands and ambient configuration."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
from pathlib import Path
import re
import shutil
import sys

from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.infrastructure.files import require, sha
from xplat_engine.infrastructure.tool_inputs import ToolFiles


_active = ContextVar("xplat_plugin_inputs", default=None)
_hook_installed = False
_environment_read = type(os.environ).__getitem__.__code__


def active_plugin_modules():
    active = _active.get()
    return active[0].modules if active else None


def plugin_caller(frame, modules):
    while frame:
        name = frame.f_globals.get("__name__", "")
        if name in modules:
            return True
        if name in {"importlib._bootstrap", "importlib._bootstrap_external", "_frozen_importlib",
                    "_frozen_importlib_external"}:
            return False  # The wheel import binding checks the actual selected module.
        if name.startswith("xplat_engine.") and name != __name__:
            return False  # A shipped backend implements its own tool and file checks.
        frame = frame.f_back
    return False


def audit(event, args):
    if event not in {"open", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.putenv", "os.unsetenv"}:
        return
    active = _active.get()
    if active is None:
        return
    inputs, stage = active
    if not plugin_caller(sys._getframe(1), inputs.modules):
        return
    require(event not in {"os.putenv", "os.unsetenv"}, "plugin environment changes require an explicit child environment")
    if event == "open":
        name = args[0]
        if isinstance(name, int):
            return
        path = Path(os.fsdecode(name)).resolve()
        require(path in inputs.files or (stage and path.is_relative_to(stage)),
                f"undeclared plugin file: {path}")
        return
    require(event != "os.system" and event != "os.exec", "plugin command requires a registered subprocess")
    name = os.fsdecode(args[0])
    env = args[3] if event == "subprocess.Popen" else args[2]
    require(env is not None, "plugin command requires an explicit build environment")
    env = {os.fsdecode(k): os.fsdecode(v) for k, v in env.items()}
    require(all(key in inputs.child_environment and value == inputs.child_environment[key]
                for key, value in env.items()), "undeclared plugin command environment")
    cwd = args[2] if event == "subprocess.Popen" else None
    parent = Path(os.fsdecode(cwd)).resolve() if cwd is not None else Path.cwd()
    if os.path.dirname(name):
        path = (parent / name).resolve()
    else:
        search = os.pathsep.join(str(parent / directory) for directory in os.get_exec_path(env))
        selected = shutil.which(name, path=search)
        require(selected, f"missing plugin command in child search path: {name}")
        path = Path(selected).resolve()
    require(path in inputs.commands or (stage and path.is_relative_to(stage)), f"undeclared plugin command: {name}")
    if path in inputs.commands:
        inputs.observed.digest(path)


class PluginActions:
    def __init__(self, modules, files):
        global _hook_installed
        if not _hook_installed:
            sys.addaudithook(audit)
            _hook_installed = True
        self.modules = modules
        self.files = set(files)
        self.commands = set()
        self.environment = set()
        self.child_environment = dict(build_env(), TZ="UTC")
        self.observed = ToolFiles(self.child_environment)
        self.loading = True

    def configure(self, declaration):
        require(isinstance(declaration, dict) and declaration.keys() <= {"commands", "files", "environment"},
                "invalid plugin XPLAT_INPUTS declaration")
        record = {}
        for kind in ("commands", "files"):
            named = declaration.get(kind, {})
            require(isinstance(named, dict), f"invalid plugin {kind}")
            identities = {}
            for role, name in named.items():
                require(isinstance(role, str) and role and isinstance(name, (str, os.PathLike)),
                        f"invalid plugin {kind} entry")
                if kind == "commands":
                    path = self.observed.executable(os.fspath(name))
                    self.commands.add(path)
                    identities[role] = self.observed.program(path)
                else:
                    path = Path(name).resolve()
                    require(path.is_file(), f"missing declared plugin file: {role}")
                    self.files.add(path)
                    identities[role] = self.observed.digest(path)
            if identities:
                record[kind] = identities
        names = declaration.get("environment", [])
        require(isinstance(names, list) and all(isinstance(key, str) and re.fullmatch(r"[A-Za-z_]\w*", key)
                                                for key in names), "invalid plugin environment names")
        self.environment.update(names)
        if self.environment:
            record["environment"] = {}
            for key in sorted(self.environment):
                value = os.environ.get(key)
                record["environment"][key] = sha(os.fsencode(value)) if value is not None else None
                if value is not None:
                    self.child_environment[key] = value
        self.loading = False
        return record

    @contextmanager
    def scope(self, stage):
        # Observe os.getenv and os.environ reads through Python's mapping API without
        # altering the process environment used by the engine or concurrent callers.
        previous = sys.getprofile()
        def environment_read(frame, event, arg):
            if event == "call" and frame.f_code is _environment_read and plugin_caller(frame.f_back, self.modules):
                key = os.fsdecode(frame.f_locals["key"])
                if self.loading:
                    self.environment.add(key)
                else:
                    require(key in self.environment, f"undeclared plugin environment variable: {key}")
            if callable(previous):
                previous(frame, event, arg)
        token = _active.set((self, stage))
        sys.setprofile(environment_read)
        try:
            yield
        finally:
            if previous is not None and not callable(previous):
                previous.enable()  # Restore a C profiler such as cProfile.
            else:
                sys.setprofile(previous)
            _active.reset(token)

    def call(self, method, *args, **kwargs):
        if getattr(method, "__module__", "").startswith("xplat_engine."):
            return method(*args, **kwargs)
        stage = args[1].resolve() if len(args) > 1 and isinstance(args[1], Path) else None
        with self.scope(stage):
            result = method(*args, **kwargs)
        self.observed.verify()
        return result


class BoundPlugin:
    def __init__(self, implementation, inputs):
        self.implementation = implementation
        self.inputs = inputs

    def __getattr__(self, name):
        method = getattr(self.implementation, name)
        if not callable(method):
            return method
        return lambda *args, **kwargs: self.inputs.call(method, *args, **kwargs)

    def __call__(self, *args, **kwargs):
        return self.inputs.call(self.implementation, *args, **kwargs)

    def verify_inputs(self, *args):
        self.inputs.observed.verify()
        method = getattr(self.implementation, "verify_inputs", None)
        if method is not None:
            self.inputs.call(method, *args)
