#!/usr/bin/env python3
"""Generate the data for Civic Manager from the current Stellaris playset.

The generated mod never hard-codes a save game or a current civic list.  Each
enabled public (Workshop) source mod contributes its own version of every civic
it defines; the same civic ID may therefore have several source versions with
different conditions.  Each version uses its source's own rules, condition set
and localisation.  Local non-Workshop sources are excluded by default.  The
generator writes a single removal entry per civic ID, driven by the first
source version, and two decision-driven, source-paged menus.

Run this again after enabling/disabling mods or after a source mod changes its
civic definitions.  See README.md in the mod root for usage and limitations.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
MOD_ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from pdx_script import Block, InlineLoader, field_map, parse_block, read_text, split_top_level_fields, strip_comments_safe  # noqa: E402
from rule_compiler import RuleError, compile_government_rule, compile_normal_fragment, simplify_trivial_always  # noqa: E402

DEF_RE = re.compile(r"(?m)^[ \t]*(civic_[A-Za-z0-9_]+)[ \t]*=[ \t]*\{")
CJK_RE = re.compile(r"[\u3400-\u9fff]")
VAR_RE = re.compile(r"\$([A-Za-z0-9_.\-]+)\$")
LOC_LINE_RE = re.compile(r'^\s*([A-Za-z0-9_.\-]+)\s*:\s*(?:\d+\s*)?\"(.*)\"\s*(?:#.*)?$')

EVENT_NAMESPACE = "cm_bureau"
EVENT_PREFIX = EVENT_NAMESPACE + "."
TRIGGER_PREFIX = "cm_bureau_"
PAGE_SIZE = 5
HUB_PAGE_SIZE = 5

# Event ID ranges.  The generator asserts that each range is large enough.
ADD_HUB_START = 1000
ADD_HUB_END = 1099
ADD_LIST_START = 2000
ADD_LIST_END = 3999
ADD_CONFIRM_START = 4000
ADD_CONFIRM_END = 6999
ADD_FAIL_ID = 7000
REMOVE_HUB_START = 7100
REMOVE_HUB_END = 7199
REMOVE_LIST_START = 8000
REMOVE_LIST_END = 9999
REMOVE_CONFIRM_START = 10000
REMOVE_CONFIRM_END = 12999
REMOVE_FAIL_ID = 13000

DECISION_ADD = "cm_bureau_decision_add"
DECISION_REMOVE = "cm_bureau_decision_remove"

LABELS: dict[str, tuple[str, str]] = {
    "prev": ("上一页", "Previous page"),
    "next": ("下一页", "Next page"),
    "back": ("返回来源列表", "Back to source list"),
    "close": ("关闭", "Close"),
    "add_confirm": ("确认添加", "Confirm and add"),
    "remove_confirm": ("确认移除", "Confirm and remove"),
    "cancel": ("取消并返回", "Cancel and return"),
    "add_guard_tip": (
        "确认时会再次检查完整添加条件。仅在仍然合法且尚未拥有时才添加；否则不会重复添加。",
        "The full add requirement is checked again on confirmation. The civic is added only if it is still legal and not already owned; duplicates are never added.",
    ),
    "remove_guard_tip": (
        "确认时会再次检查是否拥有该理念。仅在仍拥有时强制移除。",
        "Ownership is checked again on confirmation. The civic is force-removed only if it is still owned.",
    ),
    "add_fail_title": ("添加未执行", "Civic not added"),
    "add_fail_desc": (
        "该理念已经拥有，或者当前条件已不再满足添加规则。本次没有修改任何国是。",
        "The civic is already owned, or its add requirements are no longer met. No civic was changed.",
    ),
    "remove_fail_title": ("移除未执行", "Civic not removed"),
    "remove_fail_desc": (
        "该理念已不再拥有。本次没有修改任何国是。",
        "The civic is no longer owned. No civic was changed.",
    ),
    "return_add_list": ("返回添加列表", "Back to the add list"),
    "return_remove_list": ("返回移除列表", "Back to the remove list"),
    "add_hub_desc": (
        "这里只显示当前至少有一项可添加国是的来源。DLC、政体、思潮、起源、物种与已有国是等条件按每个国是实时判断；本作弊工具不检查、也不消耗国是点数或 cost。",
        "Only sources with at least one currently addable civic are shown. DLC, government, ethics, origin, species and existing-civic requirements are evaluated per civic at runtime. This cheat tool does not check or spend civic points or cost.",
    ),
    "add_source_desc": (
        "本页只列出当前实际满足添加条件、且尚未拥有的国是。国是点数、cost 与槽位余量不受限制。若本页为空，请翻页；若所有页均为空，该来源当前没有可添加项。",
        "This page lists only civics that currently pass every add requirement and are not already owned. Civic points, cost and free slots are ignored. If this page is empty, try another page; if every page is empty the source has nothing addable right now.",
    ),
    "remove_hub_desc": (
        "这里只显示当前至少拥有一项国是的来源。是否拥有按游戏运行时状态判断；确认移除时会再次检查。作弊模式无视通常的移除限制。",
        "Only sources with at least one owned civic are shown. Ownership is checked at runtime, and again on confirmation. Cheat mode ignores normal removal restrictions.",
    ),
    "remove_source_desc": (
        "本页只显示当前实际拥有的国是。通常不可移除或移除受限的理念会标出警告；force_remove_civic 会无视这些限制。若本页为空，请翻页或返回。",
        "This page lists only civics currently owned by this empire. Civics that are normally non-removable or conditionally removable are marked with a warning; force_remove_civic ignores those restrictions.",
    ),
    "remove_warn_no": (
        "警告：该理念通常不可移除（modification = no 或未开放移除）。作弊模式将无视此限制强制移除。",
        "WARNING: this civic is normally non-removable (modification = no or removal not enabled). Cheat mode will force-remove it regardless.",
    ),
    "remove_warn_conditional": (
        "提示：该理念的通常移除受条件限制。作弊模式将无视这些条件强制移除。",
        "Note: normal removal of this civic is conditional. Cheat mode will force-remove it regardless of those conditions.",
    ),
    "remove_warn_suffix_no": ("（通常不可移除）", " (normally non-removable)"),
    "remove_warn_suffix_conditional": ("（通常移除受限）", " (normally conditional)"),
    "desc_missing": (
        "该理念没有提供本地化说明。",
        "No localized description was provided for this civic.",
    ),
    "desc_raw_modifier": (
        "原始修正项（未本地化）：",
        "Raw modifiers (not localized):",
    ),
    "desc_no_modifier": (
        "也没有找到简单的 modifier 修正项；实际效果可能由事件或脚本处理。",
        "No simple modifier block was found either; its actual effects may be handled by events or script.",
    ),
}


def log(msg: str) -> None:
    print(msg, flush=True)


def json_dump(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def split_quoted(text: str) -> list[str]:
    return re.findall(r'"((?:\\.|[^"\\])*)"', text)


def normalize_name(name: str) -> str:
    return re.sub(r"[^\w]+", "", name.casefold(), flags=re.UNICODE)


def mod_field(fields: dict[str, Any], key: str, default: str = "") -> str:
    f = fields.get(key)
    return f.value if f is not None else default


def is_workshop_source(path: str) -> bool:
    """True for Steam Workshop sources, false for local/hand-installed mods."""
    normalized = path.replace("\\", "/").lower().rstrip("/") + "/"
    return "/steamapps/workshop/content/" in normalized


def load_sources(docs_root: Path, game_dir: Path, include_local: bool = False) -> tuple[list[dict], int, list[str], list[str]]:
    dlc_load = docs_root / "dlc_load.json"
    data = json.loads(read_text(str(dlc_load)))
    enabled = data.get("enabled_mods", [])
    our_root = os.path.normcase(os.path.normpath(str(MOD_ROOT)))
    sources: list[dict] = [{
        "order": -1,
        "idx": 0,
        "id": "BASE",
        "name": "Stellaris 本体",
        "display_zh": "群星本体",
        "display_en": "Stellaris (base game)",
        "path": str(game_dir),
        "mod_file": None,
        "dependencies": [],
        "missing_dependencies": [],
    }]
    warnings: list[str] = []
    skipped_self = 0
    excluded_local: list[str] = []
    for order, rel_mod in enumerate(enabled):
        mod_file = docs_root / rel_mod
        if not mod_file.is_file():
            raise FileNotFoundError(f"dlc_load.json references a missing descriptor: {mod_file}")
        fields = field_map(read_text(str(mod_file)))
        name = mod_field(fields, "name")
        path = mod_field(fields, "path").replace("\\", "/")
        if not name or not path:
            raise ValueError(f"descriptor lacks name or path: {mod_file}")
        if os.path.normcase(os.path.normpath(path)) == our_root:
            skipped_self += 1
            continue
        if not include_local and not is_workshop_source(path):
            excluded_local.append(name)
            continue
        deps: list[str] = []
        dep_field = fields.get("dependencies")
        if dep_field is not None and dep_field.is_block:
            deps = split_quoted(dep_field.value)
        sources.append({
            "order": order,
            "idx": len(sources),
            "id": os.path.basename(path.rstrip("/")) or f"mod_{order}",
            "name": name,
            "display_zh": name,
            "display_en": name,
            "path": path,
            "mod_file": rel_mod,
            "dependencies": deps,
            "missing_dependencies": [],
        })
    # Resolve dependency names against every active source.  Matching is
    # deliberately simple and deterministic: case/space/punctuation-insensitive
    # full names, plus the published-file directory name.
    aliases: set[str] = set()
    for src in sources:
        if src["id"] != "BASE":
            aliases.add(normalize_name(src["name"]))
            aliases.add(normalize_name(src["id"]))
    for src in sources:
        for dep in src["dependencies"]:
            if normalize_name(dep) not in aliases:
                src["missing_dependencies"].append(dep)
    if skipped_self:
        warnings.append(f"当前 dlc_load 已启用本 mod；生成时已跳过自身（{skipped_self} 项），避免自引用。")
    if excluded_local:
        warnings.append(
            "默认排除非 Workshop 本地来源（不会进入定义、文本、菜单或统计）："
            + "、".join(excluded_local)
        )
    return sources, len(enabled), warnings, excluded_local


def scan_definition_versions(sources: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    """Return one definition per (source mod, civic ID) plus each ID's first definition.

    Different mods defining the same civic ID are intentionally retained as
    separate versions so their different add conditions can all be offered.
    If one mod defines the same ID twice, the last definition within that mod is
    used.  The ``original`` map keeps the first occurrence of every ID, which is
    used for the single removal entry per ID.
    """
    versions: list[dict] = []
    original: dict[str, dict] = {}
    occurrences = 0
    files_scanned = 0
    same_source_duplicates = 0
    t0 = time.time()
    for src in sources:
        common = os.path.join(src["path"], "common")
        if not os.path.isdir(common):
            continue
        source_versions: dict[str, dict] = {}
        for dp, dn, fns in os.walk(common):
            dn.sort()
            for fn in sorted(fns):
                if not fn.lower().endswith(".txt"):
                    continue
                fp = os.path.join(dp, fn)
                rel = os.path.relpath(fp, src["path"]).replace("\\", "/")
                if "civic" not in rel.lower() and "governments" not in rel.lower():
                    continue
                try:
                    text = strip_comments_safe(read_text(fp))
                except OSError:
                    continue
                files_scanned += 1
                for m in DEF_RE.finditer(text):
                    try:
                        from pdx_script import extract_block
                        body, _ = extract_block(text, m.end() - 1)
                    except ValueError:
                        log(f"WARNING unclosed civic definition: {src['name']}: {rel}: {m.group(1)}")
                        continue
                    occurrences += 1
                    cid = m.group(1)
                    meta = {
                        "id": cid,
                        "body": body,
                        "source_order": src["order"],
                        "source_idx": src["idx"],
                        "source_id": src["id"],
                        "source_name": src["name"],
                        "path": rel,
                    }
                    if cid not in original:
                        original[cid] = meta
                    if cid in source_versions:
                        same_source_duplicates += 1
                    source_versions[cid] = meta
        versions.extend(source_versions.values())
    by_id: dict[str, int] = collections.Counter(v["id"] for v in versions)
    multi_version_ids = sum(1 for n in by_id.values() if n > 1)
    log(
        f"Scan: {files_scanned} files, {occurrences} definitions, {len(original)} unique IDs; "
        f"{len(versions)} source-version entries ({multi_version_ids} IDs have multiple mod versions; "
        f"{same_source_duplicates} same-source duplicates collapsed), {time.time()-t0:.1f}s"
    )
    return versions, original


def localization_file_list(sources: list[dict]) -> list[tuple[int, int, str, str, int]]:
    rows: list[tuple[int, int, str, str, int]] = []
    for src in sources:
        loc_root = os.path.join(src["path"], "localisation")
        if not os.path.isdir(loc_root):
            continue
        for dp, dn, fns in os.walk(loc_root):
            dn.sort()
            for fn in sorted(fns):
                if not fn.lower().endswith(".yml"):
                    continue
                path = os.path.join(dp, fn)
                rel = os.path.relpath(path, loc_root).replace("\\", "/").lower()
                low = fn.lower()
                parts = rel.split("/")[:-1]
                is_zh = "simp_chinese" in parts or low.endswith("_l_simp_chinese.yml")
                is_en = ("english" in parts and "simp_chinese" not in parts) or (
                    low.endswith("_l_english.yml") and "simp_chinese" not in parts
                )
                if not (is_zh or is_en):
                    continue
                st = os.stat(path)
                rows.append((src["order"], src["idx"], path, "zh" if is_zh else "en", st.st_size))
    return rows


class SourceLocalization:
    """Localisation looked up from the source version that owns a definition.

    Base-game localisation is available as the shared vocabulary layer (resource
    names, concept variables).  For an add version from one source mod, only that
    mod's own localisation and the base vocabulary are consulted.  Another mod's
    translation or override text is not merged into that version.
    """

    def __init__(self, sources: list[dict], needed_source_idxs: set[int]):
        self.base: dict[str, dict[str, str]] = {"zh": {}, "en": {}}
        self.overlays: dict[tuple[int, str], dict[str, str]] = {}
        allowed = set(needed_source_idxs)
        allowed.add(0)  # base game
        t0 = time.time()
        files = localization_file_list(sources)
        scanned = 0
        total = 0
        for _order, idx, path, lang, _size in files:
            if idx not in allowed:
                continue
            try:
                txt = read_text(path)
            except OSError:
                continue
            target = self.base[lang] if idx == 0 else self.overlays.setdefault((idx, lang), {})
            n = 0
            for line in txt.splitlines():
                m = LOC_LINE_RE.match(line)
                if m:
                    target[m.group(1)] = m.group(2)
                    n += 1
            scanned += 1
            total += n
        log(
            f"Localisation (per-source overlays): scanned {scanned} files, loaded {total} entries "
            f"from base + {len({idx for idx, _lang in self.overlays})} source overlays, {time.time()-t0:.1f}s"
        )

    def _lookup(self, key: str, lang: str, source_idx: int) -> str | None:
        other = "en" if lang == "zh" else "zh"
        if source_idx != 0:
            layer = self.overlays.get((source_idx, lang))
            if layer is not None and key in layer:
                return layer[key]
        if key in self.base[lang]:
            return self.base[lang][key]
        if source_idx != 0:
            layer = self.overlays.get((source_idx, other))
            if layer is not None and key in layer:
                return layer[key]
        if key in self.base[other]:
            return self.base[other][key]
        return None

    def _resolve(self, text: str, lang: str, source_idx: int, seen: tuple[str, ...], depth: int) -> str:
        if depth > 14:
            return text

        def repl(m: re.Match[str]) -> str:
            key = m.group(1)
            if key in seen:
                return m.group(0)
            val = self._lookup(key, lang, source_idx)
            if val is None:
                return m.group(0)
            return self._resolve(val, lang, source_idx, seen + (key,), depth + 1)

        return VAR_RE.sub(repl, str(text))

    def text(self, key: str | None, lang: str, source_idx: int) -> str:
        if not key:
            return ""
        raw = self._lookup(key, lang, source_idx)
        if raw is None:
            return ""
        return clean_localized(self._resolve(raw, lang, source_idx, (key,), 1))


def clean_localized(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    text = re.sub(r"§.", "", text)
    text = re.sub(r"£[^£]{0,100}£", "", text)
    text = re.sub(r"\['[^']+',\s*([^\]]+)\]", r"\1", text)
    text = re.sub(r"\['[^']+'\]", "", text)
    text = re.sub(r"\[[^\]\s]+\.Get[^\]]*\]", "", text)
    text = re.sub(r"\[Get[A-Za-z0-9_]+(?:\([^\]]*\))?\]", "", text)
    text = re.sub(r"\[[A-Za-z][A-Za-z0-9_]*\.[^\]]+\]", "", text)
    # The display text is a generated snapshot, not a live loc string.  Remove
    # every unresolved loc/data variable, including exotic forms such as
    # $@script_value|0$ that the narrow resolver regex does not expand.
    text = re.sub(r"\$[^$\n]{0,200}\$", "", text)
    text = re.sub(r"[ \u00a0]+", " ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    text = "\n".join(lines).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def rule_has_comparison_operator(text: str) -> bool:
    """The custom-government AST parser only understands '=' assignments.

    A comparison inside potential/possible (including a nested country_trigger)
    would not survive a parse/rewrite round-trip, so treat it as unsupported and
    omit the civic from Add instead of risking a wrong requirement.
    """
    no_strings = re.sub(r'"(?:\\.|[^"\\])*"', '""', text)
    return bool(re.search(r"<=|>=|!=|[<>]", no_strings))


def choose_localized(zh_text: str, en_text: str, lang: str, fallback: str) -> str:
    if lang == "zh":
        if CJK_RE.search(zh_text):
            return zh_text
        return en_text or zh_text or fallback
    return en_text or zh_text or fallback


def raw_modifier_lines(entry: dict) -> list[str]:
    body = entry["body"]
    fm = field_map(body)
    mod = fm.get("modifier")
    if mod is None or not mod.is_block:
        return []
    lines: list[str] = []
    for ln in mod.value.splitlines():
        s = re.sub(r"\s+", " ", ln.strip())
        if s:
            lines.append(s)
    return lines


def fallback_description(entry: dict, lang: str) -> str:
    head = LABELS["desc_missing"][0 if lang == "zh" else 1]
    mods = raw_modifier_lines(entry)
    if mods:
        shown = mods[:18]
        body = "\n".join(shown)
        if len(mods) > len(shown):
            body += "\n…"
        return head + "\n\n" + LABELS["desc_raw_modifier"][0 if lang == "zh" else 1] + "\n" + body
    return head + "\n" + LABELS["desc_no_modifier"][0 if lang == "zh" else 1]


def make_entry(raw_entry: dict, sources: list[dict], loc: SourceLocalization) -> dict:
    cid = raw_entry["id"]
    source_idx = raw_entry["source_idx"]
    body = raw_entry["body"]
    fm = field_map(body)
    name_z = loc.text(cid, "zh", source_idx)
    name_e = loc.text(cid, "en", source_idx)
    name_z = re.sub(r"\s+", " ", name_z).strip()
    name_e = re.sub(r"\s+", " ", name_e).strip()

    desc_keys: list[str] = []
    desc_field = fm.get("description")
    if desc_field is not None and not desc_field.is_block and desc_field.value:
        desc_keys.append(desc_field.value)
    for suffix in ("_effects", "_effect", "_effect_tooltip", "_desc", "_effects_desc", "_tooltip"):
        k = cid + suffix
        if k not in desc_keys:
            desc_keys.append(k)
    desc_z = ""
    desc_e = ""
    for k in desc_keys:
        dz = loc.text(k, "zh", source_idx)
        de = loc.text(k, "en", source_idx)
        if dz or de:
            desc_z, desc_e = dz, de
            break

    disp_z = choose_localized(name_z, name_e, "zh", cid)
    disp_e = choose_localized(name_z, name_e, "en", cid)
    display_desc_z = choose_localized(desc_z, desc_e, "zh", "") if (desc_z or desc_e) else fallback_description(raw_entry, "zh")
    display_desc_e = choose_localized(desc_z, desc_e, "en", "") if (desc_z or desc_e) else fallback_description(raw_entry, "en")

    # placeholder/dummy detection: the old snapshot had 97 definitions that were
    # only `potential = { always = no }`.  Keep that exact conservative test.
    dummy = False
    pot = fm.get("potential")
    if pot is not None and pot.is_block and len(fm) == 1:
        try:
            pb = parse_block(pot.value)
            dummy = pb.first("always") == "no" and len(pb.items) == 1
        except Exception:
            dummy = False

    # Removal warning classification.
    mod_field = fm.get("modification")
    warning = "none"
    add_allowed = True
    add_mod_lines: list[str] = []
    if mod_field is not None:
        if not mod_field.is_block:
            v = mod_field.value.strip().lower()
            if v == "no":
                warning = "hard_no"
                add_allowed = False
            elif v == "yes":
                warning = "none"
            else:
                warning = "conditional"
        else:
            mf = field_map(mod_field.value)
            addf = mf.get("add")
            removef = mf.get("remove")
            if removef is None:
                warning = "hard_no"
            elif removef.is_block:
                rv = re.sub(r"\s+", " ", removef.value.strip())
                if rv == "always = no":
                    warning = "hard_no"
                elif rv in ("", "always = yes"):
                    warning = "none"
                else:
                    warning = "conditional"
            else:
                rv = removef.value.strip().lower()
                warning = "none" if rv in ("yes", "true") else ("hard_no" if rv in ("no", "false") else "conditional")
            if addf is None:
                add_allowed = False
            elif addf.is_block:
                try:
                    add_mod_lines = compile_normal_fragment(addf.value)
                except RuleError as exc:
                    add_allowed = False
                    raw_entry["add_error"] = f"modification.add: {exc}"
            elif addf.value.strip().lower() in ("yes", "true"):
                add_mod_lines = []
            else:
                add_allowed = False
    else:
        warning = "none"

    src = sources[raw_entry["source_idx"]]
    entry = {
        "id": cid,
        "source_idx": raw_entry["source_idx"],
        "source_name": raw_entry["source_name"],
        "source_display_zh": src["display_zh"],
        "source_display_en": src["display_en"],
        "name_zh": disp_z,
        "name_en": disp_e,
        "desc_zh": display_desc_z,
        "desc_en": display_desc_e,
        "dummy": dummy,
        "removal_warning": warning,
        "add_allowed": add_allowed,
        "add_mod_lines": add_mod_lines,
        "body": body,
        "raw": raw_entry,
    }
    return entry


def compile_add(entry: dict, loader: InlineLoader) -> tuple[bool, str | None, list[str]]:
    """Return (included, skip_reason, trigger body lines)."""
    raw = entry["raw"]
    if entry["dummy"]:
        return False, "placeholder dummy (potential = always = no only)", []
    if entry["raw"].get("missing_dependency_source"):
        return False, "source has missing hard dependency: " + ", ".join(entry["raw"]["missing_dependency_source"]), []
    if not entry["add_allowed"]:
        reason = entry["raw"].get("add_error") or "modification does not allow adding after empire creation"
        return False, reason, []
    fm = field_map(entry["body"])
    try:
        playable_lines: list[str] = []
        playable = fm.get("playable")
        if playable is not None:
            if playable.is_block:
                playable_lines = compile_normal_fragment(playable.value)
            elif playable.value.strip().lower() in ("no", "false"):
                playable_lines = ["always = no"]
            elif playable.value.strip().lower() not in ("yes", "true"):
                raise RuleError(f"playable: unsupported scalar {playable.value!r}")
        potential_lines: list[str] = []
        potential = fm.get("potential")
        if potential is not None:
            if potential.is_block:
                if rule_has_comparison_operator(potential.value):
                    raise RuleError("potential uses a comparison operator not supported by the DSL compiler")
                potential_lines = compile_government_rule(parse_block(potential.value), loader, f"{entry['id']}/potential")
            elif potential.value.strip().lower() in ("no", "false"):
                potential_lines = ["always = no"]
            elif potential.value.strip().lower() not in ("yes", "true"):
                raise RuleError(f"potential: unsupported scalar {potential.value!r}")
        possible_lines: list[str] = []
        possible = fm.get("possible")
        if possible is not None:
            if possible.is_block:
                if rule_has_comparison_operator(possible.value):
                    raise RuleError("possible uses a comparison operator not supported by the DSL compiler")
                possible_lines = compile_government_rule(parse_block(possible.value), loader, f"{entry['id']}/possible")
            elif possible.value.strip().lower() in ("no", "false"):
                possible_lines = ["always = no"]
            elif possible.value.strip().lower() not in ("yes", "true"):
                raise RuleError(f"possible: unsupported scalar {possible.value!r}")
        # The user explicitly wants a cheat tool: civic points and cost are not
        # consulted.  Nothing in these generated checks adds such a requirement.
        for lines in (playable_lines, potential_lines, possible_lines, entry["add_mod_lines"]):
            if simplify_trivial_always(lines) == "no":
                return False, "unconditionally disabled (always = no)", []
        parts: list[str] = []
        for lines in (playable_lines, potential_lines, possible_lines, entry["add_mod_lines"]):
            meaningful = [ln for ln in lines if ln.strip()]
            if simplify_trivial_always(meaningful) == "yes":
                continue
            parts.extend(ln for ln in lines if ln.strip())
        parts.append("NOT = {")
        parts.append(f"    has_civic = {entry['id']}")
        parts.append("}")
        return True, None, parts
    except (RuleError, ValueError, RecursionError) as exc:
        return False, str(exc), []


def chunked(items: list, size: int) -> list[list]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def make_groups(entries: list[dict], sources: list[dict], action: str) -> list[dict]:
    by: dict[int, list[dict]] = collections.defaultdict(list)
    for e in entries:
        by[e["source_idx"]].append(e)
    groups = []
    for src in sources:
        es = by.get(src["idx"], [])
        if not es:
            continue
        es.sort(key=lambda e: ((e["name_zh"] if action == "add" else e["name_zh"]).casefold(), e["id"]))
        groups.append({
            "source": src,
            "source_idx": src["idx"],
            "entries": es,
            "action": action,
            "summary_trigger": f"{TRIGGER_PREFIX}{action}_source_{src['idx']}",
        })
    return groups


def ind(lines: list[str], n: int) -> list[str]:
    prefix = " " * n
    return [prefix + ln if ln else "" for ln in lines]


def option_name_key(entry: dict, action: str) -> str:
    return f"cm_bureau_{action}_entry_{entry['_key_index']}_name"


def option_tip_key(entry: dict, action: str) -> str:
    return f"cm_bureau_{action}_entry_{entry['_key_index']}_tip"


def confirm_desc_key(entry: dict, action: str) -> str:
    return f"cm_bureau_{action}_confirm_{entry['_key_index']}_desc"


def make_entry_ui_texts(entry: dict, action: str) -> tuple[str, str, str, str, str, str]:
    """Return zh/en option names and tooltips, and zh/en confirmation bodies."""
    cid = entry["id"]
    desc_z = entry["desc_zh"] or fallback_description(entry["raw"], "zh")
    desc_e = entry["desc_en"] or fallback_description(entry["raw"], "en")
    if action == "add":
        name_z = entry["name_zh"]
        name_e = entry["name_en"]
        opt_tip_z = desc_z
        opt_tip_e = desc_e
        body_z = (
            f"即将添加国是：{name_z}\n"
            f"内部 ID：{cid}\n"
            f"来源：{entry['source_display_zh']}\n\n"
            f"{desc_z}\n\n"
            "此操作不检查、也不消耗国是点数或理念槽位；仅在确认时仍满足规则且尚未拥有时生效。"
        )
        body_e = (
            f"Civic to add: {name_e}\n"
            f"Internal ID: {cid}\n"
            f"Source: {entry['source_display_en']}\n\n"
            f"{desc_e}\n\n"
            "This action does not check or spend civic points or slots. It takes effect only if the civic still passes its rules and is not already owned when you confirm."
        )
        return name_z, name_e, opt_tip_z, opt_tip_e, body_z, body_e

    warning_z = ""
    warning_e = ""
    suffix_z = ""
    suffix_e = ""
    if entry["removal_warning"] == "hard_no":
        warning_z = LABELS["remove_warn_no"][0]
        warning_e = LABELS["remove_warn_no"][1]
        suffix_z = LABELS["remove_warn_suffix_no"][0]
        suffix_e = LABELS["remove_warn_suffix_no"][1]
    elif entry["removal_warning"] == "conditional":
        warning_z = LABELS["remove_warn_conditional"][0]
        warning_e = LABELS["remove_warn_conditional"][1]
        suffix_z = LABELS["remove_warn_suffix_conditional"][0]
        suffix_e = LABELS["remove_warn_suffix_conditional"][1]
    name_z = entry["name_zh"] + suffix_z
    name_e = entry["name_en"] + suffix_e
    opt_tip_z = desc_z + (("\n\n" + warning_z) if warning_z else "")
    opt_tip_e = desc_e + (("\n\n" + warning_e) if warning_e else "")
    warn_block_z = (("\n\n" + warning_z) if warning_z else "")
    warn_block_e = (("\n\n" + warning_e) if warning_e else "")
    body_z = (
        f"即将移除国是：{entry['name_zh']}\n"
        f"内部 ID：{cid}\n"
        f"来源：{entry['source_display_zh']}\n\n"
        f"{desc_z}{warn_block_z}\n\n"
        "此操作使用 force_remove_civic，无视通常的移除限制与条件。"
    )
    body_e = (
        f"Civic to remove: {entry['name_en']}\n"
        f"Internal ID: {cid}\n"
        f"Source: {entry['source_display_en']}\n\n"
        f"{desc_e}{warn_block_e}\n\n"
        "This action uses force_remove_civic and ignores normal removal restrictions and conditions."
    )
    return name_z, name_e, opt_tip_z, opt_tip_e, body_z, body_e


class Output:
    def __init__(self) -> None:
        self.loc: dict[str, dict[str, str]] = {"zh": {}, "en": {}}
        self.event_ids: set[int] = set()
        self.add_events: list[str] = []
        self.remove_events: list[str] = []
        self.triggers: list[str] = []

    def add_loc(self, key: str, zh: str, en: str | None = None) -> None:
        if key in self.loc["zh"]:
            raise ValueError(f"duplicate localization key: {key}")
        self.loc["zh"][key] = zh
        self.loc["en"][key] = zh if en is None else en

    def add_global_loc(self, name: str) -> None:
        zh, en = LABELS[name]
        key = f"cm_bureau_{name}"
        self.add_loc(key, zh, en)

    def register_event(self, event_id: int) -> None:
        if not (ADD_HUB_START <= event_id <= REMOVE_FAIL_ID):
            raise ValueError(f"event id outside planned range: {event_id}")
        if event_id in self.event_ids:
            raise ValueError(f"duplicate event id: {event_id}")
        self.event_ids.add(event_id)

    def add_event(self, action: str, event_id: int, title_key: str, desc_key: str, options: list[dict]) -> None:
        self.register_event(event_id)
        lines = [
            "country_event = {",
            f"    id = {EVENT_PREFIX}{event_id}",
            f"    title = {title_key}",
            f"    desc = {desc_key}",
            "    is_triggered_only = yes",
            "",
        ]
        for opt in options:
            lines.append("    option = {")
            lines.append(f"        name = {opt['name']}")
            if opt.get("tooltip"):
                lines.append(f"        custom_tooltip = {opt['tooltip']}")
            trig = opt.get("trigger")
            if trig:
                lines.append("        trigger = {")
                for ln in trig:
                    if ln.strip():
                        lines.append("            " + ln)
                lines.append("        }")
            effect = opt.get("effect")
            if effect:
                lines.append("        hidden_effect = {")
                for ln in effect:
                    if ln.strip():
                        lines.append("            " + ln)
                lines.append("        }")
            lines.append("    }")
        lines.append("}")
        text = "\n".join(lines)
        if action == "add":
            self.add_events.append(text)
        else:
            self.remove_events.append(text)

    def add_trigger(self, name: str, body_lines: list[str]) -> None:
        if not name.startswith(TRIGGER_PREFIX):
            raise ValueError(f"trigger name lacks prefix: {name}")
        lines = [f"{name} = {{"]
        for ln in body_lines:
            if ln.strip():
                lines.append("    " + ln)
        lines.append("}")
        self.triggers.append("\n".join(lines))


def event_option(name_key: str, tooltip_key: str | None = None, trigger: list[str] | None = None, effect: list[str] | None = None) -> dict:
    return {"name": name_key, "tooltip": tooltip_key, "trigger": trigger, "effect": effect}


def trigger_or(trigger_names: list[str]) -> list[str]:
    lines = ["OR = {"]
    for n in trigger_names:
        lines.append(f"    {n} = yes")
    lines.append("}")
    return lines


def detect_game_dir() -> Path:
    """Locate Stellaris without baking a maintainer-specific path into source.

    Resolution order:
      1. STELLARIS_GAME_DIR environment variable
      2. Steam's registered install path and every library in libraryfolders.vdf
    If detection fails, the caller should pass --game-dir explicitly.
    """
    env_value = os.environ.get("STELLARIS_GAME_DIR")
    if env_value:
        candidate = Path(env_value)
        if (candidate / "stellaris.exe").is_file():
            return candidate
        raise FileNotFoundError(
            f"STELLARIS_GAME_DIR does not contain stellaris.exe: {candidate}"
        )

    steam_roots: list[Path] = []
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            for hive, key_name, value_name in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, key_name) as key:
                        value, _ = winreg.QueryValueEx(key, value_name)
                        if value:
                            steam_roots.append(Path(str(value)))
                except OSError:
                    pass
        except ImportError:
            pass

    candidates: list[Path] = []
    seen: set[str] = set()

    def add_candidate(path: Path) -> None:
        key = os.path.normcase(os.path.normpath(str(path)))
        if key not in seen:
            seen.add(key)
            candidates.append(path)

    for steam_root in steam_roots:
        vdf = steam_root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                vdf_text = read_text(str(vdf))
            except OSError:
                vdf_text = ""
            for raw_path in re.findall(r'"path"\s*"([^"]+)"', vdf_text, re.I):
                library = Path(raw_path.replace("\\\\", "\\"))
                add_candidate(library / "steamapps" / "common" / "Stellaris")
        add_candidate(steam_root / "steamapps" / "common" / "Stellaris")

    for candidate in candidates:
        if (candidate / "stellaris.exe").is_file():
            return candidate

    raise FileNotFoundError(
        "Could not locate Stellaris automatically. Pass --game-dir <path> "
        "or set STELLARIS_GAME_DIR."
    )


def add_trigger_name(entry: dict) -> str:
    """Unique scripted-trigger name for one (source, civic ID) version."""
    return f"{TRIGGER_PREFIX}add_civic_s{entry['source_idx']}_{entry['id']}"


def build_trigger_summary(group: dict) -> list[str]:
    if group["action"] == "add":
        return trigger_or([add_trigger_name(e) for e in group["entries"]])
    return trigger_or([f"has_civic = {e['id']}" for e in group["entries"]])


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate Civic Manager for the current Stellaris playset")
    ap.add_argument("--docs-dir", default=os.path.join(os.path.expanduser("~"), "Documents", "Paradox Interactive", "Stellaris"))
    ap.add_argument(
        "--game-dir",
        default=None,
        help="Stellaris install directory; auto-detected from Steam when omitted",
    )
    ap.add_argument(
        "--include-local-sources",
        action="store_true",
        help="Also include non-Workshop local mods (excluded by default)",
    )
    args = ap.parse_args()

    docs_root = Path(args.docs_dir)
    game_dir = Path(args.game_dir) if args.game_dir else detect_game_dir()
    t_start = time.time()
    if not (docs_root / "dlc_load.json").is_file():
        raise FileNotFoundError(f"dlc_load.json not found under {docs_root}")
    if not game_dir.is_dir():
        raise FileNotFoundError(f"game directory not found: {game_dir}")

    sources, enabled_count, warnings, excluded_local = load_sources(
        docs_root, game_dir, include_local=args.include_local_sources
    )
    for w in warnings:
        log("NOTE " + w)
    log(
        f"Active sources: base + {len(sources)-1} included mods "
        f"(dlc_load entries: {enabled_count}; local excluded: {len(excluded_local)})"
    )
    for src in sources:
        if src["missing_dependencies"]:
            log(f"WARNING source {src['name']} missing dependencies: {', '.join(src['missing_dependencies'])}")

    versions, originals = scan_definition_versions(sources)
    needed_source_idxs = {entry["source_idx"] for entry in versions}
    loc = SourceLocalization(sources, needed_source_idxs)

    loader = InlineLoader(sources)
    version_entries: list[dict] = []
    skipped_add: list[dict] = []
    for raw_entry in versions:
        entry = make_entry(raw_entry, sources, loc)
        src = sources[raw_entry["source_idx"]]
        if src["missing_dependencies"]:
            raw_entry["missing_dependency_source"] = src["missing_dependencies"]
        version_entries.append(entry)
    log(
        f"Catalogue: {len(originals)} unique IDs, {len(version_entries)} source-version entries, "
        f"{len(version_entries) - len(originals)} extra duplicate-ID versions"
    )

    add_entries: list[dict] = []
    placeholder_versions = 0
    for entry in version_entries:
        if entry["dummy"]:
            placeholder_versions += 1
            continue
        included, reason, trigger_body = compile_add(entry, loader)
        if included:
            entry["add_trigger_body"] = trigger_body
            add_entries.append(entry)
        else:
            skipped_add.append({
                "id": entry["id"],
                "name_zh": entry["name_zh"],
                "name_en": entry["name_en"],
                "source": entry["source_name"],
                "reason": reason or "unknown",
            })
    log(f"Add menu: {len(add_entries)} compiled candidates; {len(skipped_add)} real civics not statically addable/supported")

    remove_entries: list[dict] = []
    remove_placeholders = 0
    for raw_entry in originals.values():
        entry = make_entry(raw_entry, sources, loc)
        if entry["dummy"]:
            remove_placeholders += 1
        remove_entries.append(entry)
    add_groups = make_groups(add_entries, sources, "add")
    remove_groups = make_groups(remove_entries, sources, "remove")

    # Assign stable per-action indexes.  These indexes are only for localization
    # key names and never depend on the current save.
    for i, e in enumerate(add_entries):
        e["_key_index"] = i
    for i, e in enumerate(remove_entries):
        e["_key_index"] = i

    out = Output()

    # ---- global labels -------------------------------------------------
    for name in LABELS:
        out.add_global_loc(name)
    out.add_loc(
        "cm_bureau_decision_add",
        "国是任免局 · 添加国是",
        "Civic Appointments Bureau · Add a Civic",
    )
    out.add_loc(
        "cm_bureau_decision_add_desc",
        "打开按来源分页的国是菜单，从当前存档的实时规则中筛选可添加的国是。作弊模式不检查国是点数、cost 或槽位余量。",
        "Open the source-paged civic menu and add civics that pass the current empire's runtime rules. Cheat mode ignores civic points, cost and free slots.",
    )
    out.add_loc(
        "cm_bureau_decision_add_effects_short",
        "打开国是添加菜单。",
        "Open the add-civic menu.",
    )
    out.add_loc(
        "cm_bureau_decision_add_effect_tip",
        "打开添加国是菜单（按来源分页）。",
        "Open the source-paged add-civic menu.",
    )
    out.add_loc(
        "cm_bureau_decision_remove",
        "国是任免局 · 移除国是",
        "Civic Appointments Bureau · Remove a Civic",
    )
    out.add_loc(
        "cm_bureau_decision_remove_desc",
        "打开按来源分页的当前国是列表，移除实际拥有的指定国是。作弊模式无视通常的移除限制，并在确认页给出警告。",
        "Open the source-paged list of civics actually owned by this empire and remove one. Cheat mode ignores normal removal restrictions and warns in the confirmation page.",
    )
    out.add_loc(
        "cm_bureau_decision_remove_effects_short",
        "打开国是移除菜单。",
        "Open the remove-civic menu.",
    )
    out.add_loc(
        "cm_bureau_decision_remove_effect_tip",
        "打开移除国是菜单（按来源分页）。",
        "Open the source-paged remove-civic menu.",
    )

    # ---- assign hub / source page / confirmations ----------------------
    def prepare_action(action: str, groups: list[dict], hub_start: int, hub_end: int, list_start: int, list_end: int, confirm_start: int, confirm_end: int, hub_size: int) -> dict:
        action_label = action
        # If there are no groups, one initial empty hub page is still needed so
        # the decision has a valid event to open.
        hub_groups = chunked(groups, hub_size) or [[]]
        if hub_start + len(hub_groups) - 1 > hub_end:
            raise ValueError(f"{action} hub event range exhausted")
        hub_pages = []
        for i, gs in enumerate(hub_groups):
            page = {"number": i + 1, "groups": gs, "event_id": hub_start + i}
            hub_pages.append(page)
        for page in hub_pages:
            for g in page["groups"]:
                g["hub_event_id"] = page["event_id"]
                g["hub_page_number"] = page["number"]
                g["hub_page_count"] = len(hub_pages)

        next_list_id = list_start
        list_page_count = 0
        for g in groups:
            g["pages"] = []
            chunks = chunked(g["entries"], PAGE_SIZE)
            for pno, chunk in enumerate(chunks, 1):
                page_id = next_list_id
                next_list_id += 1
                if page_id > list_end:
                    raise ValueError(f"{action} list event range exhausted")
                page = {
                    "number": pno,
                    "count": len(chunks),
                    "entries": chunk,
                    "event_id": page_id,
                }
                g["pages"].append(page)
                list_page_count += 1
                for e in chunk:
                    e[f"{action}_return_page_id"] = page_id
            g["first_page_event_id"] = g["pages"][0]["event_id"]
            g["source_title_prefix"] = f"cm_bureau_{action}_source_{g['source_idx']}"

        next_confirm_id = confirm_start
        for g in groups:
            for e in g["entries"]:
                if next_confirm_id > confirm_end:
                    raise ValueError(f"{action} confirm event range exhausted")
                e[f"{action}_confirm_id"] = next_confirm_id
                next_confirm_id += 1
        return {"hub_pages": hub_pages, "groups": groups, "list_pages": list_page_count, "confirms": sum(len(g["entries"]) for g in groups), "next_confirm": next_confirm_id}

    add_plan = prepare_action("add", add_groups, ADD_HUB_START, ADD_HUB_END, ADD_LIST_START, ADD_LIST_END, ADD_CONFIRM_START, ADD_CONFIRM_END, HUB_PAGE_SIZE)
    remove_plan = prepare_action("remove", remove_groups, REMOVE_HUB_START, REMOVE_HUB_END, REMOVE_LIST_START, REMOVE_LIST_END, REMOVE_CONFIRM_START, REMOVE_CONFIRM_END, HUB_PAGE_SIZE)
    log(f"Planned add events: {len(add_plan['hub_pages'])} hub pages, {add_plan['list_pages']} source pages, {add_plan['confirms']} confirmations")
    log(f"Planned remove events: {len(remove_plan['hub_pages'])} hub pages, {remove_plan['list_pages']} source pages, {remove_plan['confirms']} confirmations")

    # ---- generated scripted triggers -----------------------------------
    for e in add_entries:
        out.add_trigger(add_trigger_name(e), e["add_trigger_body"])
    for g in add_groups:
        out.add_trigger(g["summary_trigger"], build_trigger_summary(g))
    for g in remove_groups:
        out.add_trigger(g["summary_trigger"], build_trigger_summary(g))

    # ---- UI: hub pages --------------------------------------------------
    for action, plan, hub_desc_label in (("add", add_plan, "add_hub_desc"), ("remove", remove_plan, "remove_hub_desc")):
        total = len(plan["hub_pages"])
        for page in plan["hub_pages"]:
            title_key = f"cm_bureau_{action}_hub_p{page['number']}_title"
            desc_key = f"cm_bureau_{action}_hub_p{page['number']}_desc"
            if action == "add":
                zh = f"国是任免局 · 添加国是（第 {page['number']} / {total} 页）"
                en = f"Add a Civic · Source List (Page {page['number']} of {total})"
            else:
                zh = f"国是任免局 · 移除国是（第 {page['number']} / {total} 页）"
                en = f"Remove a Civic · Source List (Page {page['number']} of {total})"
            out.add_loc(title_key, zh, en)
            out.add_loc(desc_key, LABELS[hub_desc_label][0], LABELS[hub_desc_label][1])
            options: list[dict] = []
            for g in page["groups"]:
                src = g["source"]
                name_key = f"cm_bureau_{action}_source_{g['source_idx']}_name"
                tip_key = f"cm_bureau_{action}_source_{g['source_idx']}_tip"
                if action == "add":
                    zh_name = src["display_zh"]
                    en_name = src["display_en"]
                    n = len(g["entries"])
                    tip_z = f"{zh_name}\n本来源已收录 {n} 个可添加候选；DLC 与政体等条件仍按每个国是实时判断。"
                    tip_e = f"{en_name}\n{n} add-candidate civic(s) compiled for this source; DLC, government and other requirements are still evaluated per civic at runtime."
                else:
                    zh_name = src["display_zh"]
                    en_name = src["display_en"]
                    n = len(g["entries"])
                    tip_z = f"{zh_name}\n本来源已收录 {n} 个国是；这里只在该存档实际拥有时才显示。"
                    tip_e = f"{en_name}\n{n} civic(s) catalogued for this source; they are shown only when actually owned in this save."
                out.add_loc(name_key, zh_name, en_name)
                out.add_loc(tip_key, tip_z, tip_e)
                options.append(event_option(
                    name_key=name_key,
                    tooltip_key=tip_key,
                    trigger=[f"{g['summary_trigger']} = yes"],
                    effect=[f"country_event = {{ id = {EVENT_PREFIX}{g['first_page_event_id']} }}"],
                ))
            if page["number"] > 1:
                options.append(event_option("cm_bureau_prev", effect=[f"country_event = {{ id = {EVENT_PREFIX}{ADD_HUB_START + page['number'] - 2} }}" if action == "add" else f"country_event = {{ id = {EVENT_PREFIX}{REMOVE_HUB_START + page['number'] - 2} }}"]))
            if page["number"] < total:
                base = ADD_HUB_START if action == "add" else REMOVE_HUB_START
                options.append(event_option("cm_bureau_next", effect=[f"country_event = {{ id = {EVENT_PREFIX}{base + page['number']} }}"]))
            options.append(event_option("cm_bureau_close"))
            if len(options) > 8:
                raise ValueError(f"{action} hub page has {len(options)} options")
            out.add_event(action, page["event_id"], title_key, desc_key, options)

        # source pages
        for g in plan["groups"]:
            total_pages = len(g["pages"])
            for page in g["pages"]:
                title_key = f"{g['source_title_prefix']}_p{page['number']}_title"
                desc_key = f"{g['source_title_prefix']}_p{page['number']}_desc"
                if action == "add":
                    zh = f"添加国是 · {g['source']['display_zh']}（第 {page['number']} / {total_pages} 页）"
                    en = f"Add a Civic · {g['source']['display_en']} (Page {page['number']} of {total_pages})"
                    desc_label = "add_source_desc"
                else:
                    zh = f"移除国是 · {g['source']['display_zh']}（第 {page['number']} / {total_pages} 页）"
                    en = f"Remove a Civic · {g['source']['display_en']} (Page {page['number']} of {total_pages})"
                    desc_label = "remove_source_desc"
                out.add_loc(title_key, zh, en)
                out.add_loc(desc_key, LABELS[desc_label][0], LABELS[desc_label][1])
                options = []
                for e in page["entries"]:
                    name_z, name_e, tip_z, tip_e, body_z, body_e = make_entry_ui_texts(e, action)
                    nk = option_name_key(e, action)
                    tk = option_tip_key(e, action)
                    out.add_loc(nk, name_z, name_e)
                    out.add_loc(tk, tip_z, tip_e)
                    cd = confirm_desc_key(e, action)
                    if cd not in out.loc["zh"]:
                        out.add_loc(cd, body_z, body_e)
                    if action == "add":
                        trig = [f"{add_trigger_name(e)} = yes"]
                    else:
                        trig = [f"has_civic = {e['id']}"]
                    options.append(event_option(
                        name_key=nk,
                        tooltip_key=tk,
                        trigger=trig,
                        effect=[f"country_event = {{ id = {EVENT_PREFIX}{e[f'{action}_confirm_id']} }}"],
                    ))
                if page["number"] > 1:
                    options.append(event_option("cm_bureau_prev", effect=[f"country_event = {{ id = {EVENT_PREFIX}{g['pages'][page['number']-2]['event_id']} }}"]))
                if page["number"] < total_pages:
                    options.append(event_option("cm_bureau_next", effect=[f"country_event = {{ id = {EVENT_PREFIX}{g['pages'][page['number']]['event_id']} }}"]))
                options.append(event_option("cm_bureau_back", effect=[f"country_event = {{ id = {EVENT_PREFIX}{g['hub_event_id']} }}"]))
                if len(options) > 8:
                    raise ValueError(f"{action} source page has {len(options)} options")
                out.add_event(action, page["event_id"], title_key, desc_key, options)

        # confirmation pages
        confirm_title = "cm_bureau_add_confirm_title" if action == "add" else "cm_bureau_remove_confirm_title"
        out.add_loc(confirm_title, "确认添加国是" if action == "add" else "确认移除国是", "Confirm Adding Civic" if action == "add" else "Confirm Removing Civic")
        for g in plan["groups"]:
            for e in g["entries"]:
                cid = e["id"]
                cid_confirm_id = e[f"{action}_confirm_id"]
                desc_key = confirm_desc_key(e, action)
                guard = "cm_bureau_add_guard_tip" if action == "add" else "cm_bureau_remove_guard_tip"
                ret = e[f"{action}_return_page_id"]
                if action == "add":
                    effect = [
                        "if = {",
                        f"    limit = {{ {add_trigger_name(e)} = yes }}",
                        f"    force_add_civic = {cid}",
                        f"    country_event = {{ id = {EVENT_PREFIX}{ret} }}",
                        "}",
                        "else = {",
                        f"    country_event = {{ id = {EVENT_PREFIX}{ADD_FAIL_ID} }}",
                        "}",
                    ]
                else:
                    effect = [
                        "if = {",
                        f"    limit = {{ has_civic = {cid} }}",
                        f"    force_remove_civic = {cid}",
                        f"    country_event = {{ id = {EVENT_PREFIX}{ret} }}",
                        "}",
                        "else = {",
                        f"    country_event = {{ id = {EVENT_PREFIX}{REMOVE_FAIL_ID} }}",
                        "}",
                    ]
                confirm = event_option(
                    name_key="cm_bureau_add_confirm" if action == "add" else "cm_bureau_remove_confirm",
                    tooltip_key=guard,
                    effect=effect,
                )
                cancel = event_option("cm_bureau_cancel", effect=[f"country_event = {{ id = {EVENT_PREFIX}{ret} }}"])
                out.add_event(action, cid_confirm_id, confirm_title, desc_key, [confirm, cancel])

        # failure events
        if action == "add":
            fail_id, fail_title, fail_desc, fail_back = ADD_FAIL_ID, "cm_bureau_add_fail_title", "cm_bureau_add_fail_desc", "cm_bureau_return_add_list"
            back_target = out.event_ids and ADD_HUB_START or ADD_HUB_START
            fail_options = [
                event_option(fail_back, effect=[f"country_event = {{ id = {EVENT_PREFIX}{back_target} }}"]),
                event_option("cm_bureau_close"),
            ]
        else:
            fail_id, fail_title, fail_desc, fail_back = REMOVE_FAIL_ID, "cm_bureau_remove_fail_title", "cm_bureau_remove_fail_desc", "cm_bureau_return_remove_list"
            back_target = REMOVE_HUB_START
            fail_options = [
                event_option(fail_back, effect=[f"country_event = {{ id = {EVENT_PREFIX}{back_target} }}"]),
                event_option("cm_bureau_close"),
            ]
        out.add_event(action, fail_id, fail_title, fail_desc, fail_options)

    # ---- decisions -----------------------------------------------------
    decisions = [
        (
            DECISION_ADD,
            "cm_bureau_decision_add_effect_tip",
            ADD_HUB_START,
        ),
        (
            DECISION_REMOVE,
            "cm_bureau_decision_remove_effect_tip",
            REMOVE_HUB_START,
        ),
    ]
    decision_lines = [
        "# The decisions open the generated source-paged event menus.",
        "",
    ]
    for dec_id, tip, hub_id in decisions:
        decision_lines += [
            f"{dec_id} = {{",
            "    icon = decision_politics",
            "    sound = event_administrative_work",
            "    resources = {",
            "        category = decisions",
            "    }",
            "    potential = {",
            "        is_ai = no",
            "    }",
            "    effect = {",
            f"        custom_tooltip = {tip}",
            "        country_event = {",
            f"            id = {EVENT_PREFIX}{hub_id}",
            "        }",
            "    }",
            "}",
            "",
        ]

    # ---- write files ----------------------------------------------------
    (MOD_ROOT / "common" / "decisions").mkdir(parents=True, exist_ok=True)
    (MOD_ROOT / "common" / "scripted_triggers").mkdir(parents=True, exist_ok=True)
    (MOD_ROOT / "events").mkdir(parents=True, exist_ok=True)
    (MOD_ROOT / "localisation" / "simp_chinese").mkdir(parents=True, exist_ok=True)
    (MOD_ROOT / "localisation" / "english").mkdir(parents=True, exist_ok=True)

    header = "# Generated by tools/generate_civic_manager.py. Do not edit by hand.\n\n"
    (MOD_ROOT / "common" / "decisions" / "civic_manager_decisions.txt").write_text(header + "\n".join(decision_lines), encoding="utf-8", newline="\n")
    (MOD_ROOT / "common" / "scripted_triggers" / "civic_manager_triggers.txt").write_text(header + "\n\n".join(out.triggers) + "\n", encoding="utf-8", newline="\n")
    (MOD_ROOT / "events" / "civic_manager_add_events.txt").write_text(header + "\n\n".join(out.add_events) + "\n", encoding="utf-8", newline="\n")
    (MOD_ROOT / "events" / "civic_manager_remove_events.txt").write_text(header + "\n\n".join(out.remove_events) + "\n", encoding="utf-8", newline="\n")

    def loc_escape(s: str) -> str:
        # Generated values are plain display text, never live PDX loc.  Neutralise
        # characters that would make the game evaluate data functions, loc
        # variables, colour codes or icon tokens inside a source/civic name.
        s = re.sub(r"§.", "", s)
        s = re.sub(r"£[^£]*£", "", s)
        s = s.replace("[", "(").replace("]", ")").replace("$", "")
        return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")

    for lang, header_line, dirname, filename in (
        ("zh", "l_simp_chinese:", "simp_chinese", "civic_manager_l_simp_chinese.yml"),
        ("en", "l_english:", "english", "civic_manager_l_english.yml"),
    ):
        lines = [f"\ufeff{header_line}"]
        for key, value in out.loc[lang].items():
            lines.append(f' {key}: "{loc_escape(value)}"')
        (MOD_ROOT / "localisation" / dirname / filename).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    # ---- report ---------------------------------------------------------
    versions_by_id = collections.Counter(v["id"] for v in versions)
    multi_version_ids = sum(1 for n in versions_by_id.values() if n > 1)
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "tools/generate_civic_manager.py",
        # Reports are local-only and ignored by git.  Still avoid writing any
        # Windows user name or local drive layout into them.
        "game_dir": "<local game directory>",
        "docs_dir": "<local Stellaris user directory>",
        "enabled_mods_in_dlc_load": enabled_count,
        "sources_used": len(sources) - 1,
        "local_sources_excluded": excluded_local,
        "counts": {
            "unique_civic_ids": len(originals),
            "definition_versions": len(version_entries),
            "duplicate_id_versions": len(version_entries) - len(originals),
            "ids_with_multiple_versions": multi_version_ids,
            "placeholder_versions": placeholder_versions,
            "real_definition_versions": len(version_entries) - placeholder_versions,
            "add_menu_entries": len(add_entries),
            "remove_menu_entries": len(remove_entries),
            "remove_real_ids": len(remove_entries) - remove_placeholders,
            "remove_placeholder_ids": remove_placeholders,
            "add_skipped": len(skipped_add),
            "add_hub_pages": len(add_plan["hub_pages"]),
            "add_source_pages": add_plan["list_pages"],
            "add_confirmations": add_plan["confirms"],
            "remove_hub_pages": len(remove_plan["hub_pages"]),
            "remove_source_pages": remove_plan["list_pages"],
            "remove_confirmations": remove_plan["confirms"],
            "generated_events": len(out.event_ids),
            "generated_scripted_triggers": len(out.triggers),
        },
        "warnings": warnings,
        "sources": [
            {
                "order": s["order"],
                "idx": s["idx"],
                "id": s["id"],
                "name": s["name"],
                "dependencies": s["dependencies"],
                "missing_dependencies": s["missing_dependencies"],
                "definition_versions": sum(1 for e in version_entries if e["source_idx"] == s["idx"]),
                "add_candidates": sum(1 for e in add_entries if e["source_idx"] == s["idx"]),
                "remove_candidates": sum(1 for e in remove_entries if e["source_idx"] == s["idx"]),
            }
            for s in sources
        ],
        "add_entries": [
            {
                "id": e["id"],
                "name_zh": e["name_zh"],
                "name_en": e["name_en"],
                "source": e["source_name"],
                "source_idx": e["source_idx"],
                "trigger": add_trigger_name(e),
            }
            for e in add_entries
        ],
        "remove_entries": [
            {
                "id": e["id"],
                "name_zh": e["name_zh"],
                "name_en": e["name_en"],
                "source": e["source_name"],
                "removal_warning": e["removal_warning"],
                "placeholder_dummy": e["dummy"],
            }
            for e in remove_entries
        ],
        "skipped_add": skipped_add,
    }
    report_dir = HERE / "report"
    json_dump(report_dir / "catalogue_report.json", report)

    skip_counter = collections.Counter(x["reason"] for x in skipped_add)
    md = [
        "# Civic Manager 生成报告",
        "",
        f"- 生成时间（UTC）：{report['generated_at_utc']}",
        "- 游戏目录：本地读取（路径不写入公开报告）",
        f"- 当前启用来源：本体 + {len(sources)-1} 个纳入生成的 mod（`dlc_load.json` 共 {enabled_count} 条；排除本地来源 {len(excluded_local)} 个）",
        f"- 唯一 civic ID：**{len(originals)}**；来源版本记录：**{len(version_entries)}**；多版本 ID：**{multi_version_ids}** 个（额外版本 {len(version_entries)-len(originals)} 条）",
        f"- 占位空壳版本：**{placeholder_versions}**；真实定义版本：**{len(version_entries)-placeholder_versions}**",
        f"- 添加菜单候选（按版本）：**{len(add_entries)}**；添加菜单跳过（真实版本）：**{len(skipped_add)}**",
        f"- 移除菜单候选（按唯一 ID）：**{len(remove_entries)}**（{len(remove_entries)-remove_placeholders} 个真实国是 + {remove_placeholders} 个占位壳）",
        f"- 移除菜单中带警告：通常不可移除 **{sum(1 for e in remove_entries if e['removal_warning'] == 'hard_no')}**，通常移除受条件限制 **{sum(1 for e in remove_entries if e['removal_warning'] == 'conditional')}**",
        f"- 生成事件数：{len(out.event_ids)}；生成运行时触发器数：{len(out.triggers)}",
        "",
        "## 添加菜单跳过原因统计",
        "",
    ]
    for reason, n in skip_counter.most_common():
        md.append(f"- {n}：{reason}")
    if not skip_counter:
        md.append("- 无")
    md += [
        "",
        "## 说明",
        "",
        "- 同一 civic ID 被多个公开 mod 定义时，每个 mod 的版本分开收录；规则、条件与文本来自该版本自己的来源。",
        "- 本地非 Workshop 来源（例如自用 mod）默认从定义、文本、菜单和统计中全部排除，可用 `--include-local-sources` 显式包含。",
        "- 添加菜单只收录能安全转换成运行时普通触发器的国是。无法识别的政府要求写法会被跳过，而不是冒险显示。",
        "- 缺失硬依赖的来源整页从添加菜单排除；DLC 与政体等条件仍在每个国是的 `playable` / `potential` / `possible` 中逐项实时判断。",
        "- 移除菜单不依赖添加规则；它按 `has_civic` 判断实际拥有，并且每个 civic ID 只列一次（取最早来源的定义），避免同一个已拥有国是重复出现。",
        "- 本工具不检查、不扣除国是点数，也不检查 `cost`、槽位余量。",
        "- 本报告只描述生成时的启用 playset；换 mod、禁 mod 或更新定义后需要重新生成。",
        "",
        "完整机器可读清单（含添加条目与全部跳过项）见 `tools/report/catalogue_report.json`。",
        "",
    ]
    (report_dir / "生成报告.md").write_text("\n".join(md), encoding="utf-8", newline="\n")

    log("")
    log("Generated files:")
    for rel in (
        "common/decisions/civic_manager_decisions.txt",
        "common/scripted_triggers/civic_manager_triggers.txt",
        "events/civic_manager_add_events.txt",
        "events/civic_manager_remove_events.txt",
        "localisation/simp_chinese/civic_manager_l_simp_chinese.yml",
        "localisation/english/civic_manager_l_english.yml",
    ):
        p = MOD_ROOT / rel
        log(f"  {rel}: {p.stat().st_size} bytes")
    log(f"Done in {time.time()-t_start:.1f}s")

    # Validate after writing.  A failure here is fatal (non-zero exit) so the
    # developer sees it immediately rather than discovering broken script in game.
    from validate_civic_manager import validate
    ok = validate(MOD_ROOT, report_path=report_dir / "catalogue_report.json", verbose=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
