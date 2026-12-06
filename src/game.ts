export type Side = 'white' | 'black';
export type Kind = 'p' | 'n' | 'b' | 'r' | 'q' | 'k';
export type XYZ = [number, number, number];
export interface Piece {
  id: string;
  type: Kind;
  color: Side;
  location: string;
  position: XYZ | null;
}
export interface Station {
  mode: 'simulation' | 'hardware';
  joints: number[] | null;
  pose: number[] | null;
  pieces: Piece[];
  action: string;
  pressed: Side | null;
  feedbackFresh: boolean;
  vacuum: boolean;
  layout?: {
    a1: XYZ;
    angleDeg: number;
    pitchMm: number;
    flangeToCupMm: number;
    clockWhite: XYZ;
    clockBlack: XYZ;
    buttonTravelMm: number;
  };
}
export interface Game {
  gameId: string;
  revision: number;
  phase:
    | 'idle'
    | 'human_turn'
    | 'human_moving'
    | 'human_press'
    | 'engine_thinking'
    | 'robot_moving'
    | 'robot_press'
    | 'paused'
    | 'finished';
  fen: string;
  turn: Side;
  legalMoves: string[];
  history: { uci: string; san: string }[];
  clocks: { whiteMs: number; blackMs: number; active: Side | null };
  result: { winner: Side | null; reason: string } | null;
  checkSquare: string | null;
  retryable: boolean;
  claim: { available: boolean; current: boolean; moves: string[] };
  error: string | null;
  station: Station;
}
export const files = 'abcdefgh';
export const kinds: Record<Kind, string> = {
  p: 'pawn',
  n: 'knight',
  b: 'bishop',
  r: 'rook',
  q: 'queen',
  k: 'king',
};
export const thaiKinds: Record<Kind, string> = {
  p: 'เบี้ย',
  n: 'ม้า',
  b: 'บิชอป',
  r: 'เรือ',
  q: 'ควีน',
  k: 'คิง',
};
export const glyphs = { white: '♙♘♗♖♕♔', black: '♟♞♝♜♛♚' };
export const glyph = (side: Side, kind: Kind) => glyphs[side]['pnbrqk'.indexOf(kind)];
export const squares = Array.from({ length: 64 }, (_, i) => files[i % 8] + (Math.floor(i / 8) + 1));
export function nominalSquare(square: string): XYZ {
  return [(files.indexOf(square[0]) - 3.5) * 29, 210 + (Number(square[1]) - 1) * 29, -153];
}
export function calibratedPoint(station: Station | undefined, point: XYZ): XYZ {
  if (!station?.layout) return point;
  const { a1, angleDeg } = station.layout,
    r = (angleDeg * Math.PI) / 180;
  const dx = point[0] + 101.5,
    dy = point[1] - 210;
  return [
    a1[0] + Math.cos(r) * dx - Math.sin(r) * dy,
    a1[1] + Math.sin(r) * dx + Math.cos(r) * dy,
    a1[2] + point[2] + 153,
  ];
}
export const squareAt = (station: Station | undefined, square: string): XYZ =>
  calibratedPoint(station, nominalSquare(square));
export function fenPieces(fen: string) {
  const map = new Map<string, { color: Side; type: Kind }>();
  const ranks = fen.split(' ')[0].split('/');
  ranks.forEach((rank, i) => {
    let file = 0;
    for (const letter of rank) {
      if (/^[1-8]$/.test(letter)) file += Number(letter);
      else {
        map.set(files[file] + (8 - i), {
          color: letter === letter.toUpperCase() ? 'white' : 'black',
          type: letter.toLowerCase() as Kind,
        });
        file++;
      }
    }
  });
  return map;
}
export function clockText(ms: number) {
  const seconds = Math.ceil(Math.max(0, ms) / 1000);
  return (
    Math.floor(seconds / 60)
      .toString()
      .padStart(2, '0') +
    ':' +
    (seconds % 60).toString().padStart(2, '0')
  );
}
export function squareChoices(game: Game, from: string) {
  return game.legalMoves.filter((m) => m.startsWith(from));
}
