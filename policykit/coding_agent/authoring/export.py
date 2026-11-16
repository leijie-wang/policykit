# Policy object validation and rendering from policy-llm cca07ca.
import re
import json

def compute_known_unresolved_fields(form: dict) -> list[str]:
    """Every required-but-unanswered field across the whole tree (a block's own
    fields[], plus top-level fields[]), in plain English. Handed to the policy-
    object prompt so a gap can't get silently papered over — and cross-checked
    against its own ambiguities[] output isn't done here (that would need fuzzy
    text matching for little benefit); the prompt is simply told every one of
    these must show up there in its own words."""
    out = []
    for block in form.get("blocks") or []:
        owner = block.get("label") or block.get("id") or "unnamed block"
        for field in block.get("fields") or []:
            if field.get("optional") is False and field.get("resolved") is False:
                out.append(f"{field.get('label') or field.get('name') or 'a value'} (for \"{owner}\") was never resolved")
    for field in form.get("fields") or []:
        if field.get("optional") is False and field.get("resolved") is False:
            owner = form.get("policy_type") or "the policy"
            out.append(f"{field.get('label') or field.get('name') or 'a value'} (for \"{owner}\") was never resolved")
    return out


ALLOWED_VARIABLE_TYPES = {"int", "float", "string", "boolean", "duration", "channel", "role"}


DURATION_RE = re.compile(r"\b\d+\s*(minute|minutes|hour|hours|day|days|week|weeks)\b", re.IGNORECASE)


def validate_policy_object(obj) -> tuple[list[str], list[str]]:
    """Hard errors (the object isn't usable — reject) vs. soft warnings (worth a
    look, not a reason to reject). Mirrors POLICY_OBJECT_SYSTEM_PROMPT's own
    extraction/validation rules — this is the mechanical half of what that
    prompt is asked to self-check, re-checked independently since a model call
    can't be trusted to have actually followed its own instructions."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(obj, dict):
        return ["Response is not a JSON object."], []

    rules = obj.get("rules")
    if not isinstance(rules, list) or not rules:
        errors.append("`rules` is empty or missing — a policy object with no rules is invalid.")
        rules = []

    rule_names = {r.get("rule_name") for r in rules if isinstance(r, dict)}
    for i, rule in enumerate(rules):
        if not isinstance(rule, dict):
            errors.append(f"rules[{i}] is not an object.")
            continue
        name = rule.get("rule_name") or f"rules[{i}]"
        when = rule.get("when")
        if not isinstance(when, dict) or not when.get("event"):
            errors.append(f'Rule "{name}" is missing when.event.')
        procedure = rule.get("procedure")
        if not isinstance(procedure, list) or not procedure:
            errors.append(f'Rule "{name}" has no procedure steps — every rule needs at least one.')

    variables = obj.get("variables")
    if not isinstance(variables, list):
        errors.append("`variables` is missing or not a list.")
        variables = []

    declared_value_strings = []
    for i, var in enumerate(variables):
        if not isinstance(var, dict):
            errors.append(f"variables[{i}] is not an object.")
            continue
        vname = var.get("name") or f"variables[{i}]"
        if var.get("type") not in ALLOWED_VARIABLE_TYPES:
            errors.append(f'Variable "{vname}" has an invalid type: {var.get("type")!r}.')
        for used in var.get("used_in_rules") or []:
            if used not in rule_names:
                warnings.append(f'Variable "{vname}" lists used_in_rules "{used}", which doesn\'t match any rule_name.')
        value = var.get("value")
        declared_value_strings.append(json.dumps(value).lower())
        # A duration value's natural-language form ("24 hours") never appears
        # literally inside its own {"amount","unit"} JSON encoding — without
        # this, every correctly-declared duration would still trip the
        # completeness check below on its own prose mention.
        if isinstance(value, dict) and "amount" in value and "unit" in value:
            declared_value_strings.append(f'{value["amount"]} {value["unit"]}'.lower())

    # Soft completeness check: a duration-shaped phrase in when/procedure/
    # exceptions text with no matching declared variable value likely means a
    # decided parameter got left as bare prose instead of ALSO becoming a
    # variables[] entry (see the prompt's "never let a value exist only inside
    # prose" rule) — a heuristic, so flagged rather than rejected.
    haystack = " ".join(declared_value_strings)
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        name = rule.get("rule_name", "?")
        when = rule.get("when") or {}
        texts = [("when.event", when.get("event"))]
        texts += [("when.conditions", c) for c in (when.get("conditions") or [])]
        texts += [("procedure", p) for p in (rule.get("procedure") or [])]
        texts += [("exceptions", e) for e in (rule.get("exceptions") or [])]
        for field_name, text in texts:
            if not isinstance(text, str):
                continue
            for match in DURATION_RE.finditer(text):
                if match.group(0).lower() not in haystack:
                    warnings.append(
                        f'Rule "{name}" {field_name} mentions "{match.group(0)}", which doesn\'t match '
                        f"any declared variable's value — possible undeclared parameter."
                    )

    return errors, warnings


def _format_variable_value(value) -> str:
    if isinstance(value, dict) and "amount" in value and "unit" in value:
        return f'{value["amount"]} {value["unit"]}'
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if value is None:
        return "(unresolved)"
    return str(value)


def render_policy_text(policy_object: dict) -> str:
    """Flattens the validated policy_object into the single natural-language
    string the actual codegen pipeline (pk-sandbox-pipeline /execute) expects
    as `policy_text` — that API takes plain text, not structured JSON, so this
    is the last-mile translation. Deterministic on purpose: the policy_object
    is already disambiguated (event vs. condition vs. exception, every value
    named), so re-flattening it to prose is a formatting problem, not one
    that needs another model call — and staying deterministic means this
    never introduces a NEW hallucination on top of an already-validated
    object."""
    lines = [policy_object.get("policy_name", "Untitled policy"), ""]
    if policy_object.get("policy_description"):
        lines += [policy_object["policy_description"], ""]

    for rule in policy_object.get("rules", []):
        lines.append(f'## {rule.get("rule_name", "Untitled rule")}')
        when = rule.get("when") or {}
        if when.get("event"):
            lines.append(f'Trigger: {when["event"]}')
        conditions = when.get("conditions") or []
        if conditions:
            lines.append("Conditions: " + "; ".join(conditions))
        lines.append("")
        lines.append("Procedure:")
        for i, step in enumerate(rule.get("procedure") or [], 1):
            lines.append(f"{i}. {step}")
        exceptions = rule.get("exceptions") or []
        if exceptions:
            lines.append("")
            lines.append("Exceptions:")
            for exc in exceptions:
                lines.append(f"- {exc}")
        lines.append("")

    variables = policy_object.get("variables") or []
    if variables:
        lines.append("## Parameters")
        for var in variables:
            desc = f' — {var["description"]}' if var.get("description") else ""
            lines.append(f'- {var.get("name")}: {_format_variable_value(var.get("value"))}{desc}')
        lines.append("")

    shared_entities = policy_object.get("shared_entities") or []
    if shared_entities:
        lines.append("## Objects tracked across rules")
        for se in shared_entities:
            fields = ", ".join(se.get("fields") or [])
            lines.append(f'- {se.get("name")}: {se.get("description", "")} (fields: {fields})')
        lines.append("")

    unsupported = policy_object.get("unsupported_features") or []
    if unsupported:
        lines.append("## Known limitations")
        for u in unsupported:
            lines.append(f"- {u}")
        lines.append("")

    ambiguities = policy_object.get("ambiguities") or []
    if ambiguities:
        lines.append("## Open questions — not yet resolved")
        for a in ambiguities:
            lines.append(f"- {a}")
        lines.append("")

    return "\n".join(lines).strip()
