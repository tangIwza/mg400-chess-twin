# Offline mating-possibility checks

The Python server invokes the bundled 1 MB WebAssembly module using Node.js. It sends the chess position to a local process. The module uses [CHA-Solver 3.0](https://github.com/miguel-ambrona/chasolver) to search for a legal sequence ending in checkmate, even if the opponent cooperates. One witness is enough to show that a position is alive. On a timeout the server checks the side whose clock still has time. A proved impossibility gives a draw. An unresolved query pauses play for review.

The Rust toolchain is only needed to rebuild this module. In this directory run:

```sh
rustup target add wasm32-unknown-unknown
cargo build --locked --release --target wasm32-unknown-unknown
```

Copy `target/wasm32-unknown-unknown/release/chess_twin_adjudicator.wasm` here as `solver.wasm`. The pinned transitive dependencies are in `Cargo.lock`. The distributed third-party license texts are in `LICENSES.txt`.
