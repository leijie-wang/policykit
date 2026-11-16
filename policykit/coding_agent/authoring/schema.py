"""Bounded JSON documents shared by the conversation and saved policy drafts."""
import json
import math
import re
from rest_framework.exceptions import ValidationError


def bounded(value):
    if len(json.dumps(value)) > 250000:
        raise ValidationError("The authoring draft is too large.")


def text_fields(value, keys):
    for key in keys:
        if value.get(key) is not None and not isinstance(value[key], str):
            raise ValidationError(f"{key} must be text.")


def string_list(value):
    return isinstance(value, list) and len(value) <= 100 and all(isinstance(item, str) for item in value)


def validate_fields(fields):
    if not isinstance(fields, list) or len(fields) > 50:
        raise ValidationError("A block can contain up to 50 fields.")
    names = set()
    for field in fields:
        if not isinstance(field, dict):
            raise ValidationError("Invalid draft field.")
        name = field.get("name", field.get("id"))
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", name) or name in names:
            raise ValidationError("Field names must be unique simple names within a block.")
        names.add(name)
        text_fields(field, ("label", "type", "rationale", "note", "warning", "placeholder", "unit"))
        for key in ("options", "units"):
            if key in field and not string_list(field[key]):
                raise ValidationError("Field choices must be text lists.")
        for key in ("resolved", "optional", "inferred", "structural"):
            if key in field and not isinstance(field[key], bool):
                raise ValidationError(f"{key} must be a boolean.")
        for key in ("min", "max", "step"):
            if key in field and (not isinstance(field[key], (int, float)) or not math.isfinite(field[key])):
                raise ValidationError("Field limits must be numbers.")
        value = field.get("value")
        if isinstance(value, dict):
            if not isinstance(value.get("amount"), (int, float)) or not math.isfinite(value["amount"]) or not isinstance(value.get("unit"), str):
                raise ValidationError("A duration needs an amount and unit.")
        elif isinstance(value, list):
            if not string_list(value):
                raise ValidationError("Field selections must be text.")
        elif value is not None and not isinstance(value, (str, int, float, bool)):
            raise ValidationError("Invalid field value.")
    return fields


def validate_form(form):
    bounded(form)
    if not isinstance(form, dict) or not isinstance(form.get("policy_type", ""), str):
        raise ValidationError("A policy draft must have a policy type and blocks.")
    blocks = form.get("blocks", [])
    if not isinstance(blocks, list) or len(blocks) > 100:
        raise ValidationError("A draft can contain up to 100 blocks.")
    ids = set()
    for block in blocks:
        if not isinstance(block, dict) or not isinstance(block.get("id"), str):
            raise ValidationError("Each block needs an ID.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", block["id"]) or block["id"] in ids or block["id"] in ("end", "__form"):
            raise ValidationError("Block IDs must be unique simple names.")
        ids.add(block["id"])
        if block.get("type") not in ("definition", "trigger", "procedure", "action", "setting"):
            raise ValidationError("Unknown draft block type.")
        text_fields(block, ("label", "sentenceTemplate", "edgeLabel", "parentId"))
        if block.get("relation") not in (None, "branch", "otherwise"):
            raise ValidationError("Invalid branch relation.")
        variables = block.get("variables", [])
        if not isinstance(variables, list) or len(variables) > 50:
            raise ValidationError("Invalid block variables.")
        for variable in variables:
            if not isinstance(variable, dict):
                raise ValidationError("Invalid block variable.")
            text_fields(variable, ("name", "kind", "boundTo", "producedBy", "label"))
        block["fields"] = validate_fields(block.get("fields", []))
        block["label"] = block.get("label") or block["id"]
        if block.get("parentId") == "":
            block["parentId"] = None
    parents = {b["id"]: b.get("parentId") for b in blocks}
    for key in parents:
        seen = set()
        current = key
        while current is not None:
            if current in seen or current not in parents:
                raise ValidationError("Draft blocks must form a tree without missing parents or cycles.")
            seen.add(current)
            current = parents[current]
    form["blocks"] = blocks
    form["fields"] = validate_fields(form.get("fields", []))
    form.setdefault("policy_type", "")
    return form


def validate_choices(value):
    options = value.get("options")
    if options is not None:
        if not isinstance(options, list) or len(options) > 30:
            raise ValidationError("Invalid suggested responses.")
        for option in options:
            if not isinstance(option, dict) or not isinstance(option.get("label"), str):
                raise ValidationError("A suggested response needs a label.")
            text_fields(option, ("description", "viz_type"))
    matrix = value.get("matrix")
    if matrix is not None:
        if not isinstance(matrix, dict) or not string_list(matrix.get("dimensions")) or not string_list(matrix.get("mechanisms")):
            raise ValidationError("Invalid comparison matrix.")
        ratings = matrix.get("ratings")
        if not isinstance(ratings, list) or len(ratings) != len(matrix["mechanisms"]):
            raise ValidationError("Invalid comparison ratings.")
        for row in ratings:
            if not isinstance(row, list) or len(row) != len(matrix["dimensions"]) or any(not isinstance(v, (int, float)) or not 0 <= v <= 3 for v in row):
                raise ValidationError("Invalid comparison ratings.")
        if matrix.get("notes") is not None and not string_list(matrix["notes"]):
            raise ValidationError("Invalid comparison notes.")


def validate_state(value):
    bounded(value)
    if not isinstance(value, dict) or value.get("version") != 1:
        raise ValidationError("Unsupported authoring draft version.")
    if set(value) - {"version", "form", "messages", "approvals", "flow", "flow_hash", "script_form_hash", "original"}:
        raise ValidationError("Unknown authoring fields.")
    value["form"] = validate_form(value.get("form", {}))
    messages = value.setdefault("messages", [])
    if not isinstance(messages, list) or len(messages) > 100:
        raise ValidationError("Keep conversations to 100 messages per draft.")
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in ("user", "assistant") or not isinstance(message.get("text"), str):
            raise ValidationError("Invalid conversation message.")
        validate_choices(message)
    approvals = value.setdefault("approvals", {})
    if not isinstance(approvals, dict) or any(not isinstance(v, str) for v in approvals.values()):
        raise ValidationError("Invalid step review state.")
    text_fields(value, ("flow_hash", "script_form_hash"))
    if value.get("flow") is not None and not isinstance(value["flow"], dict):
        raise ValidationError("Invalid policy flow.")
    if "original" in value:
        validate_original(value["original"])
    return value


def validate_original(value):
    if not isinstance(value, dict) or set(value) - {
        'messageEdits', 'acceptedDrafts', 'userTouchedFields', 'fieldBaselineValues',
        'pendingFieldChanges', 'expandedBlocks', 'expandDecided', 'branchIndex',
        'level', 'stepId', 'policyView', 'annotations', 'community_context', 'lastRunId',
    }:
        raise ValidationError('Invalid original authoring state.')
    for key in ('acceptedDrafts', 'userTouchedFields', 'expandedBlocks', 'expandDecided'):
        if key in value and (not isinstance(value[key], list) or len(value[key]) > 5000 or any(not isinstance(v, str) for v in value[key])):
            raise ValidationError('Invalid saved authoring selections.')
    for key in ('messageEdits', 'fieldBaselineValues', 'pendingFieldChanges', 'branchIndex', 'annotations', 'community_context'):
        if key in value and not isinstance(value[key], dict):
            raise ValidationError('Invalid saved authoring values.')
    if any(not isinstance(v, str) for v in value.get('messageEdits', {}).values()):
        raise ValidationError('Member messages must be text.')
    if any(not isinstance(v, int) for v in value.get('branchIndex', {}).values()):
        raise ValidationError('Invalid branch selection.')
    for item in value.get('pendingFieldChanges', {}).values():
        if not isinstance(item, dict):
            raise ValidationError('Invalid pending field change.')
        text_fields(item, ('label',))
    if value.get('level', 1) not in (1, 2) or value.get('policyView', 'flow') not in ('flow', 'blocks'):
        raise ValidationError('Invalid authoring view.')
    text_fields(value, ('stepId', 'lastRunId'))
    annotations = value.get('annotations', {})
    if set(annotations) - {'category', 'specificity', 'notes'}:
        raise ValidationError('Invalid test annotation.')
    text_fields(annotations, ('category', 'specificity', 'notes'))
    context = value.get('community_context', {})
    if set(context) - {'description', 'member_count', 'channels'}:
        raise ValidationError('Only descriptive community context can be supplied.')
    text_fields(context, ('description',))
    if 'channels' in context and not string_list(context['channels']):
        raise ValidationError('Channel names must be a list of text.')
    if context.get('member_count') is not None and (not isinstance(context['member_count'], int) or context['member_count'] < 0):
        raise ValidationError('Member count must be a positive number.')


def clean_flow(value, form):
    bounded(value)
    if not isinstance(value, dict) or not isinstance(value.get('nodes'), list) or len(value['nodes']) > 100:
        raise ValidationError('Invalid flow projection.')
    refs = {f'{b["id"]}.{f.get("name", f.get("id"))}' for b in form['blocks'] for f in b['fields']}
    block_ids = {b['id'] for b in form['blocks']}
    nodes, ids = [], set()
    for node in value['nodes']:
        if not isinstance(node, dict) or node.get('type') not in ('trigger', 'select', 'gather', 'window', 'decide', 'act', 'escalate', 'record', 'judge'):
            raise ValidationError('Invalid flow node.')
        identifier = node.get('id')
        if not isinstance(identifier, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', identifier) or identifier in ids or identifier == 'end':
            raise ValidationError('Invalid flow node ID.')
        ids.add(identifier)
        text_fields(node, ('label', 'answer', 'message', 'who', 'format', 'rule', 'default', 'eligibility', 'reminders', 'visibility', 'weight', 'lane', 'trigger_kind'))
        for key in ('bindings', 'source_blocks'):
            if not string_list(node.get(key, [])):
                raise ValidationError('Invalid flow bindings.')
        dials = node.get('dials') or {}
        if not isinstance(dials, dict) or any(not isinstance(v, str) for v in dials.values()):
            raise ValidationError('Invalid flow dials.')
        nodes.append({**node, 'bindings': [r for r in node.get('bindings', []) if r in refs],
                      'source_blocks': [r for r in node.get('source_blocks', []) if r in block_ids], 'dials': dials})
    edges = []
    if not isinstance(value.get('edges', []), list):
        raise ValidationError('Invalid flow edges.')
    for edge in value.get('edges', []):
        if not isinstance(edge, list) or len(edge) < 2 or not all(isinstance(s, str) for s in edge[:2]):
            continue
        if edge[0] not in ids or edge[1] not in ids | {'end'}:
            continue
        attrs = edge[2] if len(edge) > 2 and isinstance(edge[2], dict) else {}
        text_fields(attrs, ('when',))
        if not string_list(attrs.get('carries', [])):
            raise ValidationError('Invalid flow handoff.')
        edges.append([*edge[:2], attrs])
    if not nodes:
        raise ValidationError('No usable flow nodes.')
    text_fields(value, ('purpose',))
    for key in ('values', 'lanes'):
        if not string_list(value.get(key, [])):
            raise ValidationError('Invalid flow labels.')
    standing = value.get('standing', [])
    if not isinstance(standing, list) or any(not isinstance(v, dict) or not isinstance(v.get('label'), str) for v in standing):
        raise ValidationError('Invalid standing rules.')
    return {**value, 'nodes': nodes, 'edges': edges, 'lanes': value.get('lanes', []), 'values': value.get('values', []), 'standing': standing}
