# Sources

The articulated arm, vacuum tool and aluminium table in `public/arm.glb` derive from the SOLIDWORKS station used for the owner's previous automation project. The reference asset was tessellated from the Dobot MG400 training-station assembly. This repository includes the table and arm geometry used by the chess scene. The nominal parallelogram and Tool 0 kinematics are based on the MG400 model and user guide. [Reference digital twin](https://github.com/tangIwza/CPE494_Industrial_Automation_Final_project/tree/181106f36e321cd29323615d6db596e36a682ff2) · [Dobot MG400](https://www.dobot-robots.com/products/desktop-four-axis/mg400.html)

The board, chessmen, rack and clock were modelled for this project. Their parametric SOLIDWORKS construction source is in the CAD directory. [CAD sources](cad/)

The game uses python-chess for move legality and board history. Chess analysis calls the Stockfish Online REST service operated by Jacute Technologies. The local CHA-Solver build checks mating possibility. Its pinned source dependencies, build recipe and third-party notices are included. [python-chess](https://python-chess.readthedocs.io/) · [Stockfish Online](https://stockfish.online/docs.php) · [CHA-Solver build and notices](adjudication/README.md)

The web interface uses React, Three.js and Lucide. The package lock records the installed versions and their dependencies. [React](https://react.dev/) · [Three.js](https://threejs.org/) · [Lucide](https://lucide.dev/)
