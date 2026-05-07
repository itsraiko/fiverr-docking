#!/usr/bin/env python3
"""
Ligand Hazırlama — Genel Amaçlı Versiyon
Strateji:
  1. İsmi normalize et (Yunanca harf, (isomer) vb. temizle)
  2. PubChem'de ara (normalize isimle, sonra orijinal isimle)
  3. Bulamazsa known_cids.json dosyasına bak (opsiyonel fallback)
  4. O da yoksa atla ve rapor et

Kullanım:
  python3 prepare_ligands_v2.py dosya.xlsx
  python3 prepare_ligands_v2.py dosya.xlsx --column B --skip-rows 3
  python3 prepare_ligands_v2.py dosya.xlsx --column "Compound Name" --output-dir ligands
  python3 prepare_ligands_v2.py dosya.xlsx --known-cids benim_cids.json
"""

import re
import sys
import json
import time
import argparse
import subprocess
import requests
import pandas as pd
from pathlib import Path

# ─── Yunanca harf → ASCII dönüşüm tablosu ──────────────────────
GREEK = {
    "α-": "alpha-", "β-": "beta-", "γ-": "gamma-",
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta",
    "ε": "epsilon", "ζ": "zeta", "η": "eta", "θ": "theta",
}

# Kategori/özet satırlarını atlamak için varsayılan anahtar kelimeler
DEFAULT_SKIP = [
    "total identified", "chemical class", "hydrocarbon",
    "oxygenated", "esters", "others", "nan", "total",
    "compound class", "monoterpene", "sesquiterpene",
    "compound", "chemical name", "name", "substance",
]


def load_known_cids(path: str) -> dict:
    """JSON dosyasından CID eşlemesi yükle. Dosya yoksa boş dict döner."""
    p = Path(path)
    if p.exists():
        with open(p) as f:
            data = json.load(f)
        print(f"      known_cids yüklendi: {len(data)} kayıt ({path})")
        return data
    return {}


def normalize_name(name: str) -> str:
    """Yunanca harfleri ASCII'ye çevir, parantez eklerini kaldır."""
    result = name
    for greek, latin in GREEK.items():
        result = result.replace(greek, latin)
    result = re.sub(r'\s*\(isomer[^)]*\)', '', result, flags=re.IGNORECASE)
    result = re.sub(r'\s*deriv\..*', '', result, flags=re.IGNORECASE)
    result = re.sub(r'\s*\.\.\.$', '', result)
    result = re.sub(r'\s*\([-+]\)$', '', result)
    return result.strip()


def curl_get(url: str, retries: int = 3) -> tuple[int, str] | None:
    """
    curl ile HTTP GET — Python requests'in timeout sorununu bypass eder.
    Başarısız olursa 5, 10, 15sn bekleyerek tekrar dener.
    """
    wait_times = [5, 10, 15]
    for attempt in range(1, retries + 1):
        try:
            result = subprocess.run(
                ["curl", "-sL", "--max-time", "15",
                 "-w", "\n__STATUS__%{http_code}",
                 url],
                capture_output=True, text=True, timeout=20
            )
            output = result.stdout
            if "__STATUS__" in output:
                body, status_str = output.rsplit("__STATUS__", 1)
                status = int(status_str.strip())
                return status, body
        except subprocess.TimeoutExpired:
            wait = wait_times[attempt - 1]
            print(f"       ⏳ Timeout ({attempt}/{retries}), {wait}sn sonra tekrar...")
            time.sleep(wait)
        except Exception as e:
            wait = wait_times[attempt - 1]
            print(f"       ⚠ Hata ({attempt}/{retries}): {type(e).__name__} — {wait}sn sonra tekrar...")
            time.sleep(wait)
    print("       ✗ 3 denemede de yanıt alınamadı, atlanıyor")
    return None


def fetch_sdf_by_name(name: str, out_path: Path) -> bool:
    """PubChem name endpoint ile SDF çek (3D, sonra 2D)."""
    encoded = requests.utils.quote(name)
    for record_type in ["3d", ""]:
        suffix = "?record_type=3d" if record_type == "3d" else ""
        url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{encoded}/SDF{suffix}"
        res = curl_get(url)
        if res and res[0] == 200 and "$$$$" in res[1]:
            out_path.write_text(res[1])
            dim = "3D" if record_type == "3d" else "2D"
            print(f"       ✓ {dim} SDF (isim: {name})")
            return True
    return False


def fetch_sdf_by_cid(cid: str, out_path: Path) -> bool:
    """PubChem CID ile SDF çek."""
    for record_type in ["3d", "2d"]:
        url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/{cid}/SDF?record_type={record_type}"
        res = curl_get(url)
        if res and res[0] == 200 and "$$$$" in res[1]:
            out_path.write_text(res[1])
            print(f"       ✓ {record_type.upper()} SDF (CID: {cid})")
            return True
    return False


def fetch_sdf(original_name: str, out_path: Path, known_cids: dict) -> bool:
    """
    3 aşamalı arama:
    1. Normalize isimle PubChem
    2. Orijinal isimle PubChem
    3. known_cids sözlüğünden CID ile
    """
    norm = normalize_name(original_name)

    if norm != original_name:
        if fetch_sdf_by_name(norm, out_path):
            return True

    if fetch_sdf_by_name(original_name, out_path):
        return True

    if original_name in known_cids:
        cid = known_cids[original_name]
        if cid is None:
            print("       ✗ Yeterli yapısal bilgi yok (known_cids'te None)")
            return False
        if fetch_sdf_by_cid(str(cid), out_path):
            return True
        print(f"       ✗ CID {cid} de başarısız")
        return False

    print("       ✗ PubChem'de bulunamadı")
    return False


def sdf_to_pdbqt(sdf_path: Path, pdbqt_path: Path) -> bool:
    # --gen3d yok: PubChem SDF zaten 3D koordinat içeriyor;
    # --gen3d stereo düzeltmede obabel'i askıya alıyordu.
    cmd = [
        "obabel", str(sdf_path), "-O", str(pdbqt_path),
        "-p", "7.4", "--partialcharge", "gasteiger"
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        print("       ✗ PDBQT dönüşümü zaman aşımı (60s)")
        return False
    if pdbqt_path.exists() and pdbqt_path.stat().st_size > 0:
        print("       ✓ PDBQT oluşturuldu")
        return True
    print("       ✗ PDBQT dönüşümü başarısız")
    if result.stderr.strip():
        print(f"         {result.stderr.strip()[:150]}")
    return False


def safe_filename(name: str) -> str:
    return re.sub(r'[^\w\-]', '_', name)[:80]


def detect_compound_column(df: pd.DataFrame) -> int:
    """
    Bileşik isimlerinin bulunduğu sütunu otomatik algıla.
    En uzun ortalama string uzunluğuna sahip ve sayısal olmayan sütunu seçer.
    """
    best_col, best_score = 0, -1
    for col_idx in range(df.shape[1]):
        col = df.iloc[:, col_idx].dropna().astype(str)
        # Sayısal görünen değerleri çıkar
        non_numeric = col[~col.str.match(r'^\s*[\d.,\-+%]+\s*$')]
        if len(non_numeric) < 3:
            continue
        avg_len = non_numeric.str.len().mean()
        # Kimyasal isim gibi görünen değerlere bonus (harf + rakam karışımı)
        chem_like = non_numeric.str.contains(r'[A-Za-z].*\d|\d.*[A-Za-z]|-|,|\(').sum()
        score = avg_len * 0.5 + chem_like
        if score > best_score:
            best_score = score
            best_col = col_idx
    return best_col


def parse_column_arg(col_arg: str, df: pd.DataFrame) -> int:
    """
    --column argümanını sütun indeksine çevir.
    'B', 'b' → 1 | 'AB' → 27 | '2' → 2 | 'Compound Name' → sütun başlığından ara
    """
    # Sayı mı?
    if col_arg.isdigit():
        return int(col_arg)
    # Tek/çift harf (Excel sütun adı: A, B, ..., Z, AA, AB, ...)
    if re.match(r'^[A-Za-z]{1,3}$', col_arg):
        col_arg_upper = col_arg.upper()
        idx = 0
        for ch in col_arg_upper:
            idx = idx * 26 + (ord(ch) - ord('A') + 1)
        return idx - 1  # 0-bazlı
    # Sütun başlığı mı?
    for i, col in enumerate(df.columns):
        if str(col).strip().lower() == col_arg.strip().lower():
            return i
    raise ValueError(f"Sütun bulunamadı: '{col_arg}'")


def read_molecule_names(xlsx_path: str, column: str | None, skip_rows: int | None,
                        extra_skip: list[str]) -> list[str]:
    """
    Excel'den bileşik isimlerini oku.
    - column: None → otomatik algıla
    - skip_rows: None → otomatik algıla (ilk non-empty satıra kadar atla)
    """
    df_raw = pd.read_excel(xlsx_path, header=None)

    # Başlık satırını bul
    if skip_rows is not None:
        start_row = skip_rows
    else:
        # İlk satırı bul: satırların %50'sinden fazlası dolu
        start_row = 0
        for i in range(min(10, len(df_raw))):
            filled = df_raw.iloc[i].notna().sum()
            if filled >= max(1, df_raw.shape[1] * 0.3):
                start_row = i
                break

    df = df_raw.iloc[start_row:].reset_index(drop=True)

    # Sütun belirle
    if column is not None:
        col_idx = parse_column_arg(column, df)
    else:
        col_idx = detect_compound_column(df)
        col_letter = chr(ord('A') + col_idx) if col_idx < 26 else f"col{col_idx}"
        print(f"      Sütun otomatik algılandı: {col_letter} (indeks {col_idx})")

    compound_col = df.iloc[:, col_idx].dropna().astype(str).str.strip()

    skip_keywords = DEFAULT_SKIP + [k.lower() for k in extra_skip]
    names = [n for n in compound_col
             if n and not any(k in n.lower() for k in skip_keywords)]

    seen, unique = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            unique.append(n)
    return unique


def main():
    parser = argparse.ArgumentParser(
        description="Excel'den bileşik isimlerini okuyup PubChem'den PDBQT'ye dönüştürür."
    )
    parser.add_argument("excel_file", help="Bileşik listesini içeren Excel dosyası (.xlsx)")
    parser.add_argument(
        "--column", default=None,
        help="Bileşik adlarının sütunu: 'B', 'C', '1', veya sütun başlığı. "
             "Belirtilmezse otomatik algılanır."
    )
    parser.add_argument(
        "--skip-rows", type=int, default=None,
        help="Üstten atlanacak satır sayısı. Belirtilmezse otomatik algılanır."
    )
    parser.add_argument(
        "--output-dir", default="ligands_pdbqt",
        help="PDBQT dosyalarının kaydedileceği dizin (varsayılan: ligands_pdbqt)"
    )
    parser.add_argument(
        "--known-cids", default="known_cids.json",
        help="CID eşleme JSON dosyası (varsayılan: known_cids.json). "
             "Dosya yoksa bu adım atlanır."
    )
    parser.add_argument(
        "--skip-words", nargs="*", default=[],
        help="Ek atlanacak satır anahtar kelimeleri"
    )
    args = parser.parse_args()

    xlsx_path = args.excel_file
    ligands_dir = Path(args.output_dir)
    ligands_dir.mkdir(exist_ok=True)

    known_cids = load_known_cids(args.known_cids)

    print(f"[1/3] Molekül isimleri okunuyor: {xlsx_path}")
    molecules = read_molecule_names(xlsx_path, args.column, args.skip_rows, args.skip_words)
    print(f"      {len(molecules)} benzersiz bileşik\n")

    if not molecules:
        print("HATA: Hiç bileşik bulunamadı. --column ve --skip-rows değerlerini kontrol edin.")
        sys.exit(1)

    success, failed = [], []

    for i, mol_name in enumerate(molecules, 1):
        print(f"[{i:02d}/{len(molecules)}] {mol_name}")
        safe  = safe_filename(mol_name)
        sdf   = ligands_dir / f"{safe}.sdf"
        pdbqt = ligands_dir / f"{safe}.pdbqt"

        if pdbqt.exists() and pdbqt.stat().st_size > 0:
            print("       → Zaten mevcut, atlanıyor")
            success.append(mol_name)
            continue

        if not sdf.exists():
            try:
                ok = fetch_sdf(mol_name, sdf, known_cids)
            except Exception as e:
                print(f"       ✗ Bağlantı hatası: {e}")
                failed.append((mol_name, str(e)))
                continue
            time.sleep(0.35)
            if not ok:
                failed.append((mol_name, "bulunamadı"))
                continue

        if sdf_to_pdbqt(sdf, pdbqt):
            success.append(mol_name)
            if sdf.exists():
                sdf.unlink()
        else:
            failed.append((mol_name, "PDBQT dönüşümü başarısız"))

    print(f"\n{'─'*55}")
    print(f"  Başarılı  : {len(success)}/{len(molecules)}")
    print(f"  Başarısız : {len(failed)}")
    for mol, reason in failed:
        print(f"    • {mol}: {reason}")
    print(f"{'─'*55}")
    print(f"  PDBQT dosyaları: {ligands_dir}/")

    if failed:
        failed_path = Path(args.output_dir).parent / "failed_ligands.txt"
        failed_path.write_text("\n".join(m for m, _ in failed))
        print(f"  Başarısız liste: {failed_path}")


if __name__ == "__main__":
    main()
