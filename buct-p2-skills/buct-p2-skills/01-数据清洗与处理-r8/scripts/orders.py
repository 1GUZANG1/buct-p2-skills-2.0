"""Local workorder resolution and typed output bindings shared by both paths."""
import json
from pathlib import Path


def schema(raw, prefix=()):
    result = {}
    if isinstance(raw, list):
        raw = {"fields": raw}
    if not isinstance(raw, dict):
        return result
    containers = ("properties", "fields", "outputs", "output_fields", "required", "required_fields", "keys")
    parts = [raw[k] for k in containers if k in raw]
    if not parts:
        parts = [{k: v for k, v in raw.items() if k not in ("type", "description", "title", "$schema")}]
    for part in parts:
        if isinstance(part, list):
            part = {(x.get("name") if isinstance(x, dict) else x): x if isinstance(x, dict) else {}
                    for x in part if isinstance(x, (dict, str))}
        if not isinstance(part, dict):
            continue
        for name, desc in part.items():
            if not name:
                continue
            path = prefix + (name,)
            if isinstance(desc, dict) and any(isinstance(desc.get(k), (dict, list)) for k in containers):
                result.update(schema(desc, path))
            elif not any(p[:len(path)] == path for p in result):
                result[path] = desc.get("type") if isinstance(desc, dict) else desc if isinstance(desc, str) else None
    return result


def contract(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in ("output_contract", "outputcontract", "result_contract", "output_contracts"):
                return v
        obj = list(obj.values())
    if isinstance(obj, list):
        for child in obj:
            found = contract(child)
            if found is not None:
                return found


def load(case, root, override=None):
    root = Path(root).resolve()
    notes, plan, bindings, fields = [], {}, {}, {}
    def local(ref):
        if isinstance(ref, dict):
            return ref
        try:
            path = (root / ref).resolve()
            path.relative_to(root)
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("expected object")
            return data
        except (OSError, TypeError, ValueError) as exc:
            notes.append(f"Cannot use {ref}: {exc}")
            return {}

    docs = [case]
    if (root / "rules.json").exists():
        docs.append(local("rules.json"))
    if "workorder" in case or (root / "workorder.json").exists():
        docs.append(local(case.get("workorder", "workorder.json")))
    if override:
        docs.append(override)
    for doc in docs:
        rules = doc.get("cleaning_rules", doc)
        if isinstance(rules, str):
            rules = local(rules)
        if not isinstance(rules, dict):
            notes.append("Invalid cleaning_rules")
            continue
        if any(k in rules for k in ("metrics", "value_column", "key")):
            plan.update(rules)
        elif "fields" in rules or "key_columns" in rules:
            plan.update({k: rules[k] for k in ("fields", "key_columns") if k in rules})
        for part in ([doc] if doc is rules else [doc, rules]):
            for path, kind in schema(contract(part)).items():
                existing = next((p for p in fields if tuple(map(str.lower, p)) == tuple(map(str.lower, path))), path)
                if fields.get(existing) and kind and fields[existing] != kind:
                    notes.append("Conflicting types for " + ".".join(existing))
                    kind = "conflicting"
                if any(p != existing and (p[:len(existing)] == existing or existing[:len(p)] == p)
                       for p in fields):
                    notes.append("Conflicting contract shape for " + ".".join(path))
                    continue
                fields[existing] = kind or fields.get(existing)
            mapping = part.get("bindings", {})
            if not isinstance(mapping, dict):
                notes.append("Invalid bindings")
                continue
            for name, source in mapping.items():
                key = name.casefold()
                source = str(source).casefold()
                if bindings.setdefault(key, source) != source:
                    notes.append("Conflicting bindings for " + name)
                    bindings[key] = "ambiguous"
    if "value_column" not in plan and isinstance(plan.get("fields", {}), dict):
        for h, spec in plan.get("fields", {}).items():
            if isinstance(spec, dict) and spec.get("unit_column"):
                plan.update(value_column=h, metrics={h: spec})
                break
    for key in ("key", "key_columns"):
        if key in plan:
            names = plan[key]
            if isinstance(names, str):
                names = [names]
            if not isinstance(names, list) or not all(isinstance(k, str) and k for k in names):
                notes.append("Invalid key declaration")
                names = []
            plan[key] = names
    return plan, fields, bindings, notes


def valid(value, kind):
    if value is None:
        return False
    if not kind:
        return True
    return type(value) in {"integer": (int,), "number": (float, int), "string": (str,),
                           "boolean": (bool,), "array": (list,), "object": (dict,)}.get(str(kind).lower(), ())


def lookup(obj, path):
    for key in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def deliver(result, fields, bindings, notes):
    totals = result["quality_report"]["totals"]
    sources = dict(totals, output_rows=totals["rows_out"], input_rows=totals["rows_in"],
                   conflict_rows=totals.get("conflict_rows", 0), summary=result["summary"],
                   dropped_duplicates=totals["dropped_duplicates"],
                   cleaned_tables={t["table"]: "cleaned_" + t["table"] + ".csv"
                                   for t in result["quality_report"]["tables"]},
                   quality_report=result["quality_report"], rules=result["rules"], audit_trail=result["audit_trail"])
    aliases = {"count": "output_rows", "conflicts": "conflict_rows"}
    output = {}
    resolved = {}
    for path, kind in fields.items():
        dotted = ".".join(path)
        leaf = path[-1].casefold()
        source = bindings.get(dotted.casefold(), bindings.get(leaf, aliases.get(leaf, leaf)))
        value = sources.get(source)
        if not valid(value, kind) or (path[0] in result and (len(path) > 1 or result[path[0]] != value)):
            notes.append("Unresolved field " + dotted + " from " + source)
            continue
        node = output
        for k in path[:-1]:
            node = node.setdefault(k, {})
        node[path[-1]] = value
        resolved[dotted] = source
    result.update(output)
    result["contract_fields"] = output
    result["verification"]["bindings"] = resolved
    if notes:
        result["status"] = "partial"
        result["uncertainty"] += " " + " ".join(notes)
