"""Run a selected observer and reject changes to the frozen image and test inputs."""
from xplat_engine.infrastructure.files import encoded, file_hash, inventory, require
from xplat_engine.verification.receipts import execution_identity, validate_report


def execute_test(executor, plan, ir_bytes, image, platform_root, env, tool_identity):
    stage = image.parent
    before = inventory(image)
    result = executor.execute(plan, image, platform_root, env)
    require(encoded(plan) == ir_bytes, "executor changed the frozen build IR")
    validate_report(result, plan=plan, tools={"executor": tool_identity}, require_status=True)
    if executor.tool_identity is not None:
        require(executor.tool_identity(plan, env) == tool_identity,
                "executor tools changed during the test")
    require(all(p.is_file() and not p.is_symlink() for p in image.iterdir()) and
            inventory(image) == before, "executor changed the tested image")
    for key in plan["test"].get("files", {}).values():
        path = stage / key
        require(path.is_file() and not path.is_symlink() and file_hash(path) == plan["inputs"][key],
                f"executor changed a staged test input: {key}")
    return {**result, "execution": execution_identity(plan, before, tool_identity)}
