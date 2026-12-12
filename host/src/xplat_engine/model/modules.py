"""Public capability requirements declared by one module."""
import re

from xplat_engine.model.manifest import ProjectError, identifier


def required_contracts(module):
    needed = dict(module["requires"])
    for alias, requirement in module.get("device_requires", {}).items():
        if not isinstance(requirement, dict) or not isinstance(requirement.get("contract"), str):
            raise ProjectError(f"{module['id']}: device {alias} must declare a contract")
        name, sep, version = requirement["contract"].rpartition("@")
        identifier(name, f"{module['id']} device {alias}")
        if not sep or not re.fullmatch(r"[1-9][0-9]*", version):
            raise ProjectError(f"{module['id']}: invalid contract major for {alias}")
        major = int(version)
        if name in needed and needed[name] != major:
            raise ProjectError(f"{module['id']}: conflicting contract majors for {name}")
        needed[name] = major
    return needed
