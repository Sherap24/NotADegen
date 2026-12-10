"""openfootball/champions-league (CC0) source files.

Verified on 2026-12-09 by cloning the repository at the pinned commit: ``{season}/cl.txt`` exists
for 2011-12 to 2025-26 (15 seasons, 1,997 matches). Qualifying rounds (``clq.txt``) exist only
for 2024-25 and 2025-26 and are not used. LICENSE.md is CC0 1.0.

Kickoff times are Central European time (Europe/Paris), whatever the venue: UEFA publishes CET
kickoffs, every league and knockout slot in the files is 18:45/21:00 (2018-19 on) or 18:00/20:45
(earlier), and the 2024/25 final (Munich, 31 May 2025) is listed at 21:00, its CEST kickoff.
"""

from __future__ import annotations

from notadegen.ingest.sources import SourceFile, season_dir, season_label

CL_REPO = "openfootball/champions-league"
CL_PINNED_REF = "abfaeddc2ee3d14f99ecc163c9ddb46cb4d67cef"
CL_FIRST_SEASON, CL_LAST_SEASON = 2011, 2025
CL_KICKOFF_TZ = "Europe/Paris"


def cl_files(first: int = CL_FIRST_SEASON, last: int = CL_LAST_SEASON) -> list[SourceFile]:
    return [SourceFile(CL_REPO, f"{season_dir(y)}/cl.txt", season_label(y), "txt")
            for y in range(first, last + 1)]
