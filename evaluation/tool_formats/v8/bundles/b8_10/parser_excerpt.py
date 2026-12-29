# File: src/assay_result_parser.py
# Last modified: 03.11.2024 (untouched in 2026)
import pandas as pd


def parse_concentrations(df: pd.DataFrame) -> pd.DataFrame:
    """Strip trailing unit suffixes such as '12.4 ng/uL' and coerce to float."""
    cleaned = df["conc_raw"].astype(str).str.replace(r"[^0-9.]", "")
    df["concentration_ng_ul"] = pd.to_numeric(cleaned, errors="coerce")
    return df
