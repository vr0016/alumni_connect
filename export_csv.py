"""Writes the Power BI datasets as CSV files. Usage: python export_csv.py [output_folder]
Uses DATABASE_URL (PostgreSQL) if set, otherwise the local SQLite file."""
import os
import sys

import db
import reporting

out = sys.argv[1] if len(sys.argv) > 1 else "powerbi_data"
os.makedirs(out, exist_ok=True)
conn = db.connect()
for name in reporting.COLUMNS:
    text = reporting.to_csv(name, conn)
    with open(os.path.join(out, f"{name}.csv"), "w", encoding="utf-8", newline="") as f:
        f.write(text)
    print(f"{name}.csv: {text.count(chr(10)) - 1} rows")
conn.close()
