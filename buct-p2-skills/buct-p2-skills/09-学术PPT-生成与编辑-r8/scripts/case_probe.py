"""Inspect existing inputs with the same readers used by the delivery CLI."""
import json
import sys

import core
import deckops


def inspect_case(args):
    from acadppt import resolve_paths, case_id_of, build_corpus, detect_task_type

    root, work, _ = resolve_paths(args)
    if not root.is_dir():
        print("Missing input directory: %s" % root, file=sys.stderr)
        return 1
    discovery = core.discover(root)
    corpus = build_corpus(discovery)
    mode, mixed = detect_task_type(discovery, corpus)
    case = discovery.get("case") or {}
    requirements = core.parse_requirements(discovery["task_text"], case, corpus)
    probe = {k: discovery[k] for k in (
        "task_text", "task_sources", "case_error", "files", "contract", "contract_source",
        "starting_deck", "template", "edit_payload_key", "figure_hints", "warnings")}
    probe.update(case_id=case_id_of(discovery), mode=mode, mixed=mixed,
                 requirements=requirements, sources=corpus["sources"],
                 declared={k: case[k] for k in ("slide_count", "minutes", "audience",
                                               "duration", "language") if k in case})
    if discovery["case_error"]:
        probe["warnings"].append(str(discovery["case_error"]))
    for key, field in (("slide_count", "slide_count"), ("minutes", "duration_minutes"),
                       ("audience", "audience")):
        if key in case and str(case[key]) != str(requirements.get(field)):
            probe["warnings"].append("Review %s: declared %r, parsed %r" %
                                     (key, case[key], requirements.get(field)))
    for role in ("starting_deck", "template"):
        path = discovery[role + "_abs"]
        if path:
            try:
                prs = deckops.open_deck(path)
                probe[role]["layouts"] = [layout.name for layout in prs.slide_layouts]
                probe[role]["slides"] = [
                    dict(deckops.slide_semantic(s), index=i, slide_id=deckops.slide_id(s))
                    for i, s in enumerate(prs.slides, 1)]
            except Exception as exc:
                probe["warnings"].append("%s: %s" % (role, exc))
    core.ensure_dir(work)
    core.write_json(work / "probe.json", probe)
    print(json.dumps(dict(path=str(work / "probe.json"), mode=mode,
                          warnings=probe["warnings"]), ensure_ascii=False))
    return 0
