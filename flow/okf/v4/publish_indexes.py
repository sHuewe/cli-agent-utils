"""Phase C: link and publish a certified Phase-B corpus deterministically.

Only final reviewed B concepts are copied; no model writes Markdown or
indexes directly. Validate all semantic IDs, internal links and root
navigation before atomically swapping the separately published output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import sys
import tempfile

from migrate_v3 import safe_path
from theme_hierarchy import MAX_INDEX_ENTRIES, balanced_sizes, collect_themes, layout, read_hierarchy
from navigation_tree import (
    MAX_THEME_RELATIVE_PATH, PAGE_DIR, PAGE_DIGEST_LENGTH, PAGE_DIRECTORY_SUFFIX,
    coverage, navigation_layout, read_navigation,
)


def _relative(current: str, target: str) -> str:
    return posixpath.relpath(target, posixpath.dirname(current) or ".")


def _escape_label(value: str) -> str:
    # Treat LLM-produced summaries and tags strictly as plain text in
    # generated Markdown, not as permission to inject extra navigation.
    collapsed = " ".join(value.split()).replace("\\", "\\\\")
    return re.sub(r"([`*_\[\]<>!|])", r"\\\1", collapsed)


def render(catalog: dict, tasks: list[dict], summaries: dict[str, dict],
           theme_groups: list[dict] | None = None,
           navigation: dict | None = None) -> tuple[dict[str, bytes], dict]:
    concepts = catalog["concepts"]
    documents = catalog["documents"]
    identity = {c["id"]: c for c in concepts}
    if len(identity) != len(concepts) or set(identity) != set(summaries):
        raise ValueError("Final B inventory does not exactly cover concept IDs.")
    artifacts: dict[str, bytes] = {}
    links: dict[str, list[str]] = {}
    logical_links: dict[str, list[str]] = {}
    inventory = []
    descriptions = navigation["descriptions"] if navigation is not None else {}
    for c in sorted(concepts,key=lambda x:x["path"]):
        info = summaries[c["id"]]
        inventory.append({
            "id":c["id"], "path":c["path"], "title":c["title"],
            "summary":info["summary"], "tags":info["tags"],
            "document_id":c["document_id"],
            "knowledge_item_ids":c["knowledge_item_ids"],
            "source_path":c["source_path"],
        })

    def index(path: str, header: str, entries: list[tuple[str,str,str]],
              description: str = "", *, pagination_root: str | None = None) -> None:
        if path in artifacts or path in logical_links:
            raise ValueError(f"Index collision: {path}")
        logical_links[path] = [target for target, _, _ in entries]
        if len(set(logical_links[path])) != len(entries):
            raise ValueError(f"Duplicate navigation link: {path}")
        if len(entries) > MAX_INDEX_ENTRIES:
            # Pagination is only a navigation layer, not a semantic theme.
            # Keep all canonical index paths and bound every generated page.
            digest = hashlib.sha256(path.encode("utf-8")).hexdigest()[:PAGE_DIGEST_LENGTH]
            # Keep recursive pagination in the original page directory. Otherwise
            # each level would append another /_pages/ outside the path budget.
            page_root = pagination_root if pagination_root is not None else posixpath.join(posixpath.dirname(path), PAGE_DIR)
            pages = []
            offset = 0
            for number, size in enumerate(balanced_sizes(len(entries), MAX_INDEX_ENTRIES), 1):
                page = posixpath.join(page_root, f"{digest}-{number:04}.md")
                label = f"{header} – entries {offset+1}–{offset+size}"
                page_entries = entries[offset:offset+size]
                page_description = coverage([title for _, title, _ in page_entries])
                index(page, label, page_entries, page_description)
                pages.append((page, label, page_description))
                offset += size
            # At extreme corpus sizes even the page directory can be large.
            # Recursively bound that directory without changing the root path.
            if len(pages) > MAX_INDEX_ENTRIES:
                directory = posixpath.join(page_root, digest + PAGE_DIRECTORY_SUFFIX)
                directory_description = description or coverage([title for _, title, _ in entries])
                index(directory, header + " – pages", pages, directory_description, pagination_root=page_root)
                pages = [(directory, header + " – pages", directory_description)]
            entries = pages
        rows = [f"# {_escape_label(header)}", ""]
        if description:
            rows.extend([_escape_label(description), ""])
        links[path] = []
        for target, title, description in entries:
            links[path].append(target)
            rows.append(f"- [{_escape_label(title)}]({_relative(path,target)})"
                        + (f" – {_escape_label(description)}" if description else ""))
        if not entries:
            rows.append("_No entries._")
        rows.append("")
        artifacts[path] = ("\n".join(rows)).encode("utf-8")

    def scope_description(path, members):
        return descriptions.get("index:" + path, coverage(
            [c["title"] for c in sorted(members, key=lambda c: c["title"].casefold())]
        ))

    # Nested semantic folders receive their own indexes; root-level
    # doctrine concepts are linked from the doctrine index itself.
    folders: dict[str, list[dict]] = {}
    for c in concepts:
        folder=posixpath.dirname(c["path"])
        folders.setdefault(folder,[]).append(c)
    for folder,members in sorted(folders.items()):
        ix=folder+"/index.md"
        if ix in {c["path"] for c in concepts}:
            raise ValueError(f"Concept path collides with index: {ix}")
        if len(folder.split("/"))==2:
            continue
        index(ix,folder.split("/")[-1].replace("-"," ").title(),
              [(c["path"],c["title"],summaries[c["id"]]["summary"])
               for c in sorted(members,key=lambda c:c["title"].casefold())],
              scope_description(ix, members))

    doc_entries=[]
    for doc in sorted(documents,key=lambda d:d["id"]):
        slug=doc["id"]
        root=f"doctrines/{slug}"
        children=sorted(f for f in folders if f.startswith(root+"/"))
        own=folders.get(root,[])
        if not own and not children:
            raise ValueError(f"Doctrine has no concepts: {slug}")
        entries=[(c["path"],c["title"],summaries[c["id"]]["summary"])
                 for c in sorted(own,key=lambda c:c["title"].casefold())]
        entries.extend((folder+"/index.md",
                        folder.split("/")[-1].replace("-"," ").title(),
                        scope_description(folder+"/index.md", folders[folder]))
                       for folder in children)
        doc_description = scope_description(root+"/index.md", own + [
            c for folder in children for c in folders[folder]
        ])
        index(root+"/index.md",slug.replace("-"," ").title(),entries,doc_description)
        doc_entries.append((root+"/index.md",slug.replace("-"," ").title(),doc_description))
    doctrines_description = scope_description("doctrines/index.md", concepts)
    index("doctrines/index.md","Doctrines",doc_entries,doctrines_description)

    # The canonical tag membership remains unchanged. Only derived navigation
    # paths are grouped, with a flat layout for inventories that already fit.
    themes = collect_themes(inventory)
    if navigation is None:
        theme_paths, folders_by_theme = layout(themes, theme_groups)
        folders_by_theme = [{**folder, "parent": "themes",
                             "description": coverage([themes[key]["title"] for key in folder["theme_ids"]])}
                            for folder in folders_by_theme]
    else:
        theme_paths, folders_by_theme = navigation_layout(themes, navigation)
    theme_entries = {}
    for key, group in sorted(themes.items()):
        page = theme_paths[key]
        entries = [(item["path"], item["title"], item["summary"])
                   for item in sorted(group["members"], key=lambda x: x["title"].casefold())]
        description = descriptions.get("theme:" + key)
        if description is None:
            description = entries[0][2] if len(entries) == 1 else coverage([title for _, title, _ in entries])
        index(page, group["title"], entries, description)
        theme_entries[key] = (page, group["title"], description)
    if folders_by_theme:
        children_by_parent = {}
        for folder in folders_by_theme:
            children_by_parent.setdefault(folder["parent"], []).append(folder)
        def folder_entry(folder):
            return (folder["path"] + "/index.md", folder["title"], folder["description"])
        for folder in folders_by_theme:
            path = folder["path"] + "/index.md"
            entries = [theme_entries[ident] for ident in folder["theme_ids"]]
            entries.extend(folder_entry(child) for child in children_by_parent.get(folder["path"], []))
            index(path, folder["title"], entries, folder["description"])
        overview = [folder_entry(folder) for folder in children_by_parent["themes"]]
    else:
        overview = list(theme_entries.values())
    themes_description = coverage([title for _, title, _ in overview])
    index("themes/index.md", "Themes", overview, themes_description)
    index("index.md", "OKF – Knowledge overview", [
        ("doctrines/index.md", "Doctrines", doctrines_description),
        ("themes/index.md", "Themes", themes_description),
    ], "Browse source-grounded doctrine concepts by original document or cross-cutting subject area.")

    # Source snapshots never enter the published tree. Only final reviewed
    # B concepts, generated indexes, and the semantic inventory are allowed.
    expected_concepts={c["path"] for c in concepts}
    if set(artifacts) & expected_concepts:
        raise ValueError("Generated navigation collides with a concept path.")
    all_paths=set(artifacts)|expected_concepts|{"inventory.json"}
    if len({path.casefold() for path in all_paths}) != len(all_paths):
        raise ValueError("Case-insensitive publication path collision.")
    theme_path_length = max((len(path) for path in artifacts if path.startswith("themes/")), default=0)
    if navigation is not None and theme_path_length > MAX_THEME_RELATIVE_PATH:
        raise ValueError("Generated theme navigation exceeds portable relative path budget.")
    if any(len(targets) > MAX_INDEX_ENTRIES for targets in links.values()):
        raise ValueError("Generated index exceeds entry limit.")
    for page, targets in links.items():
        if len(set(targets))!=len(targets):
            raise ValueError(f"Duplicate navigation link: {page}")
        for target in targets:
            if target not in all_paths:
                raise ValueError(f"Broken generated link {page} -> {target}")
    reachable={"index.md"}
    queue=["index.md"]
    while queue:
        for target in links.get(queue.pop(),[]):
            if target not in reachable:
                reachable.add(target)
                queue.append(target)
    if not (expected_concepts | set(artifacts)).issubset(reachable):
        raise ValueError("Not every concept and navigation page is reachable from root index.")
    for folder, members in folders.items():
        actual=set(logical_links[folder+"/index.md"])
        required={c["path"] for c in members}
        if len(folder.split("/"))==2:
            required.update(
                f+"/index.md" for f in folders if f.startswith(folder+"/")
            )
        if actual != required:
            raise ValueError(f"Folder index is not complete: {folder}")
    artifact_inventory={"schema":"okf.inventory.v1","status":"complete","concepts":inventory}
    artifacts["inventory.json"]=(json.dumps(artifact_inventory,ensure_ascii=False,indent=2)+"\n").encode("utf-8")
    report={
        "status":"ok","concept_count":len(concepts),
        "document_count":len(documents),"theme_count":len(themes),
        "index_count":len(links),"reachable_concepts":len(expected_concepts),
        "theme_folder_count":len(folders_by_theme),
        "theme_depth":max((folder["path"].count("/") for folder in folders_by_theme), default=0),
        "theme_root_entries":len(overview),
        "max_theme_path_length":theme_path_length,
        "max_index_entries":max(map(len, links.values()), default=0),
        "inventory_path":"inventory.json",
    }
    return artifacts,report


def validate_link_proposal(decision: object, item: dict) -> list[str]:
    """Validate a single proposal without reading or changing the publication."""
    ident = item["id"]
    if not isinstance(decision, dict) or decision.get("source_id") != ident:
        raise ValueError(f"Missing or mismatched semantic link review: expected source_id {ident!r}.")
    selected = decision.get("related_ids")
    possibilities = {p["id"] for p in item["candidates"]}
    if not isinstance(selected, list) or any(not isinstance(x, str) for x in selected):
        raise ValueError("Semantic link proposal requires a list of string IDs.")
    unknown = sorted(set(selected) - possibilities)
    duplicates = sorted({x for x in selected if selected.count(x) > 1})
    if len(selected) > 5 or unknown or duplicates:
        raise ValueError(
            f"Semantic link proposal has unknown/duplicate IDs or exceeds 5 links: "
            f"source={ident!r}, unknown={unknown[:5]!r}, duplicates={duplicates[:5]!r}; "
            f"allowed={sorted(possibilities)!r}."
        )
    return selected


def publish(
    workspace: Path, *, phase_b: str, state_root: str,
    destination: str, tasks: dict, theme_tasks: dict | None = None,
    navigation_tasks: dict | None = None, parent_tasks: dict | None = None,
    root_tasks: dict | None = None,
) -> dict:
    """Publish only from certified B; do not modify any B concept file."""
    from phase_b_contract import checked_b
    from prepare_links import prepare as expected_links

    workspace=workspace.resolve()
    _,catalog,base=checked_b(workspace,root=phase_b,stage="B")
    target=safe_path(workspace,destination+"/.placeholder",must_exist=False).parent
    phase_a_root=safe_path(
        workspace,"okf-v4/phase-a/.placeholder",must_exist=False
    ).parent
    # Never publish into, or replace an ancestor of, either immutable input
    # tree. Phase-B validation also depends on Phase A remaining untouched.
    # Check before any output is staged or previous publication is replaced.
    if any(
        target == source or target in source.parents or source in target.parents
        for source in (phase_a_root, base)
    ):
        raise ValueError("Publication root overlaps protected Phase-A/Phase-B input.")
    expected=expected_links(workspace)
    if tasks!=expected:
        raise ValueError("C link tasks differ from the final B inventory.")
    members={c["id"]:c for c in catalog["concepts"]}
    semantic={c["id"]:{"id":c["id"],"summary":c["summary"],
                        "tags":c["tags"]} for c in catalog["concepts"]}
    theme_groups = read_hierarchy(workspace, catalog["concepts"], theme_tasks, state_root)
    navigation = None
    if navigation_tasks is not None:
        navigation = read_navigation(workspace, state_root, catalog["concepts"], theme_groups,
                                     navigation_tasks, parent_tasks, root_tasks)
    artifacts,report=render(catalog,tasks["concepts"],semantic,theme_groups,navigation)
    # Rewrite and validate pre-existing concept links too: a merge can retire
    # a path that older concepts already referenced. Every old path gets a
    # deterministic redirect to its surviving primary concept.
    from migrate_v3 import _markdown_links
    live_paths={c["path"] for c in catalog["concepts"]}
    link_map={p:p for p in live_paths | set(artifacts)}
    link_map.update(catalog.get("retired_paths",{}))
    # Legacy generated theme links can still occur in reviewed concepts.
    themes = collect_themes(catalog["concepts"])
    old_paths, _ = layout(themes, theme_groups)
    theme_paths, _ = (navigation_layout(themes, navigation) if navigation is not None
                      else (old_paths, []))
    link_map["themen/index.md"] = "themes/index.md"
    for key, path in theme_paths.items():
        link_map[f"themen/{key}.md"] = path
        link_map[f"themes/{key}.md"] = path
        link_map[old_paths[key]] = path
    link_count=0
    for item in tasks["concepts"]:
        src=members[item["id"]]
        decision=json.loads(safe_path(
            workspace,f"{state_root}/links/{item['key']}.json"
        ).read_text(encoding="utf-8"))
        selected=validate_link_proposal(decision,item)
        body=_markdown_links(
            (base/src["path"]).read_text(encoding="utf-8"),
            src["path"],src["path"],link_map,
        ).encode("utf-8")
        if selected:
            appendix=["","<!-- okf-generated-links:start -->",
                      "## Related concepts",""]
            for ident in selected:
                linked_concept=members[ident]
                path=_relative(src["path"],linked_concept["path"])
                appendix.append(f"- [{_escape_label(linked_concept['title'])}]({path})")
                link_count+=1
            appendix.append("<!-- okf-generated-links:end -->")
            body=body.rstrip(b"\r\n")+("\n"+"\n".join(appendix)+"\n").encode("utf-8")
        artifacts[src["path"]]=body
    report["semantic_links"]=link_count
    # Navigation targets are deterministic and all known; every concept is
    # reachable from root. Verify appended LLM-selected targets by ID above.
    if target.exists() and (target.is_symlink() or not (target/"inventory.json").is_file()):
        raise ValueError("Refusing to overwrite non-C publication.")
    for file in target.rglob("*") if target.exists() else ():
        if file.is_symlink() or (hasattr(file,"is_junction") and file.is_junction()):
            raise ValueError("Existing output tree contains symlinks.")
    target.parent.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(dir=target.parent,prefix=".phase-c-stage-"))
    backup=target.with_name("."+target.name+".previous")
    if backup.exists() or backup.is_symlink():
        raise ValueError("Previous publication backup still exists.")
    try:
        for name,raw in artifacts.items():
            target_file=staging.joinpath(*name.split("/"))
            target_file.parent.mkdir(parents=True,exist_ok=True)
            target_file.write_bytes(raw)
        observed={p.relative_to(staging).as_posix() for p in staging.rglob("*") if p.is_file()}
        if observed!=set(artifacts):
            raise ValueError("Incomplete publication output.")
        prior=target.exists()
        if prior:
            os.replace(target,backup)
        try:
            os.replace(staging,target)
        except BaseException:
            if prior:
                os.replace(backup,target)
            raise
        if prior:
            shutil.rmtree(backup)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return {**report,"published_root":destination,"origin":"certified-phase-b"}


def main(argv: list[str]|None=None)->int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace",type=Path,default=Path("."))
    parser.add_argument("--phase-b",default="okf-v4/phase-b")
    parser.add_argument("--state-root",default="okf-v4/state-c")
    parser.add_argument("--destination",default="okf-v4/published")
    args=parser.parse_args(argv)
    envelope=json.load(sys.stdin)
    data=envelope.get("inputs",{}).get("tasks")
    if not isinstance(data,dict):
        raise ValueError("C publisher requires verified json_inputs.tasks.")
    theme_tasks = envelope.get("inputs", {}).get("theme_tasks")
    if not isinstance(theme_tasks, dict):
        raise ValueError("C publisher requires verified json_inputs.theme_tasks.")
    inputs = envelope["inputs"]
    if any(not isinstance(inputs.get(key), dict) for key in ("navigation", "parents", "top")):
        raise ValueError("C publisher requires verified navigation, parent and root tasks.")
    result=publish(args.workspace,phase_b=args.phase_b,state_root=args.state_root,
                   destination=args.destination,tasks=data,theme_tasks=theme_tasks,
                   navigation_tasks=inputs["navigation"],parent_tasks=inputs["parents"],root_tasks=inputs["top"])
    print(json.dumps(result,ensure_ascii=True))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
