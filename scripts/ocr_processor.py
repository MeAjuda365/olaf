#!/usr/bin/env python3
"""
OLAF OCR Processor — Helper script for receipt parsing, validation, PDF conversion,
duplicate detection, and filename formatting.

Usage:
    python ocr_processor.py parse --file <path>
    python ocr_processor.py convert-to-pdf --input <path> --output <path>
    python ocr_processor.py check-duplicate --estabelecimento "X" --valor 45.20 [--data YYYY-MM-DD]
    python ocr_processor.py format-filename --estabelecimento "X" --valor 45.20 [--data YYYY-MM-DD]
    python ocr_processor.py validate --descricao "X" --estabelecimento "X" --valor 45.20 --iva 23
    python ocr_processor.py list-expenses [--categoria X] [--limit N]
    python ocr_processor.py stats
"""

import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path


# Storage

OLAF_DIR = Path.home() / ".olaf"
EXPENSES_FILE = OLAF_DIR / "expenses.json"
ACCOUNTING_TABLE = Path(__file__).parent / "accounting_table.json"

DRIVE_FOLDER_ID = "1SNGQxGW3QrGTwEqn7bLXvTRkGqixD_nK"
SHEETS_ID = "1CICgJs8uQReAo-RsxSV5Qgz_k8WVjvosPz2ax0kfYH4"
SHEETS_URL = f"https://docs.google.com/spreadsheets/d/{SHEETS_ID}/edit"
DRIVE_FOLDER_URL = f"https://drive.google.com/drive/folders/{DRIVE_FOLDER_ID}"


def ensure_olaf_dir():
    OLAF_DIR.mkdir(parents=True, exist_ok=True)


def load_expenses():
    ensure_olaf_dir()
    if not EXPENSES_FILE.exists():
        return {"expenses": [], "meta": {"created_at": now_iso(), "total_logged": 0}}
    with open(EXPENSES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_expenses(data):
    ensure_olaf_dir()
    with open(EXPENSES_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def today_str():
    return datetime.now().strftime("%Y-%m-%d")


# Category Classification

DEFAULT_CATEGORIES = {
    "continente": "Alimentação", "pingo doce": "Alimentação", "lidl": "Alimentação",
    "aldi": "Alimentação", "mcdonalds": "Alimentação", "restaurante": "Alimentação",
    "cafe": "Alimentação", "café": "Alimentação", "pastelaria": "Alimentação",
    "padaria": "Alimentação", "uber eats": "Alimentação", "glovo": "Alimentação",
    "uber": "Transporte", "bolt": "Transporte", "táxi": "Transporte",
    "taxi": "Transporte", "cp ": "Transporte", "metro": "Transporte",
    "galp": "Transporte", "bp ": "Transporte", "repsol": "Transporte",
    "via verde": "Transporte", "tap ": "Viagem", "ryanair": "Viagem",
    "easyjet": "Viagem", "booking": "Viagem", "airbnb": "Viagem", "hotel": "Viagem",
    "microsoft": "Software", "google": "Software", "aws": "Software",
    "amazon web": "Software", "azure": "Software", "notion": "Software",
    "slack": "Software", "zoom": "Software", "adobe": "Software", "github": "Software",
    "staples": "Escritório", "fnac": "Escritório", "worten": "Escritório",
    "ikea": "Escritório", "nos ": "Telecomunicações", "meo ": "Telecomunicações",
    "vodafone": "Telecomunicações", "farmácia": "Saúde", "farmacia": "Saúde",
    "clínica": "Saúde", "hospital": "Saúde", "dentista": "Saúde",
}


def classify_expense(estabelecimento, descricao=""):
    if ACCOUNTING_TABLE.exists():
        try:
            with open(ACCOUNTING_TABLE, "r", encoding="utf-8") as f:
                custom = json.load(f)
            for entry in custom.get("mappings", []):
                kw = entry.get("keyword", "").lower()
                if kw and kw in estabelecimento.lower():
                    return entry["categoria"]
        except Exception:
            pass
    search = f"{estabelecimento} {descricao}".lower()
    for kw, cat in DEFAULT_CATEGORIES.items():
        if kw in search:
            return cat
    return "Outros"


# Filename Formatting

def slugify(text):
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_-]+", "_", text).strip("_")
    return text


def format_filename(estabelecimento, valor, data=None):
    date_str = data or today_str()
    slug = slugify(estabelecimento)
    amount_str = f"{valor:.2f}"
    return f"{date_str}_{slug}_{amount_str}.pdf"


# Validation

def validate_fields(descricao, estabelecimento, valor_str, iva_str):
    errors = []
    if not descricao or not descricao.strip():
        errors.append("Descrição está em falta ou vazia.")
    if not estabelecimento or not estabelecimento.strip():
        errors.append("Estabelecimento está em falta ou vazio.")
    try:
        v = float(str(valor_str).replace(",", "."))
        if v <= 0:
            errors.append(f"Valor '{valor_str}' deve ser maior que 0.")
    except (ValueError, TypeError):
        errors.append(f"Valor '{valor_str}' não é um número válido.")
    try:
        i = float(str(iva_str).replace(",", "."))
        if i < 0 or i > 100:
            errors.append(f"IVA '{iva_str}' deve estar entre 0 e 100.")
    except (ValueError, TypeError):
        errors.append(f"IVA '{iva_str}' não é um número válido.")
    return {"ok": len(errors) == 0, "errors": errors}


# Duplicate Detection

def check_duplicate(estabelecimento, valor, data=None):
    data_obj = load_expenses()
    target = data or today_str()
    for exp in data_obj["expenses"]:
        if (exp.get("estabelecimento", "").lower() == estabelecimento.lower()
                and abs(float(exp.get("valor", 0)) - valor) < 0.01
                and exp.get("data", "")[:10] == target[:10]):
            return {"ok": True, "duplicate": True, "existing": exp,
                    "message": f"Já existe: {estabelecimento} {valor}€ em {target}."}
    return {"ok": True, "duplicate": False}


# Commands

def cmd_parse(args):
    fp = Path(args.file)
    if not fp.exists():
        print(json.dumps({"ok": False, "error": f"File not found: {args.file}"}))
        sys.exit(1)
    suffix = fp.suffix.lower()
    is_image = suffix in [".jpg", ".jpeg", ".png", ".heic", ".webp", ".bmp", ".tiff"]
    is_pdf = suffix == ".pdf"
    if not is_image and not is_pdf:
        print(json.dumps({"ok": False, "error": f"Unsupported file type: {suffix}"}))
        sys.exit(1)
    print(json.dumps({
        "ok": True, "file": str(fp), "type": "image" if is_image else "pdf",
        "size_bytes": fp.stat().st_size,
        "message": "File ready for AI OCR extraction.",
        "required_fields": ["descricao", "estabelecimento", "valor", "iva"],
        "drive_folder_id": DRIVE_FOLDER_ID, "sheets_id": SHEETS_ID
    }, indent=2))


def cmd_convert_to_pdf(args):
    inp = Path(args.input)
    out = Path(args.output)
    if not inp.exists():
        print(json.dumps({"ok": False, "error": f"Input not found: {args.input}"}))
        sys.exit(1)
    try:
        import img2pdf
        with open(out, "wb") as f:
            f.write(img2pdf.convert(str(inp)))
        print(json.dumps({"ok": True, "method": "img2pdf", "output": str(out)}))
        return
    except ImportError:
        pass
    try:
        from PIL import Image
        img = Image.open(inp)
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGB")
        img.save(str(out), "PDF", resolution=150)
        print(json.dumps({"ok": True, "method": "pillow", "output": str(out)}))
        return
    except ImportError:
        pass
    print(json.dumps({"ok": False,
        "error": "No PDF library available. Run: pip install img2pdf Pillow",
        "suggestion": "Ask user to upload directly as PDF."}))
    sys.exit(1)


def cmd_check_duplicate(args):
    try:
        valor = float(str(args.valor).replace(",", "."))
    except (ValueError, TypeError):
        print(json.dumps({"ok": False, "error": f"Invalid valor: {args.valor}"}))
        sys.exit(1)
    print(json.dumps(check_duplicate(args.estabelecimento, valor, getattr(args, "data", None)), indent=2))


def cmd_format_filename(args):
    try:
        valor = float(str(args.valor).replace(",", "."))
    except (ValueError, TypeError):
        print(json.dumps({"ok": False, "error": f"Invalid valor: {args.valor}"}))
        sys.exit(1)
    fn = format_filename(args.estabelecimento, valor, getattr(args, "data", None))
    print(json.dumps({"ok": True, "filename": fn}, indent=2))


def cmd_validate(args):
    result = validate_fields(args.descricao, args.estabelecimento, args.valor, args.iva)
    if result["ok"]:
        result["categoria_sugerida"] = classify_expense(args.estabelecimento, args.descricao)
        result["filename_sugerido"] = format_filename(
            args.estabelecimento, float(str(args.valor).replace(",", ".")), today_str())
    print(json.dumps(result, indent=2))


def cmd_list_expenses(args):
    data_obj = load_expenses()
    exps = data_obj["expenses"]
    if getattr(args, "categoria", None):
        exps = [e for e in exps if e.get("categoria", "").lower() == args.categoria.lower()]
    if getattr(args, "limit", None):
        exps = exps[-args.limit:]
    print(json.dumps({"ok": True, "count": len(exps), "expenses": exps}, indent=2))


def cmd_stats(args):
    data_obj = load_expenses()
    exps = data_obj["expenses"]
    by_cat = {}
    total = 0.0
    for e in exps:
        cat = e.get("categoria", "Outros")
        val = float(e.get("valor", 0))
        by_cat[cat] = by_cat.get(cat, 0) + val
        total += val
    print(json.dumps({
        "ok": True, "total_expenses": len(exps), "total_amount": round(total, 2),
        "by_category": {k: round(v, 2) for k, v in sorted(by_cat.items())},
        "sheets_url": SHEETS_URL, "drive_folder_url": DRIVE_FOLDER_URL
    }, indent=2))


# CLI

def main():
    parser = argparse.ArgumentParser(description="OLAF OCR Processor")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("parse"); p.add_argument("--file", required=True)

    p = sub.add_parser("convert-to-pdf")
    p.add_argument("--input", required=True); p.add_argument("--output", required=True)

    p = sub.add_parser("check-duplicate")
    p.add_argument("--estabelecimento", required=True)
    p.add_argument("--valor", required=True); p.add_argument("--data")

    p = sub.add_parser("format-filename")
    p.add_argument("--estabelecimento", required=True)
    p.add_argument("--valor", required=True); p.add_argument("--data")

    p = sub.add_parser("validate")
    p.add_argument("--descricao", required=True)
    p.add_argument("--estabelecimento", required=True)
    p.add_argument("--valor", required=True); p.add_argument("--iva", required=True)

    p = sub.add_parser("list-expenses")
    p.add_argument("--categoria"); p.add_argument("--limit", type=int)

    sub.add_parser("stats")

    args = parser.parse_args()
    commands = {
        "parse": cmd_parse, "convert-to-pdf": cmd_convert_to_pdf,
        "check-duplicate": cmd_check_duplicate, "format-filename": cmd_format_filename,
        "validate": cmd_validate, "list-expenses": cmd_list_expenses, "stats": cmd_stats,
    }
    if args.command not in commands:
        parser.print_help(); sys.exit(1)
    commands[args.command](args)


if __name__ == "__main__":
    main()
