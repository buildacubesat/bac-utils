# SPDX-License-Identifier: MIT
"""bac-kicad-generate-artifacts – the release bundle of a KiCad project from one command.

For every project folder given (the one holding the ``.kicad_pro``), the tool
writes into the board's ``releases/<vXrY>/artifacts/`` (``<root>/<prefix>-<subsystem>-<name>-<vXrY>/``
with ``--out-dir`` or ``root`` in the config) and runs
the stages in order: an optional QR code on a copy of the board, the 3D
render, the schematic PDF, the pinout plot, the CSV BOM, the optional
interactive BOM, the optional frozen project, Gerbers, drills, the centroid
file, the STEP model, the manufacturing ZIP with Gerbers, drills and
centroid renamed to the ``<prefix>-<subsystem>-<name>-<vXrY>-<layer>`` scheme,
the optional KiKit panel with its own fabrication set, and the optional draft
of the release summary.

A folder without a schematic is a panel: the schematic-derived stages are
skipped, ``User.Comments`` (V-cut lines) joins the Gerber layers, and the
zone fills are exported exactly as the panelizer saved them.

Exit codes: 0 every project done, 1 at least one project or stage failed or
the config file is invalid, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import os
import platform
import shlex
import shutil
import subprocess
import time
import traceback
from dataclasses import dataclass, field, replace
from pathlib import Path

from bac_common import cli as bac_cli
from bac_common import config as bac_config
from bac_common import ui
from bac_common.catalog import GRADES, Catalog, load_catalog
from bac_common.errors import BacError, ConfigError, UsageError

from . import TOOL_NAME, __version__
from .checkout import LIB_VAR, catalog_dirs, library_env
from .config import BOM_SCHEMES, Settings, config_template, find_ibom_script, load_settings
from .panel import AUTO
from .project import discover, is_vr_tag, make_plan
from .render import ENGINES, check_mask
from .runner import Runner, Tools, find_tools
from .stages import STAGE_NAMES, Context, Stage, legacy_fields, panel_stages, select_stages

DESCRIPTION = "Generate the release artifacts of a KiCad project, from render to ZIP."


def main() -> None:
    bac_cli.run(_main)


def build_parser():
    p = bac_cli.make_parser(
        TOOL_NAME,
        __version__,
        DESCRIPTION,
        examples=[
            f"{TOOL_NAME} ~/bac-hardware/inhibit/deployment-switch/kicad10",
            f"{TOOL_NAME} --ibom --qr '${{COMMENT4}}' dsw/kicad10",
            f"{TOOL_NAME} --freeze flight --only freeze eps/kicad10",
            f"{TOOL_NAME} --panel auto --release-summary eps/kicad10",
        ],
        env_file=False,
    )
    p.usage = f"{TOOL_NAME} [options] KICAD_DIR [KICAD_DIR ...]"
    p._option_string_actions["--config"].help = "TOML config (default: ~/.config/bac/<tool>.toml)"  # noqa: SLF001
    p.add_argument("kicad_dirs", nargs="*", metavar="KICAD_DIR", help="KiCad project folders, processed in turn")
    p.add_argument(
        "--out-dir", metavar="DIR", help="output root (default: root in config, else releases/<vXrY>/artifacts)"
    )
    p.add_argument("--desktop", dest="out_dir", metavar="DIR", help=argparse.SUPPRESS)  # the name before 0.11
    p.add_argument("--only", metavar="STAGES", help="run only these stages, comma-separated")
    p.add_argument("--skip", metavar="STAGES", help="skip these stages")
    p.add_argument("--ibom", action="store_true", help="also build the interactive HTML BOM (plugin from --init)")
    p.add_argument("--qr", metavar="TEXT", help="replace QR_MARKER text boxes with a QR code of TEXT")
    p.add_argument("--render", metavar="ENGINE", choices=ENGINES, help="bac (default, with scale gizmo) or kicad")
    p.add_argument("--mask-color", metavar="COLOR", help="bac render's mask: default, board, a name or #RRGGBB")
    p.add_argument("--bom-scheme", metavar="SCHEME", choices=BOM_SCHEMES, help="thin (default) or legacy; see [bom]")
    p.add_argument("--freeze", metavar="BUILD", choices=GRADES, help="also write <project>-frozen-BUILD (dev|flight)")
    p.add_argument("--panel", metavar="PRESET", help="also make a KiKit panel: a preset file, or auto to find it")
    p.add_argument("--release-summary", action="store_true", help="also draft releases/<vXrY>.md, if there is none")
    p.add_argument("--tag", metavar="vXrY", help="revision tag to use instead of the board's title block")
    p.add_argument("--patch", metavar="N", type=int, help="patch revision on the tag (v1r2 → v1r2.N)")
    p.add_argument("--open", action="store_true", help="open the output folder and GerbView when done")
    return p


def parse_stage_list(value: str | None) -> set[str]:
    if not value:
        return set()
    names = {s.strip() for s in value.split(",") if s.strip()}
    unknown = sorted(names - set(STAGE_NAMES))
    if unknown:
        raise UsageError(f"Unknown stage: {', '.join(unknown)}.", "Stages: " + ", ".join(STAGE_NAMES))
    return names


def do_init(config_path: str | None) -> int:
    path = Path(config_path).expanduser() if config_path else bac_config.default_config_path(TOOL_NAME)
    script = find_ibom_script()
    if bac_config.write_config(path, config_template(script)):
        ui.ok(f"Wrote {ui.path(path)}")
    else:
        ui.dim(f"{ui.path(path)} exists – left as it is")
    if script:
        ui.step(f"iBOM plugin: {ui.path(script)}")
    else:
        ui.step(ui.esc("iBOM plugin: not found – set script in [ibom] once InteractiveHtmlBom is installed"))
    ui.step(ui.esc("Set author and organization in [metadata]; they go into the STEP file header."))
    return 0


@dataclass(frozen=True)
class Run:
    """What one invocation decided once, shared by every project it processes."""

    settings: Settings
    tools: Tools
    runner: Runner
    root: Path | None  # None: each board's releases/<vXrY>/artifacts
    only: set[str]
    skip: set[str]
    qr_text: str
    ibom: bool
    scheme: str
    freeze: str
    render: str
    mask: str
    patch: int | None
    tag: str
    panel: str  # a preset file, "auto" or ""
    summary: bool
    open: bool
    dry_run: bool
    debug: bool
    catalog_dirs: tuple[Path | None, ...] = (None, None, None)  # as configured; relative ones per board
    catalogs: dict[tuple[Path | None, ...], Catalog] = field(default_factory=dict)  # read once per folder set


def git_tracks(folder: Path) -> bool:
    """True when ``folder`` sits in a git checkout that does not ignore it. No git, no checkout: False."""
    git = shutil.which("git")
    if git is None:
        return False
    try:
        done = subprocess.run(  # noqa: S603 – a fixed argument list
            [git, "-C", str(folder), "check-ignore", "-q", "."],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 1  # 0 ignored, 1 not ignored, 128 not a checkout


def open_outputs(out_dir: Path, zip_path: Path | None) -> None:
    """Best effort: the output folder in the file manager and the ZIP in GerbView."""
    try:
        system = platform.system().lower()
        if system == "darwin":
            opener = shutil.which("open")
        elif system == "windows":
            os.startfile(str(out_dir))  # type: ignore[attr-defined]  # noqa: S606
            opener = None
        else:
            opener = shutil.which("xdg-open")
        if opener:
            subprocess.Popen([opener, str(out_dir)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        gerbview = shutil.which("gerbview")
        if gerbview and zip_path and zip_path.is_file():
            subprocess.Popen([gerbview, str(zip_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        ui.warn(f"Could not open the output: {ui.esc(str(exc))}")


def _relative_catalogs(run: Run) -> bool:
    return any(d is not None and not d.expanduser().is_absolute() for d in run.catalog_dirs)


def _board_catalog(run: Run, kicad_dir: Path) -> tuple[Catalog | None, list[str]]:
    """The catalogs this board resolves against (``None``: none configured) and notes on where they lie."""
    if all(d is None for d in run.catalog_dirs):
        return None, []
    dirs, notes = catalog_dirs(run.catalog_dirs, kicad_dir)
    key = run.catalog_dirs if run.catalog_dirs in run.catalogs else dirs
    if key not in run.catalogs:
        run.catalogs[key] = load_catalog(*dirs)
    catalog = run.catalogs[key]
    return (None if catalog.empty else catalog), notes


def process(kicad_dir: Path, run: Run) -> bool:
    """One project folder; returns True when every stage succeeded."""
    settings, runner, debug = run.settings, run.runner, run.debug
    ui.rule(kicad_dir.parent.name if kicad_dir.name.startswith("kicad") else kicad_dir.name)
    try:
        project = discover(kicad_dir)
        plan = make_plan(
            project,
            run.root,
            prefix=settings.prefix,
            hardware_root=settings.hardware_root,
            patch=run.patch,
            tag=run.tag,
        )
        uses_catalog = project.sch_file is not None and bool(
            {"bom", "freeze"}
            & {s.name for s in select_stages(run.only, run.skip, ibom=run.ibom, qr=False, freeze=bool(run.freeze))}
        )
        catalog, catalog_notes = _board_catalog(run, kicad_dir) if uses_catalog else (None, [])
        if run.freeze and catalog_notes:
            raise ConfigError(
                catalog_notes[0] + "; a release takes its catalogs from the board's own checkout.",
                "Set the [catalog] folders relative: resources/catalog/passives, …/ics, …/other.",
            )
    except (OSError, UnicodeDecodeError) as exc:
        ui.fail(f"{ui.path(kicad_dir)}: cannot read the catalogs – {ui.esc(str(exc))}")
        return False
    except BacError as exc:
        ui.fail(f"{ui.path(kicad_dir)}: {ui.esc(exc.message)}" + (f" – {ui.esc(exc.detail)}" if exc.detail else ""))
        return False
    runner.env = library_env(kicad_dir)

    rows = [
        ("Board", project.pcb_file.name),
        ("Title", project.pcb_title.title or "–"),
        ("Revision", f"{project.pcb_title.rev or '–'} → {plan.tag}" + (" (--tag)" if run.tag else "")),
        ("Schematic", project.sch_file.name if project.sch_file else "none – panel"),
        ("Output", str(plan.out_dir)),
    ]
    if runner.env:
        rows.append(("Library", runner.env[LIB_VAR]))
    if catalog is not None and _relative_catalogs(run):
        rows.append(("Catalog", catalog.counts()))
    ui.fields(rows)
    if project.sch_file and project.sch_tag != project.pcb_tag:
        ui.dim(
            ui.esc(
                f"{project.sch_file.name} says {project.sch_tag}, {project.pcb_file.name} {project.pcb_tag} – "
                f"every artifact takes {plan.tag}"
            )
        )
    if not is_vr_tag(plan.tag):
        ui.warn(ui.esc(f"The board's title block gives no vXrY tag ({plan.tag}); correct it, or pass --tag."))
    for note in catalog_notes:
        ui.warn(ui.esc(note + "."))
    if project.panel:
        ui.warn("No schematic – a panel: schematic, pinout, BOM and iBOM are skipped, User.Comments joins the Gerbers.")
    elif run.scheme == "thin" and legacy_fields(plan):
        ui.warn("The sheets carry the legacy rating fields (C Class, R Rated Power); --bom-scheme legacy fits them.")

    stages = select_stages(
        run.only,
        run.skip,
        ibom=run.ibom,
        qr=bool(run.qr_text),
        freeze=bool(run.freeze),
        panel=bool(run.panel),
        summary=run.summary,
    )
    if not stages:
        ui.warn("No stages selected.")
        return True
    ctx = Context(
        runner,
        run.tools,
        settings,
        plan,
        ibom=run.ibom,
        qr_text=run.qr_text,
        open=run.open,
        debug=debug,
        catalog=catalog,
        scheme=run.scheme,
        freeze=run.freeze,
        render=run.render,
        mask=run.mask,
        panel=run.panel,
        spinner=ui.spinner,
    )
    if not run.dry_run:
        plan.out_dir.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(plan.work_dir, ignore_errors=True)  # a copy a --debug run kept must not feed this run
        if run.root is None and git_tracks(plan.out_dir):
            ui.warn(ui.esc(f"{plan.out_dir} is not ignored by git; add **/releases/*/ to the repository's .gitignore."))
    ok = _run_stages(stages, ctx, run)
    if run.open and not run.dry_run:
        zips = sorted(plan.out_dir.glob(f"{plan.base}-*.zip"))
        open_outputs(plan.out_dir, zips[-1] if zips else None)
    return ok


def _run_panel(board: Context, run: Run) -> bool:
    """The fabrication set of the panel the panel stage wrote, into ``panelized-<N>x<M>/`` below the board's."""
    assert board.panel_dir is not None
    stages = panel_stages(run.only, run.skip)
    folder = board.plan.out_dir / f"panelized-{board.facts.panel}"
    if run.dry_run:  # there is no panel to read yet
        ui.step(f"· Panel artifacts → {ui.path(folder.name)}/ ({', '.join(s.name for s in stages)})")
        return True
    try:
        plan = replace(board.plan, project=discover(board.panel_dir), out_dir=folder)  # the board's own names
        folder.mkdir(parents=True, exist_ok=True)
    except (OSError, BacError) as exc:
        ui.fail(f"Panel artifacts: {ui.esc(str(exc))}")
        return False
    ctx = Context(
        board.run,
        board.tools,
        board.settings,
        plan,
        open=board.open,
        debug=board.debug,
        render=board.render,
        mask=board.mask,
        spinner=board.spinner,
    )
    return _run_stages(stages, ctx, run, label="Panel ")


def _run_stages(stages: list[Stage], ctx: Context, run: Run, label: str = "") -> bool:
    """Run ``stages`` with one line each; returns True when every one succeeded. Removes the work folder."""
    plan, runner, debug, ok = ctx.plan, ctx.run, run.debug, True
    try:
        for stage in stages:
            name = label + (stage.label.lower() if label and stage.label.istitle() else stage.label)
            if stage.needs_schematic and plan.project.panel:
                ui.dim(f"· {name} – skipped (panel)")
                continue
            shown = ui.path(stage.output(plan))
            seen = len(runner.commands)
            t0 = time.perf_counter()
            ctx.shown = None
            ctx.warnings.clear()
            try:
                note = stage.run(ctx)
            except KeyboardInterrupt:
                raise
            except BacError as exc:
                ui.fail(f"{name} → {shown}: {ui.esc(exc.message)}" + (f" – {ui.esc(exc.detail)}" if exc.detail else ""))
                ctx.failed.add(stage.name)
                ok = False
            except Exception as exc:  # noqa: BLE001 – one stage must not end the run
                ui.fail(f"{name} → {shown}: {ui.esc(f'{type(exc).__name__}: {exc}')}")
                if debug:
                    ui.err_console.print(traceback.format_exc(), highlight=False, markup=False)
                ctx.failed.add(stage.name)
                ok = False
            else:
                target = ui.path(ctx.shown) if ctx.shown else shown
                if run.dry_run:
                    ui.step(f"· {name} → {target}" + (f" ({ui.esc(note)})" if note else ""))
                else:
                    detail = ", ".join(x for x in (note, f"{time.perf_counter() - t0:.1f} s") if x)
                    ui.ok(f"{name} → {target} ({ui.esc(detail)})")
            for text in ctx.warnings:
                ui.warn(ui.esc(text))
            if debug:
                for cmd in runner.commands[seen:]:
                    ui.dim("$ " + ui.esc(shlex.join(cmd)))
            if stage.name == "panel" and ctx.panel_dir is not None:
                if not _run_panel(ctx, run):
                    ctx.failed.add(stage.name)
                    ok = False
    finally:
        if not debug and not run.dry_run and plan.work_dir.exists():
            shutil.rmtree(plan.work_dir, ignore_errors=True)
    return ok


def _main(argv: list[str], debug: bool) -> int:
    args = build_parser().parse_args(argv)
    if args.init:
        return do_init(args.config)
    if not args.kicad_dirs:
        raise UsageError("Give at least one KiCad project folder.", f"See `{TOOL_NAME} --help`.")
    only, skip = parse_stage_list(args.only), parse_stage_list(args.skip)
    if "freeze" in only and not args.freeze:
        raise UsageError("--only freeze needs the build.", "Pass --freeze dev or --freeze flight.")
    if args.tag and args.patch is not None:
        raise UsageError("--tag and --patch exclude each other.", "Write the patch into the tag: --tag v1r2.1.")
    if args.tag and not is_vr_tag(args.tag):
        raise UsageError(f"--tag {args.tag} is not a revision tag.", "It reads vXrY, for example v1r2 or v2r2.1.")
    panel = args.panel or ""
    if panel and panel != AUTO:
        preset = Path(panel).expanduser().resolve()
        if not preset.is_file():
            raise UsageError(f"--panel {panel}: no such file.", "Give a KiKit preset, or auto to find it.")
        panel = str(preset)
    settings = load_settings(args.config)
    try:
        mask = check_mask(args.mask_color) if args.mask_color is not None else settings.render_mask
    except ValueError as exc:
        raise UsageError(f"--mask-color: {exc}.") from exc
    scheme = args.bom_scheme or settings.bom_scheme
    dirs: tuple[Path | None, ...] = (settings.catalog_passives, settings.catalog_ics, settings.catalog_other)
    catalogs: dict[tuple[Path | None, ...], Catalog] = {}
    if scheme == "legacy":
        dirs = (None, None, None)  # a legacy project carries its parts; the catalogs are not read
        if args.freeze:
            raise UsageError("A legacy-scheme project cannot be frozen.", "Its symbols carry their parts already.")
    elif args.freeze and all(d is None for d in dirs):
        raise UsageError("--freeze needs the part catalogs.", "Set passives, ics and other in [catalog].")
    elif not any(d is not None and not d.is_absolute() for d in dirs):
        catalogs[dirs] = load_catalog(*dirs)  # absolute folders: read once, before the first board
    # Absolute: the iBOM plugin resolves a relative --dest-dir against the board's folder, not the cwd.
    chosen = Path(args.out_dir).expanduser() if args.out_dir else settings.output_root
    root = chosen.resolve() if chosen else None  # None: each board's release folder
    run = Run(
        settings=settings,
        catalog_dirs=dirs,
        catalogs=catalogs,
        tools=find_tools(),
        runner=Runner(dry_run=args.dry_run, timeout=settings.timeout),
        root=root,
        only=only,
        skip=skip,
        qr_text=args.qr if args.qr is not None else settings.qr_text,
        ibom=args.ibom,
        scheme=scheme,
        freeze=args.freeze or "",
        render=args.render or settings.render_engine,
        mask=mask,
        patch=args.patch,
        tag=args.tag or "",
        panel=panel,
        summary=args.release_summary,
        open=args.open,
        dry_run=args.dry_run,
        debug=debug,
    )

    ui.opening(TOOL_NAME, __version__, DESCRIPTION)
    if settings.source:
        ui.dim(f"config {ui.path(settings.source)}")
    for note in settings.deprecations:
        ui.warn(ui.esc(f"Config: {note}."))
    if run.freeze and ("freeze" in skip or (only and "freeze" not in only)):
        ui.warn(f"--freeze {run.freeze} given, but the freeze stage is not in this run's stages.")
    if run.panel and ("panel" in skip or (only and "panel" not in only)):
        ui.warn("--panel given, but the panel stage is not in this run's stages.")
    if run.render == "kicad":
        ui.dim(
            "render kicad – kicad-cli's own render, no scale gizmo"
            + (", --mask-color unused" if args.mask_color else "")
        )
    if scheme == "legacy":
        ui.dim("bom scheme legacy – the symbols' own fields, no catalog resolution")
    elif _relative_catalogs(run):
        ui.dim("catalog from each board's checkout")
    elif catalogs and not catalogs[dirs].empty:
        ui.dim(f"catalog {catalogs[dirs].counts()}")
    if root is None:
        ui.dim("output into each board's releases/<vXrY>/artifacts")
    elif not args.dry_run:
        root.mkdir(parents=True, exist_ok=True)
    done = failed = 0
    for d in args.kicad_dirs:
        if process(Path(d).expanduser().resolve(), run):
            done += 1
        else:
            failed += 1
    ui.summary(
        [("Projects", done + failed), ("Planned" if args.dry_run else "Done", done), ("Failed", failed)],
        dry_run=args.dry_run,
    )
    return 1 if failed else 0
