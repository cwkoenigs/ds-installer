"""One reviewed first collection for a team wiki. Never writes to a source or a remote."""

import copy
import hashlib
import json
import os
import re
import tomllib
from pathlib import Path

import curate
import hub
import knowledge as k
import library
from providers import Host, namespace
from safety import safe_origin
from sources import scan


def fields(row, allowed):
    if not isinstance(row, dict) or row.keys() - set(allowed.split()):
        raise ValueError("Unexpected seed settings. Allowed fields: " + allowed)


def settings(old, spec, inputs, current):
    """Add only named sources. Never change an established audience or prune existing sources."""
    fields(spec, "provider repository namespace title directory projects gitlab_url")
    cfg = copy.deepcopy(old)
    wiki, opts = cfg["knowledge"], cfg["collection"]
    provider = spec.get("provider", opts["provider"])
    projects = spec.get("projects", [])
    if not isinstance(projects, list) or not all(isinstance(s, str) for s in projects):
        raise ValueError("projects must be a list of repository names.")
    if provider not in ("local", "github", "gitlab"):
        raise ValueError("Use local, github or gitlab.")
    if "gitlab_url" in spec and (
        provider != "gitlab"
        or safe_origin(spec["gitlab_url"]) != safe_origin(os.getenv("GITLAB_URL", "https://gitlab.com"))
    ):
        raise ValueError("GITLAB_URL does not match the seed. No credentials sent.")
    if "title" in spec:
        wiki["title"] = spec["title"]
    if provider != opts["provider"]:
        if opts["provider"] != "local" or current or opts.get("repositories") or opts.get("discover"):
            raise ValueError("Start from a clean wiki to change the collection provider.")
        target = namespace(spec.get("repository", ""))
        scope = namespace(spec.get("namespace", target.rsplit("/", 1)[0]))
        wiki["repository"] = target
        if provider == "gitlab":
            wiki["gitlab_url"] = safe_origin(os.environ.get("GITLAB_URL", "https://gitlab.com"))
        opts.update(provider=provider, namespace=scope, kind="org")
        opts.pop("directory", None)
        cfg["creation"]["github_owner" if provider == "github" else "gitlab_namespace"] = scope
    if provider == "local":
        if "repository" in spec or "namespace" in spec:
            raise ValueError("Set a hosted provider to specify a wiki repository.")
        folder = spec.get("directory", opts["directory"])
        if folder != opts["directory"] and (current or opts.get("repositories") or not projects):
            raise ValueError("Only set the project directory when adding the first local projects.")
        if "directory" in spec and (
            Path(folder).is_absolute() or not re.fullmatch(r"[\w. /-]+", folder) or not folder.strip()
        ):
            raise ValueError("Use a relative project directory, not a personal absolute path.")
        opts["directory"] = folder
        if any("/" in name for name in projects):
            raise ValueError("Local project names must be direct children of the project directory.")
    elif (
        "directory" in spec
        or spec.get("repository", wiki["repository"]) != wiki["repository"]
        or spec.get("namespace", opts["namespace"]) != opts["namespace"]
    ):
        raise ValueError("Seed does not match the configured host or namespace.")
    if projects:
        if opts.get("discover") or set(projects).intersection(opts.get("exclude", [])):
            raise ValueError("Do not mix a seed list with discovery or excluded sources.")
        opts["repositories"] = sorted(
            set(opts.get("repositories", [])) | current.keys() | {namespace(s) for s in projects}
        )
    seen = set()
    for item in inputs:
        fields(item, "label checkout repository paths")
        if (
            not isinstance(item.get("paths"), list)
            or not item["paths"]
            or not all(isinstance(path, str) for path in item["paths"])
        ):
            raise ValueError("Each reference source needs a list of paths.")
        label = k.slug(item["label"])
        if label in seen or ("checkout" in item) == ("repository" in item):
            raise ValueError(
                "Use one unique label and exactly one checkout or repository per reference source."
            )
        seen.add(label)
        previous = cfg.get("reference_sources", {}).get(label)
        if previous and item.get("repository") != previous:
            raise ValueError("Cannot remap a tracked reference label: " + label)
        if "repository" in item:
            if provider == "local":
                raise ValueError("Use checkout for local Git references or configure a hosted wiki.")
            cfg.setdefault("reference_sources", {})[label] = namespace(item["repository"])
    k.validate_config(cfg)
    return cfg


def config_text(cfg):
    """Serialize the wiki's existing TOML settings, including custom branch maps."""

    def literal(value):
        if isinstance(value, dict):
            return "{" + ", ".join(json.dumps(key) + " = " + literal(v) for key, v in value.items()) + "}"
        return json.dumps(value, ensure_ascii=False)

    text = ""
    for section, values in cfg.items():
        text += (
            f"[{section}]\n" + "".join(f"{key} = {literal(value)}\n" for key, value in values.items()) + "\n"
        )
    if tomllib.loads(text) != cfg:
        raise ValueError("Cannot preserve custom settings; configure the source separately.")
    return text


def collect(item, folder, cfg):
    label, paths = item["label"], item["paths"]
    if "checkout" in item:
        checkout = folder / Path(item["checkout"]).expanduser()
        return library.gather(checkout, label, paths)
    opts = cfg["collection"]
    host = Host(opts["provider"], "source")
    repo = item["repository"]
    row = next(host.projects(opts["namespace"], allowed={repo}), None)
    if not row or row[0] != repo:
        raise ValueError("Cannot read reference repository: " + repo)
    _, _, ref, endpoint = row
    return library.select(
        label,
        paths,
        ref,
        host.tree(endpoint, ref),
        lambda oid: host.blob(endpoint, oid, opts.get("max_file_bytes", 524288)),
    )


def run(root, recipe, apply=None):
    if not (root / ".git").exists():
        raise ValueError("Initialize the extracted kit first with team.py init or Start.command.")
    if not recipe.is_file():
        raise ValueError("No recipe found. Copy seed.example.toml to seed.toml and select sources.")
    plan = tomllib.loads(recipe.read_text())
    fields(plan, "version wiki references")
    if type(plan.get("version")) is not int or plan["version"] != 1:
        raise ValueError("Expected seed version = 1.")
    spec, inputs = plan.get("wiki", {}), plan.get("references", [])
    if not isinstance(inputs, list) or not isinstance(spec, dict) or not (inputs or spec.get("projects")):
        raise ValueError("Select at least one project or reference source.")
    base = k.published(root)
    if (
        k.git(root, "status", "--porcelain", "--", "knowledge.toml")
        or k.view(root, base, "knowledge.toml") != (root / "knowledge.toml").read_text().strip()
    ):
        raise ValueError("Use the published wiki configuration before seeding.")
    old = k.check(root, base)
    if hub.damaged(root, base, old):
        raise ValueError("Repair the existing indexes before seeding.")
    before = k.config(root)
    cfg = settings(before, spec, inputs, old["projects"])
    if (
        cfg["collection"]["provider"] != "local"
        and not cfg["collection"].get("repositories")
        and not cfg.get("reference_sources")
        and not cfg["collection"].get("discover")
    ):
        raise ValueError("Choose at least one hosted source for scheduled collection.")
    opts = cfg["collection"]
    default = cfg["knowledge"]["branch"]
    refs = library.catalog(root, base)
    additions = {}
    lines = [
        f"Wiki: {cfg['knowledge']['title']} · {opts['provider']} · {cfg['knowledge'].get('repository') or 'local only'} · {default} {base[:10]}"
    ]
    for item in inputs:
        if (
            "checkout" in item
            and (recipe.resolve().parent / Path(item["checkout"]).expanduser()).resolve() == root.resolve()
        ):
            raise ValueError("The knowledge checkout cannot seed itself.")
        docs = collect(item, recipe.resolve().parent, cfg)
        label = item["label"]
        previous = {key for key, r in refs.items() if r["source"] == label}
        if previous - docs.keys():
            raise ValueError(
                "Selection lost existing paths for " + label + ". Review moves or retirements separately."
            )
        lines.append(f"{label}: {len(docs)} references from {item.get('repository', 'local Git')}")
        for key, doc in sorted(docs.items()):
            meta = tomllib.loads(doc[4:].split("\n+++\n", 1)[0])
            if key in refs and refs[key]["blob"] == meta["blob"]:
                continue
            additions[key] = doc
            lines.append(f"  {meta['document']} · {meta['status']} · {meta['revision'][:10]}")
    projects, changes = dict(old["projects"]), {}
    if spec.get("projects"):
        # Keep previously registered projects intact, but only read the requested subset.
        names = spec["projects"]
        selected = dict(cfg, collection=dict(opts, repositories=names))
        subset = {name: projects[name] for name in names if name in projects}
        rows, changes = scan(selected, root, subset)
        projects.update(rows)
        for name, p in sorted(rows.items()):
            p["provider"] = opts["provider"]
            lines.append(f"{name} · {p['branch']} {p['commit'][:10]} · {len(p['files'])} documents")
        lines.extend("  " + name for name in sorted(changes))
        if any(body is None for body in changes.values()):
            raise ValueError("Project documents were removed. Review those changes with maintain first.")
    refresh = bool(projects) and hub.inventory(projects) != hub.inventory(old["projects"])
    if not additions and not refresh and cfg == before:
        return "\n".join([*lines, "Already seeded. No changes or new branch."])

    def write(scratch):
        if cfg != before:
            k.dump(scratch / "knowledge.toml", config_text(cfg))
        for key, doc in additions.items():
            k.dump(scratch / "library" / (key + ".md"), doc)
        if refresh:
            answer = curate.edit(scratch, dict(old, projects=projects), changes, [])
            hub.update(scratch, old, projects, changes, answer)

    title = f"Seed {len(additions)} references and {len(changes)} project documents"
    with hub.checked_draft(root, base, default, title, write, extra=("knowledge.toml",)) as scratch:
        data = k.check(scratch, "HEAD")
        staged = library.catalog(scratch, "HEAD")
        if set(staged) != set(refs) | set(additions) or k.rules(scratch, "HEAD") != k.rules(root, base):
            raise ValueError("The seed did not match the expected reference and policy scope.")
        if hub.damaged(scratch, "HEAD", data):
            raise ValueError("Seed indexes did not validate.")
        tree = k.git(scratch, "rev-parse", "HEAD^{tree}")
        token = hashlib.sha256(f"{base}:{tree}".encode()).hexdigest()[:16]
        name = "seed/" + token
        lines.extend(
            [
                title,
                f"Result: {len(data['projects'])} projects · {len(data['topics'])} topics · {len(staged)} references. No policy changes.",
            ]
        )
        if apply is None:
            return "\n".join([*lines, "Preview only. Repeat this command with --apply " + token])
        if token != apply:
            raise ValueError("The wiki, source documents or settings changed. Preview again.")
        ref = "refs/heads/" + name
        if k.git(root, "branch", "--list", name):
            if k.git(root, "rev-parse", ref + "^{tree}") != tree or k.git(
                root, "rev-list", "-1", "--parents", ref
            ).split()[1:] != [base]:
                raise ValueError("Existing seed branch differs. No changes made.")
        else:
            k.git(root, "fetch", "--no-write-fetch-head", "--no-tags", "-q", str(scratch), "HEAD:" + ref)
        return "\n".join(
            [
                *lines,
                f"Review branch: {name}",
                f"Inspect: git diff {default}...{name}",
                "Nothing merged or pushed.",
            ]
        )
