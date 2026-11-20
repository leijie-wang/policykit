"""Reviewable grants for generated artifacts; execution still checks every operation."""
import ast
from policyengine.runtime_models import default_capabilities


def requested_capabilities(code):
    grants = set(default_capabilities())
    for node in ast.walk(ast.parse(code)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr == "execute_action":
            if (
                not node.args
                or not isinstance(node.args[0], ast.Constant)
                or not isinstance(node.args[0].value, str)
            ):
                raise ValueError(
                    "Use literal action names so operation grants can be reviewed before installation"
                )
            grants.add("action:" + node.args[0].value)
        if node.func.attr in ("approve", "reject"):
            grants.add("governance.decide")
    return sorted(grants)
