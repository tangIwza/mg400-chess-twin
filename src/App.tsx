import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  ArrowRight,
  Bot,
  Box,
  ChevronDown,
  Circle,
  Clock3,
  Cpu,
  Crosshair,
  Flag,
  History,
  Layers,
  Play,
  RefreshCw,
  Timer,
  UserRound,
  Wifi,
  WifiOff,
} from 'lucide-react';
import TwinScene from './TwinScene';
import {
  clockText,
  fenPieces,
  glyph,
  squareChoices,
  thaiKinds,
  type Game,
  type Kind,
  type Side,
} from './game';

const phases: Record<Game['phase'], string> = {
  idle: 'พร้อมเริ่มเกม',
  human_turn: 'ตาของคุณ',
  human_moving: 'แขนกำลังเดินหมากขาว',
  human_press: 'กดนาฬิกาฝั่งขาว',
  engine_thinking: 'Stockfish กำลังคิด',
  robot_moving: 'แขนกำลังเดินหมากดำ',
  robot_press: 'แขนกำลังกดนาฬิกา',
  paused: 'เกมหยุดชั่วคราว',
  finished: 'จบเกม',
};
const reasons: Record<string, string> = {
  checkmate: 'รุกฆาต',
  stalemate: 'อับจน',
  insufficient_material: 'หมากไม่พอรุกฆาต',
  dead_position: 'ไม่มีลำดับเดินที่รุกฆาตได้',
  seventyfive_moves: 'กฎ 75 ตา',
  fivefold_repetition: 'ตำแหน่งซ้ำห้าครั้ง',
  threefold_repetition: 'ตำแหน่งซ้ำสามครั้ง',
  fifty_moves: 'กฎ 50 ตา',
  timeout: 'หมดเวลา',
  timeout_no_mating_sequence: 'หมดเวลาและฝ่ายตรงข้ามรุกฆาตไม่ได้',
  resignation: 'ยอมแพ้',
};
const sideName = (side: Side) => (side === 'white' ? 'ขาว' : 'ดำ');

function useGame() {
  const [game, setGame] = useState<Game | null>(null),
    [online, setOnline] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const state = useRef<Game | null>(null),
    lock = useRef(false),
    sequence = useRef(0);
  const accept = useCallback((incoming: Game) => {
    if (state.current?.gameId === incoming.gameId && incoming.revision < state.current.revision) return;
    state.current = incoming;
    setGame(incoming);
    setOnline(true);
  }, []);
  useEffect(() => {
    let ended = false,
      timer: number | undefined;
    const life = new AbortController();
    async function read() {
      const start = sequence.current;
      try {
        const response = await fetch('/api/state', {
          cache: 'no-store',
          signal: AbortSignal.any([life.signal, AbortSignal.timeout(2200)]),
        });
        if (!response.ok) throw new Error();
        const data: Game = await response.json();
        if (!ended && !lock.current && sequence.current === start) accept(data);
      } catch {
        if (!ended) setOnline(false);
      } finally {
        if (!ended) timer = window.setTimeout(read, document.hidden ? 500 : 100);
      }
    }
    void read();
    return () => {
      ended = true;
      life.abort();
      window.clearTimeout(timer);
    };
  }, [accept]);
  const post = useCallback(
    async (path: string, fields: object = {}) => {
      if (lock.current || !state.current) return false;
      const { gameId, revision } = state.current;
      lock.current = true;
      setBusy(true);
      setError('');
      sequence.current++;
      try {
        const response = await fetch('/api/' + path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ gameId, revision, ...fields }),
          signal: AbortSignal.timeout(7000),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'ส่งคำสั่งไม่สำเร็จ');
        accept(data);
        return true;
      } catch (e) {
        setError(e instanceof Error ? e.message : 'ติดต่อสถานีไม่ได้');
        return false;
      } finally {
        lock.current = false;
        setBusy(false);
        sequence.current++;
      }
    },
    [accept],
  );
  return { game, online, busy, error, post };
}
function ClockFace({ side, game }: { side: Side; game: Game | null }) {
  const active = game?.clocks.active === side,
    icon = side === 'white' ? <UserRound size={15} /> : <Bot size={16} />;
  return (
    <div
      className={'clock-face ' + side + (active ? ' active' : '')}
      aria-label={'เวลาฝั่ง' + sideName(side)}
    >
      <div>
        {icon}
        <strong>{side === 'white' ? 'คุณ' : 'Stockfish'}</strong>
        <small>{sideName(side)}</small>
      </div>
      <time>{game ? clockText(game.clocks[side === 'white' ? 'whiteMs' : 'blackMs']) : '––:––'}</time>
    </div>
  );
}
function Readouts({
  title,
  labels,
  values,
  icon,
}: {
  title: string;
  labels: string[];
  values: number[] | null | undefined;
  icon: 'position' | 'joints';
}) {
  return (
    <div className="readouts">
      <h3>
        {icon === 'position' ? <Crosshair size={15} /> : <Activity size={15} />} {title}
      </h3>
      <dl>
        {labels.map((label, i) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              {Number.isFinite(values?.[i]) ? values![i].toFixed(1) : '—'}
              <small>{icon === 'joints' || i === 3 ? '°' : ' mm'}</small>
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
export default function App() {
  const { game, online, busy, error, post } = useGame();
  const [selected, setSelected] = useState<string | null>(null),
    [promotion, setPromotion] = useState<string[]>([]),
    [announce, setAnnounce] = useState(''),
    [claimMove, setClaimMove] = useState('');
  const [keyboard, setKeyboard] = useState(false),
    [minutes, setMinutes] = useState(10);
  const station = game?.station,
    phase = game?.phase ?? 'idle',
    canAct = !!game && online && !busy;
  const canPick = canAct && phase === 'human_turn' && station?.feedbackFresh === true;
  const canClock = canAct && phase === 'human_press' && station?.mode === 'simulation';
  const board = fenPieces(game?.fen ?? '8/8/8/8/8/8/8/8');
  const legal = game && selected ? squareChoices(game, selected) : [];
  const historyList = useRef<HTMLOListElement>(null);
  useEffect(() => {
    setSelected(null);
    setPromotion([]);
    setAnnounce('');
    setClaimMove('');
  }, [game?.gameId, phase]);
  useEffect(() => {
    if (historyList.current) historyList.current.scrollTop = historyList.current.scrollHeight;
  }, [game?.history.length]);
  async function move(uci: string) {
    const ok = await post('move', {
      from: uci.slice(0, 2),
      to: uci.slice(2, 4),
      ...(uci.length === 5 ? { promotion: uci[4] } : {}),
    });
    if (ok) {
      setSelected(null);
      setPromotion([]);
      setAnnounce('');
    }
  }
  function pick(square: string) {
    if (!game || !canPick || promotion.length) return;
    if (square === selected) {
      setSelected(null);
      setAnnounce('');
      return;
    }
    const choices = legal.filter((m) => m.slice(2, 4) === square);
    if (choices.length > 1) {
      setPromotion(choices);
      return;
    }
    if (choices.length === 1) {
      void move(choices[0]);
      return;
    }
    if (board.get(square)?.color === 'white' && squareChoices(game, square).length) {
      setSelected(square);
      setAnnounce('');
    } else {
      setAnnounce(selected ? 'ช่อง ' + square + ' เดินไปไม่ได้' : 'เลือกหมากขาวที่เดินได้');
    }
  }
  let instruction = 'เริ่มเกมเพื่อจัดหมากและเริ่มจับเวลา';
  if (!online) instruction = 'กำลังเชื่อมต่อกับสถานี';
  else if (phase === 'human_turn')
    instruction = selected ? 'เลือกช่องปลายทางของ ' + selected : 'คลิกหมากขาว แล้วคลิกช่องที่ต้องการวาง';
  else if (phase === 'human_press')
    instruction =
      station?.mode === 'hardware'
        ? 'กดปุ่มนาฬิกาขาวที่สถานีจริงเพื่อส่งตาให้ Stockfish'
        : 'เดินหมากแล้ว กดนาฬิกาขาวเพื่อส่งตาให้ Stockfish';
  else if (phase === 'engine_thinking') instruction = 'รอ Stockfish เลือกตาเดินของฝ่ายดำ';
  else if (phase === 'human_moving' || phase === 'robot_moving')
    instruction = 'ติดตามหัวดูดหยิบและวางหมากบนกระดาน';
  else if (phase === 'robot_press') instruction = 'ฝ่ายดำกำลังส่งตาคืนให้คุณ';
  else if (phase === 'paused') instruction = game?.error ?? 'ตรวจสอบสถานะสถานีก่อนเล่นต่อ';
  else if (phase === 'finished')
    instruction = game?.result ? (reasons[game.result.reason] ?? game.result.reason) : 'จบเกมแล้ว';
  const title =
    phase === 'finished' && game?.result
      ? game.result.winner === null
        ? 'เสมอ'
        : game.result.winner === 'white'
          ? 'คุณชนะ'
          : 'Stockfish ชนะ'
      : phases[phase];
  const claim = game?.claim;
  return (
    <div className="app">
      <aside className="rail">
        <div className="brand">
          <i>
            <Layers size={22} />
          </i>
          <span>
            MG400 <b>Chess</b>
          </span>
        </div>
        <div className="rail-item">
          <Box size={18} />
          <span>Digital Twin</span>
        </div>
        <div className="rail-foot">
          <Cpu size={17} />
          <span>Dobot MG400</span>
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div>
            <Box size={17} />
            <strong>Digital Twin</strong>
          </div>
          <span className={'connection ' + (online ? 'connected' : '')}>
            {online ? <Wifi size={14} /> : <WifiOff size={14} />}{' '}
            {online ? 'เชื่อมต่อสถานีแล้ว' : 'ออฟไลน์'}
          </span>
        </header>
        <main>
          <div className="page-heading">
            <div>
              <h1>กระดานหมากรุก</h1>
              <p>
                Dobot MG400 <span>·</span> Stockfish
              </p>
            </div>
            <span className="mode">
              <span />
              {station ? (station.mode === 'hardware' ? 'หุ่นยนต์จริง' : 'สถานีจำลอง') : 'รอโหมดสถานี'}
            </span>
          </div>
          <div className="workspace">
            <section className="card station-panel">
              <div className="card-head">
                <h2>
                  <Box />
                  Digital Twin
                </h2>
                <span className="measure">232 × 232 mm</span>
              </div>
              <TwinScene
                station={station}
                selected={selected}
                legal={legal}
                lastMove={game?.history[game.history.length - 1]?.uci}
                checkSquare={game?.checkSquare}
                onSquare={pick}
                onClock={() => {
                  if (canClock) void post('clock');
                }}
                clockEnabled={canClock}
              />
              <div className="scene-caption">
                <span>
                  <i className={'feedback ' + (online && station?.feedbackFresh ? 'fresh' : '')} />
                  {online && station?.feedbackFresh ? 'Feedback พร้อม' : 'รอข้อมูล Feedback'}
                </span>
                <span>User 0 / Tool 0</span>
              </div>
              <div className="telemetry">
                <Readouts
                  title="ตำแหน่งข้อมือ"
                  labels={['X', 'Y', 'Z', 'R']}
                  values={station?.pose}
                  icon="position"
                />
                <Readouts
                  title="มุมข้อต่อ"
                  labels={['J1', 'J2', 'J3', 'J4']}
                  values={station?.joints}
                  icon="joints"
                />
              </div>
              <div className="tool-status">
                <span>
                  <Circle size={11} fill={station?.vacuum ? '#15a07e' : 'none'} />
                  หัวดูด {station?.vacuum ? 'กำลังดูด' : 'ว่าง'}
                </span>
                <span>{station?.action}</span>
                {station?.pieces && (
                  <span>
                    หมากที่ถูกกิน {station.pieces.filter((p) => p.location.startsWith('pocket:')).length}{' '}
                    ตัว
                  </span>
                )}
              </div>
            </section>
            <aside className="sidebar">
              <section className="card game-panel">
                <div className="card-head">
                  <h2>
                    <Timer />
                    เกมและนาฬิกา
                  </h2>
                </div>
                <div className="game-body">
                  <div className="clocks">
                    <ClockFace side="white" game={game} />
                    <ClockFace side="black" game={game} />
                  </div>
                  <div className="turn" aria-live="polite">
                    <span className={'turn-dot ' + (game?.turn ?? 'white')} />
                    <h3>{title}</h3>
                    {game?.checkSquare && <small>รุก {game.checkSquare}</small>}
                  </div>
                  <p className="instruction">{announce || instruction}</p>
                  {selected && phase === 'human_turn' && (
                    <div className="selection">
                      <strong>{selected}</strong>
                      <ArrowRight size={13} />
                      <span>{[...new Set(legal.map((m) => m.slice(2, 4)))].join(' · ')}</span>
                    </div>
                  )}
                  {(phase === 'idle' || phase === 'finished') && (
                    <>
                      <label className="time-control">
                        เวลาต่อฝ่าย
                        <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
                          {[1, 3, 5, 10, 15, 30].map((n) => (
                            <option key={n} value={n}>
                              {n} นาที
                            </option>
                          ))}
                        </select>
                      </label>
                      <button
                        className="primary"
                        disabled={!canAct}
                        onClick={() => void post('start', { minutes })}
                      >
                        <Play size={16} />
                        {phase === 'finished' ? 'เริ่มเกมใหม่' : 'เริ่มเกม'}
                      </button>
                    </>
                  )}
                  {phase === 'human_press' && station?.mode === 'simulation' && (
                    <button className="primary" disabled={!canClock} onClick={() => void post('clock')}>
                      <Clock3 size={17} />
                      กดนาฬิกาขาว
                    </button>
                  )}
                  {phase === 'paused' && game?.retryable && (
                    <button
                      className="secondary wide"
                      disabled={!canAct}
                      onClick={() => void post('retry')}
                    >
                      <RefreshCw size={15} />
                      ลองอีกครั้ง
                    </button>
                  )}
                  {phase === 'paused' && !game?.retryable && (
                    <button
                      className="secondary wide"
                      disabled={!canAct}
                      onClick={() => void post('start', { newGame: true, minutes })}
                    >
                      <Play size={15} />
                      {station?.mode === 'hardware' ? 'จัดหมากแล้ว เริ่มเกมใหม่' : 'เริ่มเกมใหม่'}
                    </button>
                  )}
                  {phase === 'human_turn' && claim?.available && (
                    <div className="claim">
                      {!claim.current && (
                        <label>
                          ตาที่ใช้อ้างเสมอ
                          <select
                            value={claimMove || claim.moves[0]}
                            onChange={(e) => setClaimMove(e.target.value)}
                          >
                            {claim.moves.map((m) => (
                              <option key={m}>{m}</option>
                            ))}
                          </select>
                        </label>
                      )}
                      <button
                        className="secondary"
                        disabled={!canAct}
                        onClick={() =>
                          void post('claim', claim.current ? {} : { uci: claimMove || claim.moves[0] })
                        }
                      >
                        <Flag size={15} />
                        ขอเสมอ
                      </button>
                    </div>
                  )}
                  {(error || (game?.error && phase !== 'paused')) && (
                    <div className="error" role="alert">
                      {error || game?.error}
                    </div>
                  )}
                </div>
              </section>
              <section className="card history-panel">
                <div className="card-head">
                  <h2>
                    <History />
                    ประวัติตาเดิน
                  </h2>
                  <span className="count">{game?.history.length ?? 0}</span>
                </div>
                {game?.history.length ? (
                  <ol ref={historyList} className="moves">
                    {game.history
                      .filter((_, i) => i % 2 === 0)
                      .map((_, i) => (
                        <li key={i}>
                          <span>{i + 1}.</span>
                          <b>{game.history[i * 2].san}</b>
                          <b>{game.history[i * 2 + 1]?.san}</b>
                        </li>
                      ))}
                  </ol>
                ) : (
                  <p className="empty">ยังไม่มีการเดินหมาก</p>
                )}
              </section>
            </aside>
          </div>
          <details
            className="alt-board"
            open={keyboard}
            onToggle={(e) => setKeyboard(e.currentTarget.open)}
          >
            <summary>
              <ChevronDown size={15} />
              เลือกช่องด้วยแป้นพิมพ์
            </summary>
            {keyboard && (
              <div className="board-grid">
                {Array.from({ length: 64 }, (_, i) => {
                  const square = 'abcdefgh'[i % 8] + (8 - Math.floor(i / 8)),
                    piece = board.get(square);
                  return (
                    <button
                      key={square}
                      disabled={!canPick}
                      aria-label={
                        square + (piece ? ' ' + thaiKinds[piece.type] + ' ' + sideName(piece.color) : '')
                      }
                      aria-pressed={selected === square}
                      className={(i + Math.floor(i / 8)) % 2 ? 'tile-dark' : ''}
                      onClick={() => pick(square)}
                    >
                      {piece ? glyph(piece.color, piece.type) : '·'}
                      <small>{square}</small>
                    </button>
                  );
                })}
              </div>
            )}
          </details>
        </main>
      </div>
      {promotion.length > 0 && (
        <div className="modal-back">
          <section role="dialog" aria-modal="true" aria-label="เลื่อนขั้นเบี้ย" className="modal">
            <h2>เลื่อนขั้นเบี้ย</h2>
            <p>เลือกหมากสำหรับช่อง {promotion[0].slice(2, 4)}</p>
            <div className="promotions">
              {promotion.map((m) => (
                <button key={m} disabled={busy} onClick={() => void move(m)}>
                  <b>{glyph('white', m[4] as Kind)}</b>
                  {thaiKinds[m[4] as Kind]}
                </button>
              ))}
            </div>
            <button className="secondary" onClick={() => setPromotion([])}>
              กลับไปเลือกช่อง
            </button>
          </section>
        </div>
      )}
    </div>
  );
}
