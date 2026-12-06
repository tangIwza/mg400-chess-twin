# SOLIDWORKS chess fixture

Open **Chess-Cell.SLDASM** with the adjacent **parts** directory available. The assembly uses the MG400 User 0 coordinate system. X/Y are in the board plane and +Z is upwards. SOLIDWORKS displays its own unit settings; the table below is in millimetres.

| Item | Nominal dimensions and placement |
| --- | --- |
| Board | 232 × 232 × 6. The active surface is at Z −153. File/rank indices start at zero. Each centre is at X = (file − 3.5) × 29 and Y = 210 + rank × 29. |
| Pieces | Flat suction surface Ø18, maximum base Ø22. Heights are pawn 22, rook 26, knight 28, bishop 30, queen 35 and king 38. |
| Capture rack | 30 pockets in five columns and six rows. Centres are X = 140 + 26 × column and Y = 210 + 26 × row. Pieces rest at Z −153. The 1 mm registration rim has a 24.2 mm bore and a 25.6 mm outside diameter, giving a centred Ø22 base 1.1 mm of radial clearance. |
| Clock | 88 × 48 footprint centred at (196, 150). Unpressed buttons are Ø21 at (174, 150, −123) for White and (218, 150, −123) for Black. Nominal switch travel is 2 mm. |

The assembly contains the nine native part designs and 35 fixed occurrences including 32 independently selectable pieces in the starting position. The board, capture rack and clock model the raised fixture surfaces. Their installation heights, clock switch forces and suction performance require measurement at the real station.

## Building or checking the models

Close the chess project models and open one SOLIDWORKS 2024 instance. Run the following in this repository on a Windows installation with the default SOLIDWORKS part and assembly templates.

```powershell
powershell.exe -NoProfile -STA -File .\cad\build.ps1
```

Add `-VerifyOnly` to reopen the existing assembly read-only and check it without regenerating the assets. The verifier resolves all 35 occurrences against this checkout, checks the 64 square faces and their colours, measures the 30 bores and both clock button contact surfaces, and checks the six circular suction pads.

The build reads existing native files, checks exact solid extents and Ø18 cap areas, regenerates the nine STL meshes from native geometry, reopens the assembly and verifies every component's local file reference and fixed User 0 position. To regenerate after changing a design, build in a fresh copy with an empty parts directory and no generated assembly.

The meshes in `public/chess-cad` use millimetres and native +Z up. Their local origin is the bottom centre of each part. A binary STL carries geometry only. The Digital Twin supplies board-square and player colours.
