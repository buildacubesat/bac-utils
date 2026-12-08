# SPDX-License-Identifier: MIT
"""bac-kicad-maintain – keep KiCad boards, schematics and the library on the project conventions.

``check`` and ``apply`` normalize text (size, stroke, centering, keep
upright), courtyard line widths and, when asked, via sizes on boards, label
sizes on schematics and the title block's company on both; ``--audit``
reads a repository and reports unused footprints and models, broken links
and field mismatches, and ``apply`` prefixes the unused files ``#unused-``;
``--catalog`` checks the part catalogs as data and regenerates the slot
tables of their READMEs; ``showcase`` writes one generated KiCad project per
catalog that places every row once; ``stats`` lists the sizes a file uses;
``rename-library`` moves a schematic's symbols to another library nickname,
cached copies included; ``split-library`` turns the packed symbol library
into a ``.kicad_symdir`` and points every sym-lib-table at it.
Files are edited by span, so a diff shows only the intended tokens. Nothing
is written without confirmation (``--yes`` in scripts), a ``.bak`` keeps the
previous content unless ``--no-backup``, and ``--dry-run`` only reports.

Exit codes: 0 done (``check``: nothing to change, no audit or catalog
findings), 1 ``check`` found changes or findings, a file could not be read or a write or
rename failed, 2 bad arguments. ``showcase`` exits 0 whatever its report lists;
``split-library`` exits 1 when the conversion or the audit after it does not
come out as before (the tables are then restored and the packed file kept).
"""

from __future__ import annotations

import difflib
import json
import os
import shutil
from dataclasses import dataclass, replace
from pathlib import Path

import typer

from bac_common import cli as bac_cli
from bac_common import ui
from bac_common.config import default_config_path, write_config
from bac_common.errors import BacError, UsageError
from bac_common.sexp import parse_file
from bac_kicad_common.files import confirm, write_back
from bac_kicad_common.library import SYMBOL_SUFFIX, SYMDIR_SUFFIX, find_symbol_libraries
from bac_kicad_common.report import print_item

from . import __version__
from .audit import (
    Rename,
    Report,
    Repository,
    SymbolEdit,
    audit,
    find_symbol_library,
    load_repository,
    plan_renames,
    rel,
)
from .catalogs import CatalogReport, inspect
from .config import CONFIG_TEMPLATE, OPERATIONS, TOOL, Settings, load_settings, number, validate
from .maintain import Outcome, discover, suffixes_for, transform
from .showcase import LABELS, PLACEHOLDER, FileOp, Library, Showcase, SymbolWrite, build, ensure_placeholder
from .split import SplitPlan, TableEdit, compare_reports, convert, find_kicad_cli, plan_split
from .split import command as split_command

app = typer.Typer(
    add_completion=False,
    rich_markup_mode=None,
    pretty_exceptions_enable=False,
    help=(
        "Build a CubeSat – text, courtyard, via, label and title-block conventions on KiCad "
        "boards and schematics, the library audit, the catalog check and showcase projects, and "
        "symbol-library renames and the library split, by span."
    ),
    epilog=(
        "\b\n"
        "Examples:\n"
        "  bac-kicad-maintain check boards/ --diff\n"
        "  bac-kicad-maintain apply board.kicad_pcb --vias --yes\n"
        "  bac-kicad-maintain check ~/bac/bac-hardware --audit\n"
        "  bac-kicad-maintain apply ~/bac/bac-hardware --catalog\n"
        "  bac-kicad-maintain showcase ~/bac/bac-hardware --dry-run\n"
        "  bac-kicad-maintain rename-library . --from 'bac Library v1' --to 'bac v2'\n"
        "  bac-kicad-maintain split-library ~/bac/bac-hardware --dry-run"
    ),
)


@dataclass(slots=True)
class Global:
    config: str | None


@dataclass(slots=True)
class Plan:
    path: Path
    original: str
    outcome: Outcome
    written: bool = False

    @property
    def changed(self) -> bool:
        return self.outcome.text != self.original


def main() -> None:
    bac_cli.run(_main)


def _main(argv: list[str], debug: bool) -> int:
    return bac_cli.run_typer(app, argv, TOOL)


def _version(value: bool) -> None:
    if value:
        typer.echo(bac_cli.version_string(TOOL, __version__))
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    version: bool = typer.Option(False, "-v", "--version", callback=_version, is_eager=True, help="Print version."),
    config: str | None = typer.Option(
        None, "--config", metavar="PATH", help=f"TOML config (~/.config/bac/{TOOL}.toml)."
    ),
) -> None:
    ctx.obj = Global(config=config)
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit()


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

PathsArg = typer.Argument(..., metavar="PATH...", help="Board or schematic files, or folders (recursive).")
Exclude = typer.Option(None, "--exclude", metavar="GLOB", help="Skip paths matching GLOB; repeatable.")
Diff = typer.Option(False, "--diff", help="Show a unified diff per changed file.")
Json = typer.Option(False, "--json", help="Print a machine-readable report instead.")
DryRun = typer.Option(False, "--dry-run", help="Report what would change; write nothing.")
Yes = typer.Option(False, "--yes", help="Write without asking.")
NoBackup = typer.Option(False, "--no-backup", help="Do not keep <file>.bak copies.")
Text = typer.Option(False, "--text", help="Select text normalization on boards.")
Courtyards = typer.Option(False, "--courtyards", help="Select courtyard line widths on boards.")
Vias = typer.Option(False, "--vias", help="Select via resizing on boards (off unless selected).")
Labels = typer.Option(False, "--labels", help="Select label sizes on schematics.")
Titleblock = typer.Option(False, "--titleblock", help="Select the title block's company on boards and sheets.")
Audit = typer.Option(False, "--audit", help="The library audit of one repository root; alone.")
CatalogOpt = typer.Option(False, "--catalog", help="The part-catalog check of one repository root; alone.")
ViaDiameter = typer.Option(None, "--via-diameter", metavar="MM", help="Via diameter; needs --vias.")
ViaDrill = typer.Option(None, "--via-drill", metavar="MM", help="Via drill; needs --vias.")
PreserveNet = typer.Option(None, "--preserve-net", metavar="GLOB", help="Nets whose vias keep their size; repeatable.")
ViaTypes = typer.Option(None, "--via-types", metavar="TYPE", help="through, blind, micro; repeatable or commas.")


@app.command("check")
def check(
    ctx: typer.Context,
    paths: list[Path] = PathsArg,
    text: bool = Text,
    courtyards: bool = Courtyards,
    vias: bool = Vias,
    labels: bool = Labels,
    titleblock: bool = Titleblock,
    audit_: bool = Audit,
    catalog: bool = CatalogOpt,
    via_diameter: float | None = ViaDiameter,
    via_drill: float | None = ViaDrill,
    preserve_net: list[str] | None = PreserveNet,
    via_types: list[str] | None = ViaTypes,
    exclude: list[str] | None = Exclude,
    diff: bool = Diff,
    as_json: bool = Json,
) -> None:
    """Report what apply would change; exit 1 if it would."""
    settings, selected = _settings(
        ctx, text, courtyards, vias, labels, titleblock, audit_, catalog, via_diameter, via_drill, preserve_net,
        via_types,
    )  # fmt: skip
    if "audit" in selected:
        _audit_run(paths, settings, "check", diff=diff, as_json=as_json, exclude=exclude)
        return
    if "catalog" in selected:
        _catalog_run(paths, settings, "check", diff=diff, as_json=as_json, exclude=exclude)
        return
    files = discover(paths, suffixes_for("check", selected), (*settings.exclude, *(exclude or [])))
    _opening(as_json, f"Checking {len(files)} file(s): {', '.join(sorted(selected))}.")
    plans = _plan(files, settings, "check", selected)
    _show(plans, diff=diff, as_json=as_json)
    _summary(plans, command="check", as_json=as_json)
    if any(p.changed for p in plans):
        raise typer.Exit(1)


@app.command("apply")
def apply(
    ctx: typer.Context,
    paths: list[Path] = PathsArg,
    text: bool = Text,
    courtyards: bool = Courtyards,
    vias: bool = Vias,
    labels: bool = Labels,
    titleblock: bool = Titleblock,
    audit_: bool = Audit,
    catalog: bool = CatalogOpt,
    via_diameter: float | None = ViaDiameter,
    via_drill: float | None = ViaDrill,
    preserve_net: list[str] | None = PreserveNet,
    via_types: list[str] | None = ViaTypes,
    exclude: list[str] | None = Exclude,
    diff: bool = Diff,
    as_json: bool = Json,
    dry_run: bool = DryRun,
    yes: bool = Yes,
    no_backup: bool = NoBackup,
) -> None:
    """Normalize the selected sizes in place with .bak copies; --audit renames, --catalog rewrites READMEs."""
    settings, selected = _settings(
        ctx, text, courtyards, vias, labels, titleblock, audit_, catalog, via_diameter, via_drill, preserve_net,
        via_types,
    )  # fmt: skip
    if "audit" in selected:
        _audit_run(
            paths,
            settings,
            "apply",
            diff=diff,
            as_json=as_json,
            exclude=exclude,
            dry_run=dry_run,
            yes=yes,
            backup=not no_backup,
        )
        return
    if "catalog" in selected:
        _catalog_run(
            paths,
            settings,
            "apply",
            diff=diff,
            as_json=as_json,
            exclude=exclude,
            dry_run=dry_run,
            yes=yes,
            backup=not no_backup,
        )
        return
    files = discover(paths, suffixes_for("apply", selected), (*settings.exclude, *(exclude or [])))
    _opening(as_json, f"Applying {', '.join(sorted(selected))} to {len(files)} file(s).")
    plans = _plan(files, settings, "apply", selected)
    _show(plans, diff=diff, as_json=as_json)
    written = _write_all(plans, dry_run=dry_run, yes=yes, backup=not no_backup, as_json=as_json)
    _summary(plans, command="apply", as_json=as_json, dry_run=dry_run)
    if not dry_run and written < sum(p.changed for p in plans):
        raise typer.Exit(1)


@app.command("stats")
def stats(
    ctx: typer.Context,
    paths: list[Path] = PathsArg,
    labels: bool = Labels,
    exclude: list[str] | None = Exclude,
    as_json: bool = Json,
) -> None:
    """List text and via sizes of boards, label sizes of sheets."""
    settings = load_settings(ctx.obj.config)
    selected = {"labels"} if labels else {"text", "vias"}
    files = discover(paths, suffixes_for("stats", selected), (*settings.exclude, *(exclude or [])))
    _opening(as_json, f"Reading {len(files)} file(s).")
    plans = _plan(files, settings, "stats", selected)
    if as_json:
        rows = [{"path": str(p.path), "stats": p.outcome.stats} for p in plans]
        typer.echo(json.dumps({"tool": TOOL, "version": __version__, "files": rows}, indent=2))
        return
    for plan in plans:
        print_item(_kind(plan.path), plan.path.name)
        for kind, sizes in plan.outcome.stats.items():
            if not sizes:
                ui.dim(f"no {kind}")
                continue
            ui.table(
                None,
                [(kind.capitalize(), 1), ("Count", 0, "right")],
                [[ui.esc(description), str(count)] for description, count in sizes.items()],
                secondary=True,
            )
    ui.summary([("Files", len(plans))])


@app.command("rename-library")
def rename_library(
    ctx: typer.Context,
    paths: list[Path] = PathsArg,
    old: str = typer.Option(..., "--from", metavar="NAME", help="The library nickname to replace."),
    new: str = typer.Option(..., "--to", metavar="NAME", help="The nickname to use instead."),
    exclude: list[str] | None = Exclude,
    diff: bool = Diff,
    as_json: bool = Json,
    dry_run: bool = DryRun,
    yes: bool = Yes,
    no_backup: bool = NoBackup,
) -> None:
    """Move symbols to another library nickname, cache included."""
    for value in (old, new):
        if not value or ":" in value or any(ord(c) < 32 for c in value):
            raise UsageError("A library nickname is not empty and has no colon or control character.")
    if old == new:
        raise UsageError("--from and --to name the same library.")
    settings = load_settings(ctx.obj.config)
    files = discover(paths, suffixes_for("rename-library", set()), (*settings.exclude, *(exclude or [])))
    _opening(as_json, f"Renaming library {old!r} to {new!r} in {len(files)} schematic(s).")
    plans = _plan(files, settings, "rename-library", set(), old=old, new=new)
    _show(plans, diff=diff, as_json=as_json)
    written = _write_all(plans, dry_run=dry_run, yes=yes, backup=not no_backup, as_json=as_json)
    _summary(plans, command="rename-library", as_json=as_json, dry_run=dry_run)
    if not dry_run and written < sum(p.changed for p in plans):
        raise typer.Exit(1)


@app.command("split-library")
def split_library(
    ctx: typer.Context,
    root: Path = typer.Argument(..., metavar="ROOT", help="The repository root."),
    kicad_cli: str | None = typer.Option(None, "--kicad-cli", metavar="PATH", help="kicad-cli (found on PATH)."),
    global_path: Path | None = typer.Option(
        None, "--global-table", metavar="PATH", help="KiCad's global sym-lib-table (found in KiCad 10's config)."
    ),
    no_global: bool = typer.Option(False, "--no-global-table", help="Leave KiCad's global sym-lib-table alone."),
    as_json: bool = Json,
    dry_run: bool = DryRun,
    yes: bool = Yes,
    no_backup: bool = NoBackup,
) -> None:
    """Turn the packed symbol library into a .kicad_symdir; every sym-lib-table follows."""
    if global_path is not None and no_global:
        raise UsageError("--global-table and --no-global-table contradict each other.")
    settings = load_settings(ctx.obj.config)
    root = root.expanduser().resolve()  # table URIs resolve against absolute paths, also for ROOT "."
    if not root.is_dir():
        raise UsageError("split-library takes one directory: the repository root.")
    library = Path(settings.audit_library)
    library = library if library.is_absolute() else root / library
    if not library.is_dir():
        raise UsageError(f"No library folder at {library}.", "Set [audit] library to the folder with symbols/.")
    catalogs = [Path(c) for c in settings.audit_catalogs]
    _opening(as_json, f"Splitting the symbol library under {library}.")
    found = find_symbol_libraries(library)
    if len(found) == 2 and found[0].suffix == SYMBOL_SUFFIX and found[1] == found[0].with_suffix(SYMDIR_SUFFIX):
        _leftover(root, library, found[0], global_path=global_path, search_global=not no_global)
    packed = find_symbol_library(library)
    if packed is None:
        raise UsageError(f"No symbol library under {library}.")
    if packed.is_dir():
        if as_json:
            typer.echo(json.dumps({"tool": TOOL, "version": __version__, "command": "split-library",
                                   "library": str(packed), "split": True}, indent=2))  # fmt: skip
        else:
            ui.ok(f"{ui.path(rel_root(root, packed))} is split already")
        return
    with ui.spinner("Reading the library, the tables and the boards…") if not as_json else _quiet():
        plan = plan_split(root, library, packed, global_path=global_path, search_global=not no_global)
        before = audit(load_repository(root, library, catalogs))
    if plan.target.exists():
        raise UsageError(f"{rel_root(root, plan.target)} exists already.", "Move it away and run again.")
    if not plan.tables and not dry_run:
        raise UsageError(
            f"No sym-lib-table under {root} names {plan.packed.name}; nothing would follow the split.",
            "Check the dry run's table list and [audit] library.",
        )
    cli_path = find_kicad_cli(kicad_cli)
    if kicad_cli and cli_path is None and not dry_run:
        raise UsageError(f"No executable kicad-cli at {kicad_cli}.")
    if not as_json:
        _split_show(plan, cli_path)
    if cli_path is None and not dry_run:
        raise UsageError("kicad-cli not found.", "Pass --kicad-cli PATH.")
    if dry_run:
        if as_json:
            _split_json(plan, dry_run=True, unchanged=None, removed=False)
        else:
            _split_summary(plan, dry_run=True)
        return
    assert cli_path is not None
    _check_lock(plan.packed)
    for edit in plan.tables:
        _unchanged(edit.path, edit.original)
    if not as_json:
        ui.warn("close KiCad first: it keeps the global table open and writes it back when it quits")
        confirm(f"Convert {plan.packed.name} and rewrite {len(plan.tables)} table(s)?", yes=yes)
    elif not yes:
        raise UsageError("--json writes only with --yes; there is no prompt in a report.")
    with ui.spinner("Converting with kicad-cli…") if not as_json else _quiet():
        problems = convert(plan, cli_path)
    if problems:
        if not as_json:
            for line in problems:
                ui.fail(ui.esc(line))
            ui.dim(f"the tables are unchanged; remove {rel_root(root, plan.target)} and run again")
        else:
            _split_json(plan, dry_run=False, unchanged=None, removed=False, problems=problems)
        raise typer.Exit(1)
    if not as_json:
        ui.ok(f"Wrote {ui.path(rel_root(root, plan.target))}  [dim]{plan.symbols} symbols[/]")
    written: list[TableEdit] = []  # the tables touched, the one a write failed on included
    folder = rel_root(root, plan.target)
    try:
        _split_tables(plan, written, backup=not no_backup, as_json=as_json)
        with ui.spinner("Auditing against the folder…") if not as_json else _quiet():
            after = audit(load_repository(root, library, catalogs, symbol_library=plan.target))
        differences = compare_reports(before, after)
    except BacError as exc:
        lost = _restore_tables(written, as_json=as_json)
        problems = [exc.message, *lost]
        if as_json:
            _split_json(plan, dry_run=False, unchanged=None, removed=False, problems=problems)
        else:
            ui.fail(ui.esc(exc.message))
            ui.dim(f"{_restored(lost)}; {plan.packed.name} is kept; remove {folder} and run again")
        raise typer.Exit(1) from None
    except BaseException:  # an interrupt or a bug: the tables go back before anything else
        _restore_tables(written, as_json=as_json)
        raise
    if differences:
        lost = _restore_tables(written, as_json=as_json)
        if as_json:
            _split_json(plan, dry_run=False, unchanged=False, removed=False, problems=[*differences, *lost])
        else:
            for line in differences:
                ui.fail(ui.esc(line))
            ui.dim(f"the audit changed: {_restored(lost)} and {plan.packed.name} is kept; {folder} is left to look at")
        raise typer.Exit(1)
    try:
        if no_backup:
            plan.packed.unlink()
        else:
            os.replace(plan.packed, plan.packed.with_name(plan.packed.name + ".bak"))
    except OSError as exc:
        raise BacError(
            f"The split is done and every table names {plan.target.name}, but {plan.packed.name} could not be removed.",
            f"{exc.strerror or exc}; remove {rel_root(root, plan.packed)} by hand.",
        ) from exc
    if as_json:
        _split_json(plan, dry_run=False, unchanged=True, removed=True)
        return
    note = "" if no_backup else f" [dim](kept as {ui.esc(plan.packed.name)}.bak)[/]"
    ui.ok(f"The audit is unchanged; removed {ui.path(rel_root(root, plan.packed))}{note}")
    _split_summary(plan, dry_run=False)


@app.command("showcase")
def showcase(
    ctx: typer.Context,
    root: Path = typer.Argument(..., metavar="ROOT", help="The repository root with the catalogs and the library."),
    catalog: list[str] | None = typer.Option(
        None, "--catalog", metavar="NAME", help="Only this catalog: passives, ics or other; repeatable."
    ),
    as_json: bool = Json,
    dry_run: bool = DryRun,
    yes: bool = Yes,
    no_backup: bool = NoBackup,
) -> None:
    """Write the catalog showcase projects: every catalog row placed once."""
    settings = load_settings(ctx.obj.config)
    root = root.expanduser()
    if not root.is_dir():
        raise UsageError("showcase takes one directory: the repository root.", "Example: showcase ~/bac/bac-hardware")
    names = [n.strip() for value in catalog or [] for n in value.split(",") if n.strip()]
    _opening(as_json, f"Generating the catalog showcase projects under {root}.")
    with ui.spinner("Reading the catalogs and the library…") if not as_json else _quiet():
        library, shows = build(root, settings, names or None)
        needed = any(p.symbol.name == PLACEHOLDER for s in shows for p in s.placements)
        symbols = ensure_placeholder(library) if needed else None
    if as_json:
        if not dry_run and not yes:
            raise UsageError("--json writes only with --yes; there is no prompt in a report.")
    else:
        _showcase_show(root, shows, symbols)
    pending = sum(len(s.pending) for s in shows) + (symbols is not None)
    written = failed = 0
    if pending and not dry_run:
        for op in (op for s in shows for op in s.pending):
            _check_lock(op.path)  # an open project stops the run before anything is written
        if not as_json:
            confirm(f"Write or remove {pending} file(s)?", yes=yes)
        written, failed = _showcase_write(root, library, shows, symbols, backup=not no_backup, as_json=as_json)
    elif not pending and not as_json:
        ui.dim("nothing to write")
    if as_json:
        _showcase_json(root, shows, symbols is not None, dry_run, written, failed)
    else:
        rows: list[tuple[str, int | str]] = [
            (f"{LABELS[s.catalog]} rows placed", s.counts["Placed in the schematic"]) for s in shows
        ]
        rows.append(("Report lines", sum(len(s.findings) for s in shows)))
        rows.append(("Files to write or remove", pending) if dry_run else ("Files written or removed", written))
        ui.summary(rows, dry_run=dry_run)
    if failed:
        raise typer.Exit(1)


@app.command("init")
def init(ctx: typer.Context) -> None:
    """Write the config file with the board conventions."""
    target = Path(ctx.obj.config).expanduser() if ctx.obj.config else default_config_path(TOOL)
    if write_config(target, CONFIG_TEMPLATE):
        ui.ok(f"Wrote {ui.path(target)}")
    else:
        ui.warn(f"{ui.path(target)} exists; left unchanged")
    ui.step("Edit the sizes there, or turn an operation on with `enabled = true` so it runs without a flag.")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _settings(
    ctx: typer.Context,
    text: bool,
    courtyards: bool,
    vias: bool,
    labels: bool,
    titleblock: bool,
    audit_: bool,
    catalog: bool,
    via_diameter: float | None,
    via_drill: float | None,
    preserve_net: list[str] | None,
    via_types: list[str] | None,
) -> tuple[Settings, set[str]]:
    """The config with the command-line overrides, and the operations this run performs."""
    settings = load_settings(ctx.obj.config)
    flags = {
        "text": text,
        "courtyards": courtyards,
        "vias": vias,
        "labels": labels,
        "titleblock": titleblock,
        "audit": audit_,
        "catalog": catalog,
    }
    selected = {name for name in OPERATIONS if flags[name]} or settings.enabled()
    if not selected:
        raise UsageError(
            "No operation selected.",
            "Pass --text, --courtyards, --vias, --labels, --titleblock, --audit or --catalog, "
            "or enable one in the config.",
        )
    for alone in ("audit", "catalog"):
        if alone in selected and len(selected) > 1:
            raise UsageError(
                f"--{alone} runs on its own.", "It reads a repository root, not the files the other operations edit."
            )
    overrides: dict[str, object] = {}
    if via_diameter is not None:
        overrides["via_diameter"] = _positive(via_diameter, "--via-diameter")
    if via_drill is not None:
        overrides["via_drill"] = _positive(via_drill, "--via-drill")
    if preserve_net is not None:
        overrides["preserve_nets"] = tuple(preserve_net)
    if via_types is not None:
        overrides["via_types"] = tuple(t.strip() for value in via_types for t in value.split(",") if t.strip())
    if overrides and "vias" not in selected:
        raise UsageError("The via options need --vias (or vias.enabled = true in the config).")
    if overrides:
        settings = replace(settings, **overrides)
        try:
            validate(settings)
        except BacError as exc:
            raise UsageError(exc.message, exc.detail) from None
    return settings, selected


def _positive(value: float, flag: str) -> float:
    n = number(value)
    if n <= 0 or n.as_tuple().exponent < -6:
        raise UsageError(f"{flag} must be positive with at most six decimals, got {value}.")
    return value


def _kind(path: Path) -> str:
    return "sch" if path.suffix.lower() == ".kicad_sch" else "pcb"


def _opening(as_json: bool, description: str) -> None:
    if not as_json:
        ui.opening(TOOL, __version__, description)


def _plan(
    files: list[Path],
    settings: Settings,
    command: str,
    selected: set[str],
    *,
    old: str | None = None,
    new: str | None = None,
) -> list[Plan]:
    """Parse and plan every file before anything is written: one bad file stops the batch."""
    plans: list[Plan] = []
    for path in files:
        text, root = parse_file(path)
        try:
            outcome = transform(text, root, settings, command, selected, old=old, new=new, where=str(path))
        except BacError as exc:
            raise BacError(f"{path}: {exc.message}", exc.detail) from None
        plans.append(Plan(path, text, outcome))
    return plans


def _write_all(plans: list[Plan], *, dry_run: bool, yes: bool, backup: bool, as_json: bool) -> int:
    """Confirm once, then write every changed file. Returns how many were written."""
    pending = [p for p in plans if p.changed]
    if not pending or dry_run:
        return 0
    if not as_json:
        confirm(f"Write {len(pending)} file(s)?", yes=yes)
    elif not yes:
        raise UsageError("--json writes only with --yes; there is no prompt in a report.")
    written = 0
    for plan in pending:
        try:
            with plan.path.open(encoding="utf-8", newline="") as f:
                if f.read() != plan.original:
                    raise BacError("The file changed after it was planned; run again.")
            saved = write_back(plan.path, plan.outcome.text, backup=backup)
        except BacError as exc:
            if not as_json:
                ui.fail(f"{ui.path(plan.path)}: {ui.esc(exc.message)}")
            continue
        written += 1
        plan.written = True
        if not as_json:
            note = f" [dim](backup {ui.esc(saved.name)})[/]" if saved else ""
            ui.ok(f"Wrote {ui.path(plan.path)}{note}")
    return written


def _show(plans: list[Plan], *, diff: bool, as_json: bool) -> None:
    """One block per file: the counts of what changes, and the diff when asked."""
    if as_json:
        if diff:
            raise UsageError("--json and --diff do not combine; the report has no place for a diff.")
        return
    for plan in plans:
        if not plan.changed:
            ui.dim(f"{ui.esc(plan.path.name)}: nothing to change")
            continue
        print_item(_kind(plan.path), plan.path.name)
        for key, value in plan.outcome.counts.items():
            ui.step(f"    ~ {ui.esc(key)}: {value}")
        if diff:
            lines = difflib.unified_diff(
                plan.original.splitlines(keepends=True),
                plan.outcome.text.splitlines(keepends=True),
                fromfile=str(plan.path),
                tofile=f"{plan.path} (maintained)",
            )
            ui.console.print("".join(lines).rstrip("\n"), markup=False, highlight=False, soft_wrap=True)


def _summary(plans: list[Plan], *, command: str, as_json: bool, dry_run: bool = False) -> None:
    changed = [p for p in plans if p.changed]
    written = sum(p.written for p in plans)
    totals: dict[str, int] = {}
    for plan in plans:
        for key, value in plan.outcome.counts.items():
            totals[key] = totals.get(key, 0) + value
    if as_json:
        rows = [
            {"path": str(p.path), "changed": p.changed, "written": p.written, "counts": p.outcome.counts} for p in plans
        ]
        report = {
            "tool": TOOL,
            "version": __version__,
            "command": command,
            "dry_run": dry_run,
            "files": rows,
            "changed_files": len(changed),
            "written_files": written,
        }
        typer.echo(json.dumps(report, indent=2))
        return
    rows_out: list[tuple[str, int | str]] = [("Files scanned", len(plans))]
    rows_out += [(key[0].upper() + key[1:], value) for key, value in totals.items()]
    if command == "check" or dry_run:
        rows_out.append(("Files to change", len(changed)))
    else:
        rows_out.append(("Files written", written))
    ui.summary(rows_out, dry_run=dry_run)


# ---------------------------------------------------------------------------
# The catalog check
# ---------------------------------------------------------------------------


def _catalog_run(
    paths: list[Path],
    settings: Settings,
    command: str,
    *,
    diff: bool,
    as_json: bool,
    exclude: list[str] | None,
    dry_run: bool = False,
    yes: bool = False,
    backup: bool = True,
) -> None:
    if len(paths) != 1 or not Path(paths[0]).expanduser().is_dir():
        raise UsageError(
            "--catalog takes one directory: the repository root.", "Example: check ~/bac/bac-hardware --catalog"
        )
    if exclude:
        raise UsageError("--catalog reads the configured catalog folders; --exclude does not apply.")
    if as_json and diff:
        raise UsageError("--diff and --json do not combine.", "The JSON report names the stale READMEs.")
    root = Path(paths[0]).expanduser()
    _opening(as_json, f"Checking the part catalogs under {root}.")
    report = inspect(root, [Path(c) for c in settings.audit_catalogs])
    if as_json:
        _catalog_json(report, command, dry_run)
    else:
        _catalog_show(report, diff=diff)
    if command == "check":
        if not as_json:
            _catalog_summary(report, command)
        if report.total:
            raise typer.Exit(1)
        return
    written = _catalog_write(report, dry_run=dry_run, yes=yes, backup=backup, as_json=as_json)
    if not as_json:
        _catalog_summary(report, command, written=written, dry_run=dry_run)
    if not dry_run and written < len(report.readmes):
        raise typer.Exit(1)


def _catalog_show(report: CatalogReport, *, diff: bool) -> None:
    folders = ", ".join(f"{name} {ui.esc(str(rel_root(report.root, path)))}" for name, path in report.folders.items())
    ui.dim(f"{report.catalog.counts()}; {folders}")
    for name, version in report.catalog.versions.items():
        if not version:
            ui.dim(f"{name}: no version history in README.md")
    for note in report.notes:
        ui.dim(note)
    for readme in report.plain:
        ui.dim(f"{ui.esc(str(rel_root(report.root, readme)))} has no generated sections (3 Slots, 4 Catalog)")
    if report.findings:
        ui.rule(f"catalog findings ({len(report.findings)})")
        for f in report.findings:
            ui.step(f"  [dim]{ui.esc(f.file)}[/]  {ui.path(f.row)}  {ui.esc(f.detail)}")
    if report.readmes:
        ui.rule(f"stale README tables ({len(report.readmes)})")
        for plan in report.readmes:
            ui.step(f"  {ui.path(rel_root(report.root, plan.path))}  [dim]sections 3 and 4 differ from the CSV[/]")
            if diff:
                for line in difflib.unified_diff(
                    plan.original.splitlines(), plan.text.splitlines(), str(plan.path), str(plan.path), lineterm=""
                ):
                    ui.console.print(ui.esc(line), markup=True, highlight=False)


def rel_root(root: Path, path: Path) -> Path:
    try:
        return path.resolve().relative_to(root.resolve())
    except ValueError:
        return path


def _catalog_json(report: CatalogReport, command: str, dry_run: bool) -> None:
    out = {
        "tool": TOOL,
        "version": __version__,
        "command": command,
        "catalog": True,
        "dry_run": dry_run,
        "root": str(report.root),
        "folders": {name: str(path) for name, path in report.folders.items()},
        "versions": report.catalog.versions,
        "counts": {
            "passives": len(report.catalog.passives),
            "ics": len(report.catalog.ics),
            "other": len(report.catalog.other),
        },
        "findings": [{"file": f.file, "row": f.row, "detail": f.detail} for f in report.findings],
        "stale_readmes": [str(p.path) for p in report.readmes],
        "plain_readmes": [str(p) for p in report.plain],
    }
    typer.echo(json.dumps(out, indent=2))


def _catalog_summary(report: CatalogReport, command: str, *, written: int = 0, dry_run: bool = False) -> None:
    rows: list[tuple[str, int | str]] = [
        ("Catalog findings", len(report.findings)),
        ("Stale README tables", len(report.readmes)),
    ]
    if command == "apply" and not dry_run:
        rows.append(("Files written", written))
    ui.summary(rows, dry_run=dry_run)


def _catalog_write(report: CatalogReport, *, dry_run: bool, yes: bool, backup: bool, as_json: bool) -> int:
    if not report.readmes:
        if not as_json:
            ui.dim("nothing to rewrite")
        return 0
    if dry_run:
        return 0
    if not as_json:
        confirm(f"Rewrite {len(report.readmes)} README file(s)?", yes=yes)
    elif not yes:
        raise UsageError("--json writes only with --yes; there is no prompt in a report.")
    done = 0
    for plan in report.readmes:
        try:
            _unchanged(plan.path, plan.original)
            saved = write_back(plan.path, plan.text, backup=backup)
        except BacError as exc:
            if not as_json:
                ui.fail(f"{ui.path(rel_root(report.root, plan.path))}: {ui.esc(exc.message)}")
            continue
        done += 1
        if not as_json:
            note = f" [dim](backup {ui.esc(saved.name)})[/]" if saved else ""
            ui.ok(f"Wrote {ui.path(rel_root(report.root, plan.path))}{note}")
    return done


# ---------------------------------------------------------------------------
# The showcase projects
# ---------------------------------------------------------------------------


def _showcase_show(root: Path, shows: list[Showcase], add_symbol: SymbolWrite | None) -> None:
    for show in shows:
        c = show.counts
        version = f"v{show.version}, {show.date}" if show.version else "no version history"
        ui.rule(f"{LABELS[show.catalog]} ({version})")
        slot = c["With the slot reference's symbol"]
        ui.step(
            f"  {c['Catalog rows']} rows on {len(show.sheets)} sheet(s): {c['With their own library symbol']} own, "
            f"{c['With a symbol from a board']} from a board, {slot} slot symbol, {c['As placeholder']} placeholder; "
            f"{c['On the board']} on the board, {c['Schematic only']} schematic only"
        )
        for f in show.findings:
            ui.step(f"  [dim]{ui.esc(f.kind)}[/]  {ui.path(f.row)}  {ui.esc(f.text)}")
        quiet = sum(f.state in ("unchanged", "kept") for f in show.files)
        for op in show.pending:
            ui.step(f"  [dim]{op.state}[/]  {ui.path(rel_root(root, op.path))}")
        if quiet:
            ui.dim(f"  {quiet} file(s) unchanged")
    if add_symbol is not None:
        state = "new" if add_symbol.original is None else "changed"
        ui.step(f"  [dim]{state}[/]  {ui.path(rel_root(root, add_symbol.path))}  [dim]adds {ui.esc(PLACEHOLDER)}[/]")


def _showcase_json(
    root: Path, shows: list[Showcase], add_symbol: bool, dry_run: bool, written: int, failed: int
) -> None:
    out = {
        "tool": TOOL,
        "version": __version__,
        "command": "showcase",
        "dry_run": dry_run,
        "root": str(root),
        "symbol_library_changes": add_symbol is not None,
        "written_files": written,
        "failed_files": failed,
        "catalogs": [
            {
                "catalog": s.catalog,
                "folder": str(s.folder),
                "catalog_version": s.version,
                "catalog_date": s.date,
                "counts": s.counts,
                "sheets": [{"name": sheet.name, "file": sheet.file, "rows": len(sheet.items)} for sheet in s.sheets],
                "findings": [f.as_dict() for f in s.findings],
                "files": [{"path": str(op.path), "state": op.state, "done": op.done} for op in s.files],
            }
            for s in shows
        ],
    }
    typer.echo(json.dumps(out, indent=2))


def _showcase_perform(op: FileOp, *, backup: bool) -> Path | None:
    """Write or remove one planned file; a README keeps a ``.bak``, a generated file does not (git has it)."""
    try:
        if op.state == "remove":
            op.path.unlink()
            return None
        assert op.text is not None
        if op.original is not None:
            _unchanged(op.path, op.original)
            if op.path.name == "README.md":
                return write_back(op.path, op.text, backup=backup)
        op.path.parent.mkdir(parents=True, exist_ok=True)
        with op.path.open("w", encoding="utf-8", newline="") as f:
            f.write(op.text)
    except OSError as exc:
        raise BacError(f"Cannot write {op.path}", exc.strerror or str(exc)) from exc
    return None


def _showcase_write(
    root: Path, library: Library, shows: list[Showcase], symbols: SymbolWrite | None, *, backup: bool, as_json: bool
) -> tuple[int, int]:
    """The symbol library first (the projects name the placeholder), then every project. Returns (written, failed)."""
    written = failed = 0
    if symbols is not None:
        try:
            saved = _write_symbol(library, symbols, backup=backup)
        except BacError as exc:
            if not as_json:
                ui.fail(f"{ui.path(rel_root(root, symbols.path))}: {ui.esc(exc.message)}")
                ui.dim("nothing else was written: the projects need the placeholder symbol in the library")
            return 0, 1
        written += 1
        if not as_json:
            note = f" [dim](backup {ui.esc(saved.name)})[/]" if saved else ""
            ui.ok(f"Wrote {ui.path(rel_root(root, symbols.path))}{note}")
    for show in shows:
        for op in show.pending:
            try:
                saved = _showcase_perform(op, backup=backup)
            except BacError as exc:
                failed += 1
                if not as_json:
                    ui.fail(f"{ui.path(rel_root(root, op.path))}: {ui.esc(exc.message)}")
                continue
            written += 1
            op.done = True
            if not as_json:
                note = f" [dim](backup {ui.esc(saved.name)})[/]" if saved else ""
                verb = "Removed" if op.state == "remove" else "Wrote"
                ui.ok(f"{verb} {ui.path(rel_root(root, op.path))}{note}")
    return written, failed


def _write_symbol(library: Library, symbols: SymbolWrite, *, backup: bool) -> Path | None:
    """The placeholder into the packed library (``.bak`` kept), or its own new file in the ``.kicad_symdir``."""
    _check_lock(library.symbol_file)
    if symbols.original is not None:
        _unchanged(symbols.path, symbols.original)
        return write_back(symbols.path, symbols.text, backup=backup)
    try:
        with symbols.path.open("x", encoding="utf-8", newline="") as f:
            f.write(symbols.text)
    except FileExistsError:
        raise BacError(f"{symbols.path.name} exists already; run again.") from None
    except OSError as exc:
        raise BacError(f"Cannot write {symbols.path}", exc.strerror or str(exc)) from exc
    return None


# ---------------------------------------------------------------------------
# The library split
# ---------------------------------------------------------------------------


def _split_show(plan: SplitPlan, cli_path: str | None) -> None:
    root = plan.root
    ui.step(f"  {ui.path(rel_root(root, plan.packed))} → {ui.path(plan.target.name)}  [dim]{plan.symbols} symbols[/]")
    ui.rule(f"tables ({len(plan.tables)})")
    if not plan.tables:
        ui.warn(f"no sym-lib-table names {plan.packed.name}; the run would stop here")
    for edit in plan.tables:
        where = ui.path(edit.path) if edit.is_global else ui.path(rel_root(root, edit.path))
        names = ", ".join(edit.nicknames)
        note = " (KiCad's global table)" if edit.is_global else ""
        ui.step(f"  {where}  [dim]{ui.esc(names)}{note}[/]")
    if not any(e.is_global for e in plan.tables):
        if plan.global_searched:
            ui.dim("KiCad's global table names no packed library here (looked in " + ", ".join(
                str(p) for p in plan.global_searched) + ")")  # fmt: skip
        else:
            ui.dim("KiCad's global table left alone (--no-global-table)")
    for table, nickname, uri in plan.unresolved:
        ui.warn(f"{rel_root(root, table)}: {nickname} → {uri} uses another variable; not rewritten")
    if plan.mentions:
        ui.rule(f"files that name {plan.packed.name} ({len(plan.mentions)})")
        for path in plan.mentions:
            ui.step(f"  {ui.path(rel_root(root, path))}  [dim]to check by hand[/]")
    if cli_path is None:
        ui.warn("kicad-cli not found; pass --kicad-cli PATH")
    else:
        ui.dim(" ".join(f"'{a}'" if " " in a else a for a in split_command(cli_path, plan)))


def _split_summary(plan: SplitPlan, *, dry_run: bool) -> None:
    rows: list[tuple[str, int | str]] = [
        ("Symbols", plan.symbols),
        ("Tables to rewrite" if dry_run else "Tables rewritten", len(plan.tables)),
        ("Files that name the library", len(plan.mentions)),
    ]
    if plan.unresolved:
        rows.append(("Entries not rewritten", len(plan.unresolved)))
    ui.summary(rows, dry_run=dry_run)


def _split_json(
    plan: SplitPlan, *, dry_run: bool, unchanged: bool | None, removed: bool, problems: list[str] | None = None
) -> None:
    out = {
        "tool": TOOL,
        "version": __version__,
        "command": "split-library",
        "dry_run": dry_run,
        "root": str(plan.root),
        "library": str(plan.packed),
        "target": str(plan.target),
        "symbols": plan.symbols,
        "tables": [{"path": str(e.path), "nicknames": e.nicknames, "global": e.is_global} for e in plan.tables],
        "not_rewritten": [{"table": str(t), "nickname": n, "uri": u} for t, n, u in plan.unresolved],
        "mentions": [str(p) for p in plan.mentions],
        "audit_unchanged": unchanged,
        "removed": removed,
        "problems": problems or [],
    }
    typer.echo(json.dumps(out, indent=2))


def _split_tables(plan: SplitPlan, written: list[TableEdit], *, backup: bool, as_json: bool) -> None:
    """Every table in turn; ``written`` collects each one touched, the one a write fails on included."""
    for edit in plan.tables:
        try:
            _unchanged(edit.path, edit.original)
        except BacError as exc:
            raise BacError(f"{edit.path}: {exc.message}") from None
        written.append(edit)  # before the write: a failed write may have truncated it
        try:
            write_back(edit.path, edit.text, backup=backup)
        except BacError as exc:
            raise BacError(f"{edit.path}: {exc.message}") from None
        if not as_json:
            shown = edit.path if edit.is_global else rel_root(plan.root, edit.path)
            ui.ok(f"Wrote {ui.path(shown)}")


def _restore_tables(written: list[TableEdit], *, as_json: bool) -> list[str]:
    """The tables back as they were read; returns a line per table that could not be restored."""
    lost: list[str] = []
    for edit in written:
        try:
            write_back(edit.path, edit.original, backup=False)
        except BacError as exc:
            line = f"{edit.path} not restored ({exc.message}); its .bak or git has it"
            lost.append(line)
            if as_json:
                typer.echo(line, err=True)
            else:
                ui.fail(ui.esc(line))
    return lost


def _restored(lost: list[str]) -> str:
    return "the tables are restored" if not lost else "the other tables are restored"


def _leftover(root: Path, library: Path, packed: Path, *, global_path: Path | None, search_global: bool) -> None:
    """The packed file and its folder side by side: a split stopped before or after the tables changed."""
    folder = rel_root(root, packed.with_suffix(SYMDIR_SUFFIX))
    plan = plan_split(root, library, packed, global_path=global_path, search_global=search_global)
    if plan.tables:
        raise UsageError(
            f"{folder} exists next to {packed.name}, and the tables still name the file.",
            f"Move {folder} away and run again.",
        )
    raise UsageError(
        f"{folder} exists next to {packed.name}, and no table names the file any more: the split is done.",
        f"Remove {rel_root(root, packed)} by hand, or restore it from git if a branch needs it.",
    )


# ---------------------------------------------------------------------------
# The library audit
# ---------------------------------------------------------------------------


def _audit_run(
    paths: list[Path],
    settings: Settings,
    command: str,
    *,
    diff: bool,
    as_json: bool,
    exclude: list[str] | None,
    dry_run: bool = False,
    yes: bool = False,
    backup: bool = True,
) -> None:
    if len(paths) != 1 or not Path(paths[0]).expanduser().is_dir():
        raise UsageError(
            "--audit takes one directory: the repository root.", "Example: check ~/bac/bac-hardware --audit"
        )
    if diff:
        raise UsageError("--audit has no diff; its report lists what it found.")
    if exclude:
        raise UsageError("--audit reads the whole repository; --exclude does not apply.")
    root = Path(paths[0]).expanduser()
    _opening(as_json, f"Auditing the library under {root}.")
    with ui.spinner("Reading the library, the boards and the catalogs…") if not as_json else _quiet():
        repo = load_repository(root, Path(settings.audit_library), [Path(c) for c in settings.audit_catalogs])
        report = audit(repo)
    renames, symbol_edits = plan_renames(repo, report) if command == "apply" else ([], [])
    if as_json:
        _audit_json(repo, report, command, renames, symbol_edits, dry_run)
    else:
        _audit_show(repo, report)
    if command == "check":
        if not as_json:
            _audit_summary(repo, report, [], [], command)
        if report.total:
            raise typer.Exit(1)
        return
    written = _audit_write(repo, renames, symbol_edits, dry_run=dry_run, yes=yes, backup=backup, as_json=as_json)
    if not as_json:
        _audit_summary(repo, report, renames, symbol_edits, command, written=written, dry_run=dry_run)
    if not dry_run and written < len(renames) + len(symbol_edits):
        raise typer.Exit(1)


class _quiet:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: object) -> None:
        return None


def _audit_show(repo: Repository, report: Report) -> None:
    c = report.counts
    ui.dim(
        f"{c['symbols']} symbols ({c['symbols #unused']} #unused), {c['footprints']} footprints "
        f"({c['footprints #unused']} #unused), {c['models']} models; {c['boards']} boards, {c['sheets']} sheets, "
        f"{c['design blocks']} design blocks, {c['catalog files']} catalog files"
    )
    for name, items in report.sections():
        if not items:
            continue
        ui.rule(f"{name} ({len(items)})")
        for f in items:
            where = f"  [dim]{ui.esc(f.where)}[/]" if f.where else ""
            ui.step(f"  [dim]{ui.esc(f.kind)}[/]  {ui.path(f.subject)}  {ui.esc(f.detail)}{where}")


def _audit_json(
    repo: Repository, report: Report, command: str, renames: list[Rename], symbol_edits: list[SymbolEdit], dry_run: bool
) -> None:
    out = {
        "tool": TOOL,
        "version": __version__,
        "command": command,
        "audit": True,
        "dry_run": dry_run,
        "root": str(repo.root),
        "library": str(repo.library),
        "counts": report.counts,
        "findings": {name.replace(" ", "_"): [f.as_dict() for f in items] for name, items in report.sections()},
        "renames": [{"from": str(r.path), "to": str(r.new_path), "reason": r.reason} for r in renames],
        "symbol_library_changes": bool(symbol_edits),
        "symbol_files": [str(e.path) for e in symbol_edits],
    }
    typer.echo(json.dumps(out, indent=2))


def _audit_summary(
    repo: Repository,
    report: Report,
    renames: list[Rename],
    symbol_edits: list[SymbolEdit],
    command: str,
    *,
    written: int = 0,
    dry_run: bool = False,
) -> None:
    rows: list[tuple[str, int | str]] = [(name[0].upper() + name[1:], len(items)) for name, items in report.sections()]
    if command == "apply":
        rows.append(("Files to rename or edit", len(renames) + len(symbol_edits)))
        if not dry_run:
            rows.append(("Files written", written))
    ui.summary(rows, dry_run=dry_run)


def _lock_for(path: Path) -> Path:
    return path.with_name("~" + path.name + ".lck")


def _audit_write(
    repo: Repository,
    renames: list[Rename],
    symbol_edits: list[SymbolEdit],
    *,
    dry_run: bool,
    yes: bool,
    backup: bool,
    as_json: bool,
) -> int:
    """Show the plan, confirm once, move and edit. Returns how many files were written or moved."""
    pending = len(renames) + len(symbol_edits)
    if not pending:
        if not as_json:
            ui.dim("nothing to rename")
        return 0
    if not as_json:
        ui.rule(f"apply ({pending})")
        for r in renames:
            arrow = f" → {ui.path(r.new_path.name)}" if r.new_path != r.path else " (edited in place)"
            ui.step(f"  {ui.path(r.path.name)}{arrow}  [dim]{ui.esc(r.reason)}[/]")
        for edit in symbol_edits:
            ui.step(f"  {ui.path(edit.path.name)} (edited in place)  [dim]#unused symbols follow[/]")
    if dry_run:
        return 0
    _preflight(repo, renames, symbol_edits)  # every file checked before the first one moves
    if not as_json:
        confirm(f"Rename or edit {pending} file(s)?", yes=yes)
    elif not yes:
        raise UsageError("--json writes only with --yes; there is no prompt in a report.")
    done = 0
    for r in renames:
        try:
            _perform(r, backup=backup)
        except BacError as exc:
            if not as_json:
                ui.fail(f"{ui.path(rel(repo, r.path))}: {ui.esc(exc.message)}")
            continue
        done += 1
        if not as_json:
            ui.ok(f"{'Moved' if r.new_path != r.path else 'Wrote'} {ui.path(rel(repo, r.new_path))}")
    for edit in symbol_edits:
        try:
            _check_symbol_lock(repo, edit.path)
            _unchanged(edit.path, edit.original)
            saved = write_back(edit.path, edit.text, backup=backup)
            done += 1
            if not as_json:
                note = f" [dim](backup {ui.esc(saved.name)})[/]" if saved else ""
                ui.ok(f"Wrote {ui.path(rel(repo, edit.path))}{note}")
        except BacError as exc:
            if not as_json:
                ui.fail(f"{ui.path(rel(repo, edit.path))}: {ui.esc(exc.message)}")
    return done


def _check_symbol_lock(repo: Repository, path: Path) -> None:
    """KiCad's lock on a symbol file, and on its .kicad_symdir when the library is split."""
    _check_lock(path)
    if repo.symbol_file is not None and repo.symbol_file != path:
        _check_lock(repo.symbol_file)


def _preflight(repo: Repository, renames: list[Rename], symbol_edits: list[SymbolEdit]) -> None:
    """Refuse the whole batch when a target exists, a file is locked or a file changed since it was read."""
    for edit in symbol_edits:
        _check_symbol_lock(repo, edit.path)
        _unchanged(edit.path, edit.original)
    for r in renames:
        _check_lock(r.path)
        if r.new_path != r.path and r.new_path.exists():
            raise BacError(f"{rel(repo, r.new_path)} exists already; nothing was renamed.")
        if r.original is not None:
            _unchanged(r.path, r.original)


def _unchanged(path: Path, original: str) -> None:
    with path.open(encoding="utf-8", newline="") as f:
        if f.read() != original:
            raise BacError(f"{path.name} changed after it was planned; run again.")


def _check_lock(path: Path) -> None:
    lock = _lock_for(path)
    if lock.exists():
        raise BacError(f"KiCad has {path.name} open ({lock.name} exists); close it first.")


def _perform(r: Rename, *, backup: bool) -> None:
    """One rename: the edited text to the new name, the old file kept as ``.bak``; a model is moved as it is."""
    _check_lock(r.path)
    if r.new_path.exists() and r.new_path != r.path:
        raise BacError(f"{r.new_path.name} exists already.")
    try:
        if r.text is None:
            os.replace(r.path, r.new_path)
            return
        assert r.original is not None
        _unchanged(r.path, r.original)
        if r.new_path == r.path:
            write_back(r.path, r.text, backup=backup)
            return
        with r.new_path.open("w", encoding="utf-8", newline="") as f:
            f.write(r.text)
        if backup:
            shutil.move(r.path, r.path.with_name(r.path.name + ".bak"))
        else:
            r.path.unlink()
    except OSError as exc:
        raise BacError(f"Cannot write {r.new_path}", exc.strerror or str(exc)) from exc


__all__ = ["app", "main"]
