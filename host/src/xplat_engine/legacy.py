"""Explicit bridge for historical schema 1 projects and detached target.lock builds."""


def validate_host_project(project, root):
    from .sdk import xplat
    return xplat.resolve(project, xplat.load_catalog(root))


def reference_action(args, path=None, project=None):
    from .sdk import xplat
    return xplat.reference_action(args, path, project)
