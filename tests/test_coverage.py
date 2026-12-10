from notadegen.audit.coverage import matrix_markdown, profile_csv, season_matrix


def test_profile_counts_rows_and_shares(fixtures_dir):
    n, shares = profile_csv((fixtures_dir / "football_data_synthetic_2005.csv").read_bytes())
    assert n == 3  # trailing empty row ignored
    assert shares["FTHG"] == 1.0
    assert abs(shares["Referee"] - 2 / 3) < 1e-9
    assert "B365CH" not in shares


def test_matrix_marks_absent_columns(fixtures_dir):
    p05 = profile_csv((fixtures_dir / "football_data_synthetic_2005.csv").read_bytes())
    p25 = profile_csv((fixtures_dir / "football_data_synthetic_2025.csv").read_bytes())
    rows = {r["column"]: r for r in season_matrix({"2005/06": p05, "2025/26": p25})}
    assert rows["B365CH"]["2005/06"] is None and rows["B365CH"]["2025/26"] == 1.0
    assert rows["PSCH"]["2025/26"] == 0.5
    assert rows["PSCH"]["group"] == "odds_1x2_closing"
    md = matrix_markdown({"2005/06": p05, "2025/26": p25})
    assert "| PSCH | odds_1x2_closing | absent | 50% |" in md
