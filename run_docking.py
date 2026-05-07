#!/usr/bin/env python3
"""
Docking Pipeline — QuickVina-GPU 2.1
Girdi  : ligands_pdbqt/ klasöründeki tüm .pdbqt dosyaları
Çıktı  : docking_results.csv  (molecule, binding_affinity_kcal_mol)
"""

import re
import csv
import subprocess
from pathlib import Path

# ─── YAPILANDIRMA ───────────────────────────────────────────────
RECEPTOR_PDBQT  = "5KIR_protein.pdbqt"
LIGANDS_DIR     = Path("ligands_pdbqt")
DOCKED_DIR      = Path("docked_poses")     # _out.pdbqt dosyaları buraya
OUTPUT_CSV      = "docking_results.csv"
QUICKVINA_BIN   = "QuickVina2-GPU-2-1"       # PATH'de yoksa tam yol ver

CENTER_X =  23.21
CENTER_Y =   1.32
CENTER_Z =  34.26
SIZE_X   =  20
SIZE_Y   =  20
SIZE_Z   =  20

SEARCH_DEPTH      = 8       # QuickVina-GPU: --search_depth (≈ exhaustiveness)
NUM_MODES         = 1
GPU_THREADS       = 5000   # --thread: OpenCL iş parçacığı sayısı
OPENCL_BINARY_PATH = "/home/ege/Vina-GPU-2.1/QuickVina2-GPU-2.1/"
# ────────────────────────────────────────────────────────────────


def fix_pdbqt_format(pdbqt_path: Path) -> None:
    """
    QuickVina-GPU tek ligand modunda MODEL/ENDMDL satırlarını kabul etmez.
    Bu satırları kaldır; birden fazla MODEL varsa sadece ilkini bırak.
    Ayrıca END kaydı yoksa ekle.
    """
    text = pdbqt_path.read_text()
    lines, skip = [], False
    for line in text.splitlines(keepends=True):
        if line.startswith("ENDMDL"):
            skip = True       # ikinci MODEL bloğunu atla
            continue
        if line.startswith("MODEL"):
            if skip:          # ikinci ve sonraki modeller
                break
            continue          # MODEL satırını yaz değil, atla
        if line.startswith("END\n") or line.strip() == "END":
            continue          # END kaydını atla (QuickVina-GPU kabul etmiyor)
        if not skip:
            lines.append(line)
    pdbqt_path.write_text("".join(lines))


def run_quickvina(pdbqt_path: Path) -> float | None:
    fix_pdbqt_format(pdbqt_path)
    cmd = [
        QUICKVINA_BIN,
        "--receptor",       RECEPTOR_PDBQT,
        "--ligand",         str(pdbqt_path),
        "--center_x",       str(CENTER_X),
        "--center_y",       str(CENTER_Y),
        "--center_z",       str(CENTER_Z),
        "--size_x",         str(SIZE_X),
        "--size_y",         str(SIZE_Y),
        "--size_z",         str(SIZE_Z),
        "--search_depth",       str(SEARCH_DEPTH),
        "--num_modes",          str(NUM_MODES),
        "--thread",             str(GPU_THREADS),
        "--opencl_binary_path", OPENCL_BINARY_PATH,
        "--out",                str(DOCKED_DIR / (pdbqt_path.stem + "_out.pdbqt")),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        output = result.stdout + result.stderr

        patterns = [
            r"^\s*1\s+(-?\d+\.\d+)",
            r"VINA RESULT:\s+(-?\d+\.\d+)",
            r"Affinity:\s*(-?\d+\.\d+)\s*kcal",
        ]
        for pat in patterns:
            m = re.search(pat, output, re.MULTILINE)
            if m:
                return float(m.group(1))

        print(f"       ⚠ Skor ayrıştırılamadı")
        print(f"         stdout: {result.stdout[:300]}")
        return None

    except subprocess.TimeoutExpired:
        print(f"       ✗ Timeout")
        return None
    except FileNotFoundError:
        raise RuntimeError(
            f"QuickVina bulunamadı: '{QUICKVINA_BIN}' — "
            "QUICKVINA_BIN değişkenini kontrol et"
        )


def pdbqt_to_mol_name(pdbqt_path: Path) -> str:
    """Dosya adındaki alt çizgileri boşluğa çevirerek orijinal isme yaklaş."""
    return pdbqt_path.stem.replace("_", " ").strip()


def main():
    DOCKED_DIR.mkdir(exist_ok=True)
    ligand_files = sorted(f for f in LIGANDS_DIR.glob("*.pdbqt")
                          if not f.name.endswith("_out.pdbqt"))
    if not ligand_files:
        print(f"[ERROR] {LIGANDS_DIR}/ içinde .pdbqt dosyası bulunamadı.")
        print(f"        Önce prepare_ligands.py scriptini çalıştır.")
        return

    print(f"[INFO] {len(ligand_files)} ligand dosyası bulundu")
    print(f"[INFO] Reseptör : {RECEPTOR_PDBQT}")
    print(f"[INFO] Merkez   : ({CENTER_X}, {CENTER_Y}, {CENTER_Z})")
    print(f"[INFO] Kutu     : {SIZE_X}×{SIZE_Y}×{SIZE_Z} Å\n")

    results, failed = [], []

    for i, pdbqt in enumerate(ligand_files, 1):
        mol_name = pdbqt_to_mol_name(pdbqt)
        print(f"[{i:02d}/{len(ligand_files)}] {mol_name}")

        score = run_quickvina(pdbqt)
        if score is not None:
            print(f"       → {score} kcal/mol")
            results.append({
                "molecule": mol_name,
                "binding_affinity_kcal_mol": score
            })
        else:
            failed.append(mol_name)

    # Skora göre sırala (en negatif = en iyi)
    results.sort(key=lambda x: x["binding_affinity_kcal_mol"])

    # CSV yaz
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["molecule", "binding_affinity_kcal_mol"])
        writer.writeheader()
        writer.writerows(results)

    print(f"\n{'─'*55}")
    print(f"  Başarılı  : {len(results)}/{len(ligand_files)}")
    if results:
        best = results[0]
        print(f"  En iyi    : {best['molecule']} ({best['binding_affinity_kcal_mol']} kcal/mol)")
    print(f"  Başarısız : {len(failed)}")
    for mol in failed:
        print(f"    • {mol}")
    print(f"{'─'*55}")
    print(f"  Sonuç dosyası: {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
