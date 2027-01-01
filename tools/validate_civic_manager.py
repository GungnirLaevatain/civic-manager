#!/usr/bin/env python3
"""Static validation for the generated Civic Manager mod.

This cannot prove that the game's own DLC/scripted-trigger references are valid,
but it does check everything this generator controls: braces, duplicate IDs,
event targets, option counts, trigger references, localisation keys, force-add
targets, duplicate prevention, report consistency, and absence of civic-point
checks.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pdx_script import extract_block, read_text  # noqa: E402

EVENT_NAMESPACE = "cm_bureau"
LOC_RE = re.compile(r'^\s*([A-Za-z0-9_.\-]+)\s*:\s*(?:\d+\s*)?\"(.*)\"\s*$')
TRIGGER_DEF_RE = re.compile(r"(?m)^(cm_bureau_[A-Za-z0-9_]+) = \{")
EVENT_DEF_RE = re.compile(r"(?m)^country_event = \{")
EVENT_ID_RE = re.compile(r"(?m)^\s*id = (cm_bureau\.\d+)\s*$")
EVENT_REF_RE = re.compile(r"country_event = \{ id = (cm_bureau\.\d+) \}")
FORCE_ADD_RE = re.compile(r"force_add_civic = (civic_[A-Za-z0-9_]+)")
FORCE_REM_RE = re.compile(r"force_remove_civic = (civic_[A-Za-z0-9_]+)")
OPTION_RE = re.compile(r"(?m)^    option = \{")
NAME_RE = re.compile(r"(?m)^        name = (cm_bureau_[A-Za-z0-9_]+)\s*$")
TOOLTIP_RE = re.compile(r"(?m)^        custom_tooltip = (cm_bureau_[A-Za-z0-9_]+)\s*$")


def brace_check(text: str) -> str | None:
    depth = 0
    in_str = False
    i = 0
    while i < len(text):
        c = text[i]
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
                    return "extra closing brace"
        i += 1
    if in_str:
        return "unclosed string"
    if depth:
        return f"unbalanced braces (depth {depth})"
    return None


def parse_loc(path: Path) -> tuple[dict[str, str] | None, list[str]]:
    errors: list[str] = []
    out: dict[str, str] = {}
    if not path.is_file():
        return None, [f"missing localisation file: {path}"]
    for no, line in enumerate(read_text(str(path)).splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#") or line.startswith("l_"):
            continue
        m = LOC_RE.match(line)
        if not m:
            errors.append(f"{path.name}:{no}: unparsable localisation line")
            continue
        k, v = m.group(1), m.group(2)
        if k in out:
            errors.append(f"{path.name}:{no}: duplicate localisation key {k}")
        out[k] = v
    return out, errors


def collect_definitions(text: str, regex: re.Pattern[str], label: str, errors: list[str]) -> list[tuple[int, str, str]]:
    rows = []
    for m in regex.finditer(text):
        try:
            body, _ = extract_block(text, m.end() - 1)
        except ValueError as exc:
            errors.append(f"{label}: unclosed block at offset {m.start()}: {exc}")
            continue
        rows.append((m.start(), m.group(1) if m.groups() else "", body))
    return rows


def validate(mod_root: Path, report_path: Path | None = None, verbose: bool = False) -> bool:
    errors: list[str] = []
    if report_path is None:
        report_path = HERE / "report" / "catalogue_report.json"
    try:
        report = json.loads(read_text(str(report_path)))
    except Exception as exc:
        _report_fail(f"missing/unreadable report: {exc}", verbose)
        return False

    paths = {
        "decisions": mod_root / "common" / "decisions" / "civic_manager_decisions.txt",
        "triggers": mod_root / "common" / "scripted_triggers" / "civic_manager_triggers.txt",
        "add_events": mod_root / "events" / "civic_manager_add_events.txt",
        "remove_events": mod_root / "events" / "civic_manager_remove_events.txt",
        "zh": mod_root / "localisation" / "simp_chinese" / "civic_manager_l_simp_chinese.yml",
        "en": mod_root / "localisation" / "english" / "civic_manager_l_english.yml",
    }
    texts: dict[str, str] = {}
    for name, p in paths.items():
        if not p.is_file():
            errors.append(f"missing generated file: {p}")
            continue
        texts[name] = read_text(str(p))
        if name not in ("zh", "en"):
            err = brace_check(texts[name])
            if err:
                errors.append(f"{p.name}: {err}")

    if errors:
        return _report_fail(errors, verbose)

    zh, e1 = parse_loc(paths["zh"])
    en, e2 = parse_loc(paths["en"])
    errors.extend(e1)
    errors.extend(e2)
    assert zh is not None and en is not None
    if set(zh) != set(en):
        errors.append(f"localisation key mismatch: zh-only={sorted(set(zh)-set(en))[:5]} en-only={sorted(set(en)-set(zh))[:5]}")

    required_loc: set[str] = set()
    # Decisions: title, desc, short effect, and the custom tooltip in effect.
    for dec in ("cm_bureau_decision_add", "cm_bureau_decision_remove"):
        required_loc.update([dec, dec + "_desc", dec + "_effects_short"])
        if dec not in texts["decisions"]:
            errors.append(f"missing decision definition: {dec}")
    required_loc.add("cm_bureau_decision_add_effect_tip")
    required_loc.add("cm_bureau_decision_remove_effect_tip")

    # Trigger definitions.
    trigger_defs = collect_definitions(texts["triggers"], TRIGGER_DEF_RE, "triggers", errors)
    trigger_names: set[str] = set()
    trigger_bodies: dict[str, str] = {}
    for _pos, name, body in trigger_defs:
        if name in trigger_names:
            errors.append(f"duplicate scripted trigger: {name}")
        trigger_names.add(name)
        trigger_bodies[name] = body
        if not body.strip():
            errors.append(f"empty scripted trigger: {name}")
        if re.search(r"has_(?:unused|total)_civic_points", body, re.I):
            errors.append(f"forbidden civic-point check in scripted trigger: {name}")

    # Events.
    event_ids: set[int] = set()
    event_bodies: dict[int, str] = {}
    event_sources: dict[int, str] = {}
    for file_key in ("add_events", "remove_events"):
        text = texts[file_key]
        events = collect_definitions(text, EVENT_DEF_RE, file_key, errors)
        for _pos, _zero, body in events:
            m = EVENT_ID_RE.search(body)
            if not m:
                errors.append(f"{file_key}: event without an id")
                continue
            eid = int(m.group(1).split(".")[-1])
            if eid in event_ids:
                errors.append(f"duplicate event id: {eid}")
            event_ids.add(eid)
            event_bodies[eid] = body
            event_sources[eid] = file_key

            # Each option must have a name plus valid, defined localisation.
            option_count = len(OPTION_RE.findall(body))
            if option_count == 0:
                errors.append(f"event {eid}: has no options")
            if option_count > 8:
                errors.append(f"event {eid}: has {option_count} options (max intended 8)")
            for key in NAME_RE.findall(body):
                required_loc.add(key)
            for key in TOOLTIP_RE.findall(body):
                required_loc.add(key)
            # title / desc at event top-level
            for field in ("title", "desc"):
                fm = re.search(r"(?m)^    " + field + r" = (cm_bureau_[A-Za-z0-9_]+)\s*$", body)
                if not fm:
                    errors.append(f"event {eid}: missing {field} key")
                else:
                    required_loc.add(fm.group(1))

    # Top-level decision fields localization keys.
    for field in ("custom_tooltip",):
        for key in re.findall(r"(?m)^\s+" + field + r" = (cm_bureau_[A-Za-z0-9_]+)\s*$", texts["decisions"]):
            required_loc.add(key)

    # Every localization key used by generated UI must exist in both languages.
    for key in sorted(required_loc):
        if key not in zh:
            errors.append(f"missing zh localisation: {key}")
        if key not in en:
            errors.append(f"missing en localisation: {key}")
    if "cm_bureau_add_confirm" not in zh or "cm_bureau_remove_confirm" not in zh:
        errors.append("missing confirm/cancel labels in localisation")

    # Event references.
    all_event_text = texts["add_events"] + "\n" + texts["remove_events"] + "\n" + texts["decisions"]
    for ref in EVENT_REF_RE.findall(all_event_text):
        eid = int(ref.split(".")[-1])
        if eid not in event_ids:
            errors.append(f"reference to undefined event: {ref}")

    # Scripted-trigger invocations used inside events.
    for name in re.findall(r"(?m)^\s+(cm_bureau_[A-Za-z0-9_]+) = yes\s*$", texts["add_events"] + "\n" + texts["remove_events"]):
        if name not in trigger_names:
            errors.append(f"event references undefined scripted trigger: {name}")

    # Force-add and force-remove targets must be in the report catalogues.
    add_rows = report.get("add_entries", [])
    add_ids = {e["id"] for e in add_rows}
    remove_rows = report.get("remove_entries", [])
    remove_ids = {e["id"] for e in remove_rows}
    if len(remove_ids) != len(remove_rows):
        errors.append("duplicate ids in remove_entries report")
    for cid in FORCE_ADD_RE.findall(texts["add_events"]):
        if cid not in add_ids:
            errors.append(f"force_add_civic target is not in add report: {cid}")
    for cid in FORCE_REM_RE.findall(texts["remove_events"]):
        if cid not in remove_ids:
            errors.append(f"force_remove_civic target is not in remove catalogue: {cid}")
    # Each add trigger belongs to exactly one report entry.  Multiple report
    # entries may share the same civic ID (one per source mod); their triggers
    # must still be unique because each carries its own condition set.
    add_trigger_names = {n for n in trigger_names if n.startswith("cm_bureau_add_civic_")}
    expected_add_triggers = {e.get("trigger") for e in add_rows if e.get("trigger")}
    if len(expected_add_triggers) != len(add_rows):
        errors.append("duplicate or missing trigger names in add_entries report")
    if add_trigger_names != expected_add_triggers:
        errors.append(f"add trigger/report mismatch: extra={sorted(add_trigger_names-expected_add_triggers)[:5]} missing={sorted(expected_add_triggers-add_trigger_names)[:5]}")
    for row in add_rows:
        n = row.get("trigger", "")
        cid = row.get("id", "")
        if n != f"cm_bureau_add_civic_s{row.get('source_idx')}_{cid}":
            errors.append(f"add trigger name does not match source version: {n}")
        body = trigger_bodies.get(n, "")
        if not re.search(r"NOT\s*=\s*\{\s*has_civic\s*=\s*" + re.escape(cid) + r"\s*\}", body, re.S):
            errors.append(f"add trigger lacks NOT has_civic anti-duplicate guard: {n}")

    # Option triggers referencing generated triggers must exist.
    for fk in ("add_events", "remove_events"):
        for name in re.findall(r"(?m)^\s+(cm_bureau_(?:add|remove)_(?:civic|source)_[A-Za-z0-9_]+) = yes\s*$", texts[fk]):
            if name not in trigger_names:
                errors.append(f"undefined trigger referenced from event: {name}")

    # Hub/source triggers should not be empty OR blocks.
    for n, body in trigger_bodies.items():
        if n.startswith(("cm_bureau_add_source_", "cm_bureau_remove_source_")) and not re.search(r"\b(?:cm_bureau_add_civic_|has_civic\s*=)", body):
            errors.append(f"empty source summary trigger: {n}")

    # Event ID range / counts consistency.
    counts = report.get("counts", {})
    if counts.get("generated_events") != len(event_ids):
        errors.append(f"report event count mismatch: report={counts.get('generated_events')} actual={len(event_ids)}")
    if counts.get("generated_scripted_triggers") != len(trigger_names):
        errors.append(f"report trigger count mismatch: report={counts.get('generated_scripted_triggers')} actual={len(trigger_names)}")
    if counts.get("add_menu_entries") != len(add_rows):
        errors.append("report add entry count mismatch")

    # Localisation values should not contain unresolved generator variables and
    # should not be empty for keys we generated.
    for k in required_loc:
        if not zh.get(k, "").strip():
            errors.append(f"empty zh text: {k}")
        if not en.get(k, "").strip():
            errors.append(f"empty en text: {k}")
    for k, v in list(zh.items()) + list(en.items()):
        if re.search(r"[$§£\[\]]", v):
            errors.append(f"live loc markup/variable left in generated display text {k}")
            break

    return _report_fail(errors, verbose)


def _report_fail(errors, verbose: bool) -> bool:
    if errors:
        print(f"VALIDATION FAILED ({len(errors)} issue(s)):", file=sys.stderr)
        for e in errors[:80]:
            print("  - " + e, file=sys.stderr)
        if len(errors) > 80:
            print(f"  ... and {len(errors)-80} more", file=sys.stderr)
        return False
    if verbose:
        print("Static validation passed: braces, ids, references, localisation, guards, report.")
    return True


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--mod-root", default=str(HERE.parent))
    ap.add_argument("--report", default=str(HERE / "report" / "catalogue_report.json"))
    args = ap.parse_args()
    raise SystemExit(0 if validate(Path(args.mod_root), Path(args.report), verbose=True) else 1)
