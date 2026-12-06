// Both the WebAssembly module and FEN stay on this PC.
import { readFile } from 'node:fs/promises';
const [fen, side] = process.argv.slice(2);
const moduleBytes = await readFile(new URL('./solver.wasm', import.meta.url));
const { instance } = await WebAssembly.instantiate(moduleBytes);
const { fen_ptr, can_mate, memory } = instance.exports;
const bytes = new TextEncoder().encode(fen);
if (!bytes.length || bytes.length > 128) throw Error('Invalid FEN length');
new Uint8Array(memory.buffer, fen_ptr(), bytes.length).set(bytes);
const analyze = (color) => can_mate(bytes.length, color === 'white' ? 1 : 0);
// A witness for either side proves that a position is alive.
if (side === 'either') {
  const white = analyze('white');
  const black = white === 1 ? 1 : analyze('black');
  console.log(white === 1 || black === 1 ? 1 : white === 0 && black === 0 ? 0 : -1);
} else {
  console.log(analyze(side));
}
