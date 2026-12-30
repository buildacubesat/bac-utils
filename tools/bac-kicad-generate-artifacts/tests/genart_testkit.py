# SPDX-License-Identifier: MIT
"""A kicad-cli stand-in for the tests: records every command and writes the files the stage expects."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
from bac_cad_preview.gltf import write_glb
from bac_kicad_generate_artifacts.runner import Runner, Tools
from PIL import Image

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CATALOG = Path(__file__).resolve().parents[1] / "examples" / "catalog"
SYNTH = FIXTURES / "eps" / "bac-synth-v2" / "kicad10"
PANEL = FIXTURES / "eps" / "bac-synth-panel-v1" / "kicad10"
DSW = FIXTURES / "deployment-switch" / "kicad10"

TOOLS = Tools(kicad_cli="/usr/bin/kicad-cli", svg_raster="/usr/bin/rsvg-convert")

# What the resolution export of a small schematic looks like (grouped, kicad-cli's "R1, R2" references).
RESOLVE_SAMPLE = """Reference,Qty,Value,Footprint,MPN,DNP,Build,Qty per footprint
"R1, R2",2,4k7,Resistor_SMD:R_0603_1608Metric,,,,
R3,1,0R,Resistor_SMD:R_0603_1608Metric,,,,
R4,1,1k,Resistor_SMD:R_0603_1608Metric,,,,
C1,1,0.1u,Capacitor_SMD:C_0402_1005Metric,,,,
C2,1,10u,Capacitor_SMD:C_0805_2012Metric,,,,
C3,1,10u,Capacitor_SMD:C_0805_2012Metric,,DNP,,
U1,1,TCAN334G,Package_TO_SOT_SMD:SOT-23-8,TCAN334GDCNR,,,
U2,1,ESD751,Diode_SMD:D_SOD-523,ESD751DYAR,,,
U3,1,RV-3032-C7,bac:SON-8,RV-3032-C7-32.768KHZ-2.5PPM-TA-QA,,,
U4,1,STM32F405RGT7,Package_QFP:LQFP-64_10x10mm_P0.5mm,STM32F405RGT7,,,
SW1,1,Aratas D3SH-A1R1,bac:Aratas-D3SH-A1R1,,,,
J1,1,USB-C,bac:JAE-DX07S016JA1R1500,DX07S016JA1R1500,,,
"J401, J601",2,Landing pad,bac:EPS-Module-Landing-Pad,61300811821,,dev,4
"""

STEP_SAMPLE = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('Open CASCADE Model'),'2;1');
FILE_NAME('bac-synth-v2.step','2026-10-06T10:00:00',('Pcbnew'),('Kicad'),'Open CASCADE STEP processor 7.8','KiCad to STEP converter','Unknown');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
#7 = PRODUCT('board','board','',(#8));
ENDSEC;
END-ISO-10303-21;
"""


def _arg(cmd: list[str], flag: str) -> str:
    return cmd[cmd.index(flag) + 1]


# One line per label of the plain export, the way kicad-cli quotes it; a landing pad with four sockets per footprint.
PLAIN_VALUES = {"Reference": "J401, J601", "Qty": "2", "Value": "Landing pad", "Qty per footprint": "4", "DNP": ""}


def _plain_bom(labels: str) -> str:
    names = labels.split(",")
    row = [PLAIN_VALUES.get(n, "x") for n in names]
    return ",".join(f'"{n}"' for n in names) + "\n" + ",".join(f'"{v}"' for v in row) + "\n"


def _png(path: Path, size: tuple[int, int], box: tuple[int, int, int, int]) -> None:
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img.paste((30, 120, 60, 255), box)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def _board_glb(path: Path, stem: str) -> None:
    """A 40 × 25 mm board the way kicad-cli names its parts, with one black package on it (meters, Y up)."""

    def box(extents, center=(0.0, 0.0, 0.0)):
        x, y, z = (e / 2 for e in extents)
        corners = np.array([[sx * x, sy * y, sz * z] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
        faces = [[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6]]
        faces += [[0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]]
        return corners + np.asarray(center), np.asarray(faces)

    top = 0.0008
    write_glb(
        path,
        [
            (f"{stem}_PCB", *box((0.040, 0.0016, 0.025)), (0.15, 0.17, 0.07)),
            (f"{stem}_pad", *box((0.002, 0.00004, 0.002), (0.012, top + 0.00002, 0.0)), (0.2, 0.2, 0.2)),
            (f"{stem}_silkscreen", *box((0.006, 0.00002, 0.001), (-0.010, top + 0.00001, 0.0)), (0.9, 0.9, 0.9)),
            ("SOIC-8", *box((0.005, 0.0015, 0.004), (0.0, top + 0.00075, 0.0)), (0.0, 0.0, 0.0)),
        ],
    )


class FakeRunner(Runner):
    """Writes plausible outputs for every kicad-cli subcommand; ``fail`` names subcommands that exit 1.

    Gerber files are named the way kicad-cli names them: board stem plus the
    layer's display name with dots as underscores (``…-In1_Cu GND.gbr``).
    """

    def __init__(self, *, dry_run: bool = False, fail: set[str] | None = None, pcbnew: bool = True) -> None:
        super().__init__(dry_run=dry_run)
        self.fail = fail or set()
        self.pcbnew = pcbnew
        self.netlist = "<export/>"  # what `sch export netlist` writes
        self.kikit_stderr = ""  # not empty: KiKit fails with it
        self.glb_stderr = ""  # what kicad-cli prints beside the GLB export, such as a missing 3D model
        self.display_names = {"In1.Cu": "In1.Cu GND", "In2.Cu": "In2.Cu PWR", "F.Cu MIX": "F.Cu MIX"}

    def __call__(
        self, cmd: list[str], *, cwd: Path | None = None, check: bool = True, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.commands.append(list(cmd))
        if self.dry_run:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        words = " ".join(cmd[1:4])
        if cmd[1:3] == ["-c", "import pcbnew"]:
            return subprocess.CompletedProcess(
                cmd, 0 if self.pcbnew else 1, "", "" if self.pcbnew else "ModuleNotFoundError"
            )
        for name in self.fail:
            if name in words:
                return self._fail(cmd, check)
        if Path(cmd[0]).name == "kikit":
            return self._kikit(cmd)
        if words.startswith("pcb export glb"):
            _board_glb(Path(_arg(cmd, "--output")), Path(cmd[-1]).stem)
            return subprocess.CompletedProcess(cmd, 0, "", self.glb_stderr)
        elif words.startswith("pcb render"):
            _png(Path(_arg(cmd, "--output")), (2160, 2160), (400, 700, 1700, 1400))
        elif words.startswith("pcb export svg"):
            Path(_arg(cmd, "--output")).write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        elif Path(cmd[0]).name == "rsvg-convert":
            _png(Path(_arg(cmd, "-o")), (3456, 1800), (100, 100, 3300, 1700))
        elif words.startswith("sch export pdf"):
            Path(_arg(cmd, "--output")).write_bytes(b"%PDF-1.4 fake\n")
        elif words.startswith("sch export bom"):
            out = Path(_arg(cmd, "--output"))
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(RESOLVE_SAMPLE if out.name.startswith("bom-") else _plain_bom(_arg(cmd, "--labels")))
        elif words.startswith("sch export netlist"):
            Path(_arg(cmd, "--output")).write_text(self.netlist)
        elif words.startswith("pcb export gerbers"):
            out = Path(_arg(cmd, "--output"))
            out.mkdir(parents=True, exist_ok=True)
            stem = Path(cmd[-1]).stem
            files = []
            for layer in _arg(cmd, "--layers").split(","):
                shown = self.display_names.get(layer, layer).replace(".", "_")
                files.append(f"{stem}-{shown}.gbr")
                (out / files[-1]).write_text(f"G04 {layer}*\n")
            job = {
                "Header": {"GenerationSoftware": {"Vendor": "KiCad"}},
                "FilesAttributes": [{"Path": f, "FileFunction": "Copper"} for f in files],
            }
            (out / f"{stem}-job.gbrjob").write_text(json.dumps(job, indent=2))
        elif words.startswith("pcb export drill"):
            out = Path(_arg(cmd, "--output"))
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{Path(cmd[-1]).stem}.drl").write_text("M48\n")
        elif words.startswith("pcb export pos"):
            p = Path(_arg(cmd, "--output"))
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("### Module positions\n")
        elif words.startswith("pcb export step"):
            out = Path(_arg(cmd, "--output"))
            if out.exists() and "--force" not in cmd:
                return self._fail(cmd, check, "Error: output file already exists")
            out.write_text(STEP_SAMPLE)
        elif "generate_interactive_bom" in cmd[1]:
            dest = Path(_arg(cmd, "--dest-dir"))
            dest.mkdir(parents=True, exist_ok=True)
            (dest / f"{_arg(cmd, '--name-format')}.html").write_text("<html>ibom</html>")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def _kikit(self, cmd: list[str]) -> subprocess.CompletedProcess[str]:
        """The board's copy as the panel, with the files KiKit writes beside it and the lock it leaves."""
        noise = "10:00:00: Debug: Adding duplicate image handler for 'PNG file'\n"
        if self.kikit_stderr:
            return subprocess.CompletedProcess(cmd, 1, "", noise + self.kikit_stderr)
        board, made = Path(cmd[-2]), Path(cmd[-1])
        made.write_text(board.read_text())
        for suffix in (".kicad_pro", ".kicad_dru", ".kicad_prl"):
            made.with_suffix(suffix).write_text("{}")
        (made.parent / f"~{made.stem}.kicad_pro.lck").write_text("{}")
        return subprocess.CompletedProcess(cmd, 0, "", noise)

    def _fail(
        self, cmd: list[str], check: bool, message: str = "Error: something kicad-cli says"
    ) -> subprocess.CompletedProcess[str]:
        result = subprocess.CompletedProcess(cmd, 1, "", message + "\n")
        if check:
            from bac_common.errors import ExternalToolError

            raise ExternalToolError(f"{Path(cmd[0]).name} failed (exit 1): {message}", " ".join(cmd[1:4]))
        return result

    def subcommands(self) -> list[str]:
        return [" ".join(c[1:4]) if Path(c[0]).name == "kicad-cli" else Path(c[0]).name for c in self.commands]
