"""Compile Stellaris government-requirement DSL into normal runtime triggers.

This is intentionally conservative: if a requirement contains a construct this
compiler does not know how to express as a normal trigger, it raises RuleError
and the civic is omitted from the Add menu.  Removal never depends on this
compiler, so an unsupported Add rule does not make a civic impossible to remove.
"""
from __future__ import annotations

import re
from typing import Iterable

from pdx_script import Block, InlineLoader, render_scalar

LOGIC = {"or": "OR", "and": "AND", "not": "NOT", "nor": "NOR"}
DOMAINS = {
    "ethics",
    "authority",
    "civics",
    "origin",
    "country_type",
    "graphical_culture",
    "traits",
    "preferred_planet_class",
    "species_archetype",
    "species_class",
    "ship_categories",
}
META = {
    "text",
    "show_if_met",
    "show_at_empire_creation",
    "show_if_trigger_false",
    "show_trigger_if_true",
}
VALUE_RE = re.compile(r"^[A-Za-z0-9_.:\-]+$")


class RuleError(ValueError):
    pass


def _indent(lines: Iterable[str], spaces: int = 4) -> list[str]:
    prefix = " " * spaces
    return [prefix + line if line else line for line in lines]


def _block(key: str, inner: list[str]) -> list[str]:
    if not inner:
        return []
    return [f"{key} = {{", *_indent(inner), "}"]


def _scalar_trigger(domain: str, value: str) -> str:
    if not isinstance(value, str) or not VALUE_RE.match(value):
        raise RuleError(f"{domain}: invalid requirement value {value!r}")
    if value.startswith("$") or "@" in value:
        raise RuleError(f"{domain}: unresolved variable in requirement {value!r}")
    direct = {
        "ethics": "has_ethic",
        "authority": "has_authority",
        "civics": "has_civic",
        "origin": "has_origin",
        "country_type": "is_country_type",
        "graphical_culture": "graphical_culture",
        "preferred_planet_class": "ideal_planet_class",
        "species_class": "is_species_class",
        "traits": "has_trait",
        "species_archetype": "is_archetype",
    }
    if domain not in direct:
        raise RuleError(f"unsupported government requirement domain: {domain}")
    return f"{direct[domain]} = {value}"


def _domain_items(block: Block, domain: str, path: str) -> list[str]:
    lines: list[str] = []
    for key, value in block.items:
        kl = key.lower()
        if kl in META:
            continue
        if kl in ("value", "trait"):
            if domain != "traits" and kl == "trait":
                raise RuleError(f"{path}: 'trait' used outside a traits block")
            if not isinstance(value, str):
                raise RuleError(f"{path}: {key} must be a scalar")
            lines.append(_scalar_trigger(domain, value))
        elif kl in LOGIC:
            if not isinstance(value, Block):
                raise RuleError(f"{path}: {key} must be a block")
            inner = _domain_items(value, domain, path + "/" + key)
            lines.extend(_block(LOGIC[kl], inner))
        elif kl == "country_trigger":
            if not isinstance(value, Block):
                raise RuleError(f"{path}: country_trigger must be a block")
            inner = translate_mixed(value, path + "/country_trigger")
            # country_trigger is a government-requirement keyword, not a
            # normal trigger.  In normal-trigger output its contents are
            # simply part of the surrounding block.
            lines.extend(inner)
        elif kl == "inline_script":
            # InlineLoader should already have expanded these.  Reaching this is
            # a bug worth reporting rather than silently dropping a requirement.
            raise RuleError(f"{path}: unexpanded inline_script inside {domain}")
        else:
            raise RuleError(f"{path}: unsupported key {key!r} inside {domain}")
    return lines


def _domain(key: str, block: Block, path: str) -> list[str]:
    domain = key.lower()
    if domain not in DOMAINS:
        raise RuleError(f"{path}: unknown domain {key!r}")
    if domain == "ship_categories":
        raise RuleError(f"{path}: ship_categories requirements are not safely translatable")
    inner = _domain_items(block, domain, path + "/" + key)
    if not inner:
        # An empty requirement list imposes no requirement.
        return []
    if domain in ("species_archetype", "traits"):
        # is_archetype / trait requirements are evaluated on a species scope.
        # Government requirements are tied to the founder species.
        return _block("founder_species", inner)
    return inner


def _normal_block(key: str, block: Block, path: str) -> list[str]:
    """Translate a normal-trigger-shaped block, allowing embedded DSL if any."""
    inner = translate_mixed(block, path + "/" + key)
    if not inner:
        return []
    return [f"{key} = {{", *_indent(inner), "}"]


def translate_mixed(block: Block, path: str = "condition") -> list[str]:
    lines: list[str] = []
    for key, value in block.items:
        kl = key.lower()
        if kl in META:
            continue
        if kl in DOMAINS:
            if not isinstance(value, Block):
                raise RuleError(f"{path}/{key}: government domain must be a block")
            lines.extend(_domain(key, value, path))
        elif kl in LOGIC:
            if not isinstance(value, Block):
                raise RuleError(f"{path}/{key}: logic block must be a block")
            inner = translate_mixed(value, path + "/" + key)
            lines.extend(_block(LOGIC[kl], inner))
        elif kl == "country_trigger":
            if not isinstance(value, Block):
                raise RuleError(f"{path}/{key}: country_trigger must be a block")
            lines.extend(translate_mixed(value, path + "/" + key))
        elif kl == "inline_script":
            raise RuleError(f"{path}: unexpanded inline_script")
        elif kl in ("success_text", "fail_text"):
            # Parameters of custom_tooltip or similar normal triggers.
            lines.append(f"{key} = {render_scalar(value)}")
        elif value is None:
            lines.append(str(key))
        elif isinstance(value, Block):
            lines.extend(_normal_block(key, value, path))
        else:
            if kl == "value":
                raise RuleError(f"{path}: 'value' appears outside a government requirement domain")
            lines.append(f"{key} = {render_scalar(value)}")
    return lines


def compile_government_rule(block: Block, loader: InlineLoader, path: str = "rule") -> list[str]:
    expanded = loader.expand(block)
    return translate_mixed(expanded, path)


def compile_normal_fragment(raw: str) -> list[str]:
    """Validate a raw normal-trigger fragment and return its non-comment lines.

    playable and modification.add are already normal triggers, so they are kept
    verbatim.  This routine only verifies balanced braces and strips blank edges.
    """
    depth = 0
    in_str = False
    i = 0
    while i < len(raw):
        c = raw[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth < 0:
                    raise RuleError("unbalanced closing brace in normal trigger")
        i += 1
    if in_str:
        raise RuleError("unclosed string in normal trigger")
    if depth != 0:
        raise RuleError("unclosed block in normal trigger")
    # Keep original indentation inside fragments; callers indent as needed.
    return raw.strip("\n\r\t ").splitlines()


def simplify_trivial_always(lines: Iterable[str]) -> str | None:
    """Return 'yes'/'no' when the whole compiled list is just always = yes/no."""
    meaningful = [ln.strip() for ln in lines if ln.strip()]
    if len(meaningful) != 1:
        return None
    m = re.fullmatch(r"always\s*=\s*(yes|no)", meaningful[0], re.I)
    return m.group(1).lower() if m else None
