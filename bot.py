#!/usr/bin/env python3
"""Lichess controller with a layered, legality-first move-selection pipeline."""
import json,logging,math,os,shutil,subprocess,threading,time,zipfile
from pathlib import Path
import chess, chess.engine, chess.polyglot, requests
from tablebase import get_online_tablebase_move
from elo_picker import parse_elo_command, default_elo_for_opponent
from fair_play import RATED_ELO_REPLY, elo_settings_for_game, elo_request_policy
# UPDATED: expose confidence-aware FEN book lookup without changing bot interfaces.
from learning import record_game, has_position_data as learning_has_position, suggest_move as learning_suggest_move
from game_insights import adaptive_time_limit_ms, record_game_insights, opening_key, detect_tactical_drops
# UPDATED: Reuse self-play's exact evaluation-drop gate for live-game learning.
from selfplay import ENABLED as SELFPLAY_ENABLED, selfplay_scheduler, _move_is_quality
API="https://lichess.org"
raw_token=os.environ.get("LICHESS_TOKEN", "").strip().strip('"').strip("'").strip()
if raw_token.lower().startswith("bearer "):raw_token=raw_token[7:].strip()
TOKEN="".join(raw_token.split())
if not TOKEN:raise SystemExit("LICHESS_TOKEN is missing or blank. Set the raw Lichess BOT token in Railway > Marlin-2.0 > Variables.")
if any(ord(ch)<33 or ord(ch)>126 for ch in TOKEN):raise SystemExit("LICHESS_TOKEN contains invalid whitespace, non-ASCII, or control characters. Set the raw token in Railway without quotes or a Bearer prefix.")
ENGINE=os.environ.get("SHADOWBOT_ENGINE_PATH",os.environ.get("MARLIN_ENGINE_PATH","build/shadowbot"))
BOOK=os.environ.get("SHADOWBOT_BOOK_PATH",os.environ.get("MARLIN_BOOK_PATH","book.bin"))
BOOK_ZIP=os.environ.get("SHADOWBOT_BOOK_ZIP","book.zip")
BOOK_DEPTH=max(0,min(40,int(os.environ.get("SHADOWBOT_BOOK_DEPTH","2"))))
SYZYGY_PATH=os.environ.get("SHADOWBOT_SYZYGY_PATH","syzygy")
SYZYGY_MAX_PIECES=7

def nnue_network_path():
 # Prefer an explicit deployment override, then the artifact produced by the
 # overnight trainer, and finally the legacy root-level filename.
 candidates=[]
 override=os.environ.get("SHADOWBOT_NNUE_PATH","").strip()
 if override:candidates.append(Path(override))
 candidates.extend((Path("training/artifacts/shadowbot4-sbnnue3.nnue"),
                    Path("training/artifacts/shadowbot4-sbnnue3-candidate.nnue"),
                    Path("training/artifacts/shadowbot-sbnnue2.nnue"),Path("shadowbot.nnue")))
 return next((path for path in candidates if path.is_file()),None)

S=requests.Session();S.headers.update({"Authorization":f"Bearer {TOKEN}","User-Agent":"Shadowbot 3.0 chess bot","Accept":"application/x-ndjson"})
LOG=logging.getLogger("shadowbot");ACTIVE=set();LOCK=threading.Lock()
# UPDATED: per-game-thread move source avoids cross-talk between concurrent Lichess games.
_MOVE_CHOICE = threading.local()
def post(path, data=None):
 r=S.post(f"{API}{path}",data=data,timeout=20);r.raise_for_status();return r

def prepare_book():
 # Extract only a .bin member from the configured archive; never extract paths
 # supplied by the ZIP, so archives cannot write outside the chosen book file.
 book_path=Path(BOOK)
 archive_path=Path(BOOK_ZIP)
 if book_path.is_file() or not archive_path.is_file():
  return book_path.is_file()
 try:
  book_path.parent.mkdir(parents=True,exist_ok=True)
  with zipfile.ZipFile(archive_path) as archive:
   members=[name for name in archive.namelist() if name.lower().endswith(".bin")]
   if not members:
    LOG.warning("Opening-book archive contains no .bin file: %s",archive_path)
    return False
   with archive.open(members[0]) as source, book_path.open("wb") as target:
    shutil.copyfileobj(source,target)
  LOG.info("Extracted Polyglot book %s from %s",book_path,members[0])
  return True
 except (OSError,zipfile.BadZipFile,RuntimeError):
  LOG.warning("Could not extract optional opening-book archive %s",archive_path,exc_info=True)
  return False

def iter_json_events(response,stream_name):
 # Lichess streams are newline-delimited JSON. Ignore blank/keepalive and
 # malformed lines instead of crashing the entire event/game stream.
 content_type=response.headers.get("Content-Type","").lower()
 if content_type and not ("json" in content_type or "ndjson" in content_type):
  sample=next(response.iter_lines(decode_unicode=True),"")
  raise RuntimeError(f"{stream_name} returned {content_type}, not NDJSON: {str(sample)[:160]!r}")
 warned=False
 for raw in response.iter_lines(chunk_size=1,decode_unicode=True):
  if not raw:continue
  if isinstance(raw,bytes):raw=raw.decode("utf-8",errors="replace")
  line=raw.strip()
  if not line or line.startswith(":"):continue
  try:e=json.loads(line)
  except json.JSONDecodeError:
   if not warned:
    LOG.warning("Ignoring malformed line in %s stream: %r",stream_name,line[:160])
    warned=True
   continue
  if isinstance(e,dict):yield e

def _read_cgroup_int(path):
 try:return int(Path(path).read_text().strip())
 except (OSError,ValueError):return None

def allocated_vcpus():
 # cgroup v2 quota: cpu.max contains "quota period"; "max" means unlimited.
 try:
  parts=Path("/sys/fs/cgroup/cpu.max").read_text().strip().split()
  if len(parts)==2 and parts[0]!="max":
   quota,period=int(parts[0]),int(parts[1])
   if quota>0 and period>0:return quota/period
 except (OSError,ValueError):pass
 # cgroup v1 fallback.
 quota=_read_cgroup_int("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
 period=_read_cgroup_int("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
 if quota is not None and period and quota>0 and period>0:return quota/period
 # Respect CPU affinity if no quota is exposed.
 try:visible=len(os.sched_getaffinity(0))
 except (AttributeError,OSError):visible=os.cpu_count() or 2
 return max(1,visible)

def physical_core_count():
 # Railway vCPU quotas represent hardware threads: reserve 2 vCPUs per
 # physical-core equivalent, with a minimum of one Stockfish search thread.
 return max(1,min(1024,math.floor(allocated_vcpus()/2)))

def container_memory_bytes():
 # cgroup v2, then v1; never mistake the unlimited sentinel for a real limit.
 try:
  raw=Path("/sys/fs/cgroup/memory.max").read_text().strip()
  if raw!="max" and int(raw)>0:return int(raw)
 except (OSError,ValueError):pass
 limit=_read_cgroup_int("/sys/fs/cgroup/memory/memory.limit_in_bytes")
 if limit and 0<limit<=(1<<60):return limit
 try:return os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES")
 except (ValueError,OSError,AttributeError):return 512*1024*1024

def stockfish_hash_mb():
 # 35% of the container RAM limit leaves room for Python and OS/network buffers.
 return max(16,min(33554432,int(container_memory_bytes()*0.35/(1024*1024))))

SHADOWBOT_PROCESS=None
SHADOWBOT_LOCK=threading.Lock()
GAME_ELO={}
GAME_RATED={}
CURRENT_ENGINE_ELO=(False,3000)
MOVE_OVERHEAD_MS=max(150,min(300,int(os.environ.get("STOCKFISH_MOVE_OVERHEAD_MS","200"))))
THREADS_OVERRIDE=os.environ.get("STOCKFISH_THREADS","").strip()
HASH_OVERRIDE=os.environ.get("STOCKFISH_HASH_MB","").strip()
EVALFILE=os.environ.get("STOCKFISH_EVALFILE","").strip()

def _stop_shadowbot():
 global SHADOWBOT_PROCESS, CURRENT_ENGINE_ELO
 if SHADOWBOT_PROCESS is not None:
  try:SHADOWBOT_PROCESS.quit()
  except Exception:pass
  SHADOWBOT_PROCESS=None
  CURRENT_ENGINE_ELO=None

def _fallback_move(board):
 values={chess.PAWN:100,chess.KNIGHT:320,chess.BISHOP:335,
         chess.ROOK:500,chess.QUEEN:900,chess.KING:20000}
 moves=list(board.legal_moves)
 if not moves:return None
 def score(move):
  value=80 if board.gives_check(move) else 0
  if board.is_capture(move):
   victim=board.piece_at(move.to_square);attacker=board.piece_at(move.from_square)
   value+=10*(values.get(victim.piece_type,0) if victim else 100)
   value-=values.get(attacker.piece_type,0)//5 if attacker else 0
  if move.promotion:value+=values.get(move.promotion,0)
  return value
 move=max(moves,key=score)
 LOG.error("EMERGENCY fallback selected %s; Shadowbot C++ search unavailable",move.uci())
 return move

def _start_shadowbot_engine():
 global SHADOWBOT_PROCESS
 candidates=[]
 explicit=os.environ.get("SHADOWBOT_ENGINE_PATH","").strip()
 if explicit:candidates.append(explicit)
 candidates.extend(("build-shadowbot4/shadowbot4",ENGINE,"build/shadowbot"))
 exe=None
 for candidate in dict.fromkeys(candidates):
  resolved=shutil.which(candidate)
  if resolved is None and Path(candidate).is_file():
   resolved=str(Path(candidate).resolve())
  if resolved:
   exe=resolved
   break
 if exe is None:raise RuntimeError("Shadowbot C++ executable missing; checked: "+", ".join(candidates))
 SHADOWBOT_PROCESS=chess.engine.SimpleEngine.popen_uci(exe,timeout=30)
 # UPDATED: Size Hash from the container-safe RAM budget instead of a fixed 1024 MB ceiling.
 hash_budget_mb=stockfish_hash_mb()
 hash_mb=max(16,min(hash_budget_mb,int(HASH_OVERRIDE))) if HASH_OVERRIDE else hash_budget_mb
 # UPDATED: Use an explicit override when set; otherwise use the container-aware physical-core estimate.
 threads=1  # Shadowbot 4.0 deliberately advertises a single search thread.
 options={"Hash":hash_mb,"Threads":threads,"Move Overhead":MOVE_OVERHEAD_MS,"OwnBook":True,"BookFile":BOOK,
          "SyzygyPath":SYZYGY_PATH,"SyzygyProbeLimit":7,"SyzygyProbeDepth":1,"Syzygy50MoveRule":True,
          "BookDepth":BOOK_DEPTH,"UCI_LimitStrength":False,"UCI_Elo":3000}
 eval_weights_path=os.environ.get("SHADOWBOT_EVAL_WEIGHTS_PATH","eval-weights.json")
 if Path(eval_weights_path).is_file():
  options["EvalWeightsFile"]=str(Path(eval_weights_path).resolve())
 # Load the network produced by overnight training automatically when present.
 nnue_path=nnue_network_path()
 if nnue_path is not None:
  options["EvalFile"]=str(nnue_path.resolve())
 supported={name.lower():name for name in SHADOWBOT_PROCESS.options}
 configured={supported[k.lower()]:v for k,v in options.items() if k.lower() in supported}
 if configured:SHADOWBOT_PROCESS.configure(configured)
 LOG.info("Shadowbot C++ engine ready: Hash=%d MB, Threads=%d, Move Overhead=%d ms, book=%s, Syzygy=%s, NNUE=%s",
          hash_mb,threads,MOVE_OVERHEAD_MS,BOOK,SYZYGY_PATH,
          str(nnue_path) if nnue_path is not None else "not found (handcrafted fallback)")

def configure_elo_picker(limit_strength, elo=3000, game_id=None):
 """Apply Elo settings to the live UCI engine without changing standalone defaults."""
 global SHADOWBOT_PROCESS, CURRENT_ENGINE_ELO
 normalized=(bool(limit_strength),max(100,min(3000,int(elo))))
 if game_id is not None:
  GAME_ELO[game_id]=normalized
 with SHADOWBOT_LOCK:
  if SHADOWBOT_PROCESS is None:
   _start_shadowbot_engine()
  supported={name.lower():name for name in SHADOWBOT_PROCESS.options}
  settings={"UCI_LimitStrength":normalized[0],"UCI_Elo":normalized[1]}
  configured={supported[k.lower()]:v for k,v in settings.items() if k.lower() in supported}
  if len(configured)!=2:
   raise RuntimeError("Shadowbot engine does not advertise both Elo picker UCI options")
  SHADOWBOT_PROCESS.configure(configured)
  CURRENT_ENGINE_ELO=normalized

def run_shadowbot(board,state):
 global SHADOWBOT_PROCESS
 wtime=int(state.get("wtime",30000));btime=int(state.get("btime",30000))
 winc=int(state.get("winc",0));binc=int(state.get("binc",0))
 # UPDATED: Give Shadowbot a focused 3-second search budget on every
 # normal engine move, capped below the remaining clock to avoid flagging.
 # The C++ engine subtracts its configured move overhead before searching.
 remaining_seconds=max(0.0,(wtime if board.turn==chess.WHITE else btime)/1000.0)
 search_ms=adaptive_time_limit_ms(board,state,MOVE_OVERHEAD_MS)
 search_seconds=min(search_ms/1000.0,max(0.05,remaining_seconds-0.20))
 limit=chess.engine.Limit(time=search_seconds)
 with SHADOWBOT_LOCK:
  for attempt in range(2):
   try:
    if SHADOWBOT_PROCESS is None:
     _start_shadowbot_engine()
    # This entry point is reached only after the opening/tablebase policy
    # declines to supply a move, so mark the search as out-of-book.
    if "outofbook" in {name.lower() for name in SHADOWBOT_PROCESS.options}:
     SHADOWBOT_PROCESS.configure({"OutOfBook":True})
    desired=(bool(state.get("_elo_limit",False)),max(100,min(3000,int(state.get("_elo_value",3000)))))
    global CURRENT_ENGINE_ELO
    if desired!=CURRENT_ENGINE_ELO:
     supported={name.lower():name for name in SHADOWBOT_PROCESS.options}
     SHADOWBOT_PROCESS.configure({
      supported["uci_limitstrength"]:desired[0],
      supported["uci_elo"]:desired[1]
     })
     CURRENT_ENGINE_ELO=desired
    result=SHADOWBOT_PROCESS.play(board,limit)
    if result.move is None:raise RuntimeError("Shadowbot returned no move")
    if result.move not in board.legal_moves:raise RuntimeError("Shadowbot returned illegal move "+result.move.uci())
    LOG.info("Shadowbot C++ search plays %s",result.move.uci())
    return result.move
   except Exception:
    LOG.exception("Shadowbot C++ engine attempt %d/2 failed",attempt+1)
    _stop_shadowbot()
  return _fallback_move(board)

# UPDATED: Reject experience-book moves that lose too much engine evaluation.
# UPDATED: Skip book-verification searches in low-clock positions; let the timed C++ search move immediately.
def _experience_move_is_safe(board, move, remaining_ms=None):
 global SHADOWBOT_PROCESS
 if remaining_ms is not None and remaining_ms < 3000:
  LOG.info("Skipping experience verification with only %d ms remaining; using timed C++ search", remaining_ms)
  return False
 max_drop = max(100, int(os.environ.get("SHADOWBOT_BOOK_MAX_EVAL_DROP_CP", "250")))
 depth = max(2, min(8, int(os.environ.get("SHADOWBOT_BOOK_VERIFY_DEPTH", "4"))))
 with SHADOWBOT_LOCK:
  if SHADOWBOT_PROCESS is None:
   return False
  try:
   if "outofbook" in {name.lower() for name in SHADOWBOT_PROCESS.options}:
    SHADOWBOT_PROCESS.configure({"OutOfBook":False})
   before_info = SHADOWBOT_PROCESS.analyse(board, chess.engine.Limit(depth=depth))
   after_board = board.copy()
   after_board.push(move)
   after_info = SHADOWBOT_PROCESS.analyse(after_board, chess.engine.Limit(depth=depth))
   before_score = before_info["score"].pov(board.turn).score(mate_score=100000)
   after_score = after_info["score"].pov(board.turn).score(mate_score=100000)
   if before_score is None or after_score is None:
    return False
   drop = before_score - after_score
   if drop > max_drop:
    LOG.warning("Rejected experience-book move %s: engine eval dropped %d cp (limit %d)",
                move.uci(), drop, max_drop)
    return False
   return True
  except Exception:
   LOG.exception("Could not verify experience-book move quality; falling back to engine search")
   return False


def choose(b,state):
 # UPDATED: record source per game thread so only engine-vetted moves enter learning.
 _MOVE_CHOICE.source = "search"
 # One decision pipeline, with every candidate checked against the live board.
 legal=list(b.legal_moves)
 if not legal:return None
 if b.is_checkmate() or b.is_stalemate() or b.is_insufficient_material():
  return None
 if state.get("_elo_limit"):
  return run_shadowbot(b,state)

 # 1. Try the online tablebase first only when the moving side has safe clock
 # headroom. The endpoint may not support eight pieces; failures are harmless.
 remaining_ms=int(state.get("wtime" if b.turn==chess.WHITE else "btime",0) or 0)
 tb_move=get_online_tablebase_move(b, state)
 if tb_move in legal:
  LOG.info("Online seven-piece tablebase move: %s",tb_move.uci())
  _MOVE_CHOICE.source = "tablebase"
  return tb_move

 # 2. Honour the requested e4/e5 start only in the exact initial position.
 if b.turn==chess.WHITE and len(b.move_stack)==0 and b.board_fen()==chess.STARTING_BOARD_FEN:
  move=chess.Move.from_uci("e2e4")
  if move in legal:
   LOG.info("Opening policy selected e4")
   _MOVE_CHOICE.source = "opening-policy"
   return move
 if (b.turn==chess.BLACK and len(b.move_stack)==1
     and b.move_stack[0]==chess.Move.from_uci("e2e4")):
  move=chess.Move.from_uci("e7e5")
  if move in legal:
   LOG.info("Opening policy selected e5")
   _MOVE_CHOICE.source = "opening-policy"
   return move

 # 3. Rebel Polyglot book is used for the first two full moves only.
 # Missing/corrupt book entries fall through cleanly to the search engine.
 if len(b.move_stack)<BOOK_DEPTH*2 and b.occupied.bit_count()>7:
  try:
   with chess.polyglot.open_reader(BOOK) as reader:
    book_moves=[entry.move for entry in reader.find_all(b) if entry.move in legal]
   if book_moves:
    # UPDATED: FEN-to-WDL entries must pass confidence, safe-rate and engine checks.
    learned=learning_suggest_move(b, allowed_moves=book_moves)
    if learned in book_moves:
     if _experience_move_is_safe(b, learned, remaining_ms=remaining_ms):
      _MOVE_CHOICE.source = "experience"
      LOG.info("Verified FEN-to-WDL experience move: %s (ply=%d)",learned.uci(),len(b.move_stack))
      return learned
     LOG.info("Experience move failed engine quality check; using deep engine search")
     return run_shadowbot(b,state)
    # UPDATED: Existing records with weak confidence or a losing score must not
    # be bypassed by a different Polyglot move; hand the position to C++ search.
    if learning_has_position(b):
     LOG.info("Experience data exists but no move passed confidence/safety; using C++ search")
     return run_shadowbot(b,state)
    # Keep the original Polyglot fallback for positions with no FEN-to-WDL data.
    with chess.polyglot.open_reader(BOOK) as reader:
     book_move=reader.weighted_choice(b).move
    if book_move in legal:
     _MOVE_CHOICE.source = "polyglot"
     LOG.info("Rebel opening book move: %s (ply=%d)",book_move.uci(),len(b.move_stack))
     return book_move
  except (OSError,ValueError,IndexError):
   LOG.info("No usable Rebel book move; handing position to Shadowbot C++ search")

 # 4. Shadowbot C++ is the normal-play decision maker.
 # Historical win/loss counts are recorded for analysis, never allowed to
 # overrule a fresh engine search with a statistically weak learned move.
 return run_shadowbot(b,state)

def parse(fen,moves):
 b=chess.Board() if fen in ("","startpos") else chess.Board(fen)
 for u in moves.split():b.push_uci(u)
 return b
# Fun Lichess chat commands. These only send chat messages; they never affect move selection.
import random

FUN_QUOTES = [
 "Every grandmaster was once a beginner who kept playing.",
 "The best move is the one you can explain.",
 "A quiet move can make the loudest statement.",
 "Chess is 99% tactics... and 1% finding them."
]
FUN_FORTUNES = [
 "Your future contains a fork. Hopefully not a dinner fork.",
 "A brilliant combination is approaching. Keep your king safe.",
 "Beware the free pawn. It may have expensive consequences.",
 "Today is a good day to castle."
]
FUN_EVENTS = [
 "MINI-GAME: Name a piece. Shadowbot will defend it!",
 "CHESS FACT: Knights are the only pieces that can jump over others.",
 "PARTY MODE: *Shadowbot does a victory dance* \\o/",
 "TACTIC TIME: Can you spot a fork in your next game?"
]
FUN_ROASTS = [
 "That move was so mysterious even the analysis board asked for a hint. 😄",
 "Your pieces are playing hide-and-seek. I found the king!",
 "Nice try! Even my pawns are feeling confident."
]
FUN_COMPLIMENTS = [
 "Your patience over the board is impressive!",
 "You are building good chess instincts. Keep it up!",
 "That was a thoughtful move. Respect!"
]

EVAL_OVERRIDE_OWNER = "imgoodatchesslilbro"

def chat_command(gid, username, message, board=None, ply=0, room="player", rated=False):
    """Respond to supported chat commands in the same Lichess chat room."""
    room = room if room in ("player", "spectator") else "player"
    command = message.strip().split()[0].lower() if message.strip() else ""
    elo_command, elo_value = parse_elo_command(message, 0)
    action, policy_limit, policy_elo, policy_reply = elo_request_policy(rated, elo_command, elo_value)
    if action == "reject":
        reply = policy_reply
    elif elo_command == "help":
        reply = "Elo commands: !elo 100-3000 anytime in Casual games, !elo max for full power."
    elif elo_command == "max":
        try:
            configure_elo_picker(False, game_id=gid)
            reply = "Shadowbot unleashed at full power!"
        except Exception:
            LOG.exception("Could not enable full-strength mode")
            reply = "I couldn't change strength right now."
    elif elo_command == "number":
        try:
            configure_elo_picker(True, elo_value, game_id=gid)
            reply = f"Shadowbot set to {elo_value} Elo! Type !elo max for full power."
        except Exception:
            LOG.exception("Could not apply requested Elo")
            reply = "I couldn't change strength right now."
    elif elo_command == "expired":
        reply = "You can choose a custom Elo only during the first 4 plies. Type !elo max for full power."
    elif not command.startswith("/") and command not in ("!coin", "!eval", "!evaloverride"):
        return
    else:
        reply = None
    # Public evaluation requests never reveal engine information.
    if elo_command in ("help", "max", "number", "expired"):
        pass
    elif command == "!eval":
        reply = "I don't share that with my opponent. 😉"
    elif command == "!evaloverride":
        if username.casefold() != EVAL_OVERRIDE_OWNER.casefold():
            return
        if board is None:
            reply = "I can't read the current position yet. Try again in a moment."
        else:
            with SHADOWBOT_LOCK:
                try:
                    if SHADOWBOT_PROCESS is None:
                        _start_shadowbot_engine()
                    info = SHADOWBOT_PROCESS.analyse(board, chess.engine.Limit(depth=10))
                    score = info["score"].pov(chess.WHITE)
                    cp = score.score(mate_score=100000)
                    if score.is_mate():
                        value = f"mate in {abs(score.mate())}"
                        if score.mate() < 0:
                            value = "-" + value
                    else:
                        value = f"{cp / 100:+.2f}"
                    reply = f"Shadowbot evaluation (White's perspective): {value}"
                except Exception:
                    LOG.exception("Owner evaluation override failed")
                    reply = "I couldn't calculate the evaluation just now."
    # UPDATED: Support the requested plain-text coin command as well as slash commands.
    elif command == "!coin":
        reply = random.choice(("🪙 Heads!", "🪙 Tails!"))
    elif elo_command is None:
        reply = None
    replies = {
        "/shadow": f"I'm Shadowbot 3.0 — an independent C++ chess engine. Ready to play, {username}!",
        "/power": "POWER STATUS: C++ search engine online | opening book enabled | Syzygy endgames enabled when available.",
        "/roast": random.choice(FUN_ROASTS),
        "/compliment": random.choice(FUN_COMPLIMENTS),
        "/fortune": random.choice(FUN_FORTUNES),
        "/challenge": f"Friendly challenge, {username}! Try to beat me with your best chess. ♟️",
        "/dance": "  \\o/   \n   |    \n  / \\   SHADOWBOT DANCE MODE!",
        "/quote": random.choice(FUN_QUOTES),
        "/evolve": "✨ EVOLUTION ANIMATION ✨  Shadowbot 3.0 -> Shadowbot 3.1 -> ???  (just for fun; no engine settings changed)",
        "/havefun": random.choice(FUN_EVENTS + FUN_ROASTS + FUN_QUOTES),
    }
    if command == "/help":
        reply = (f"Welcome to the Shadow Dojos {username}!\n"
                 "Fun commands: /shadow /power /roast /compliment /fortune /challenge "
                 "/dance /quote /evolve /havefun and !coin\n"
                 "Use /help any time to see this list.")
    elif command.startswith("/"):
        reply = replies.get(command)
    if reply:
        try:
            post(f"/api/bot/game/{gid}/chat", data={"room": room, "text": reply})
            LOG.info("Chat command %s answered for %s in game %s", command, username, gid)
        except Exception:
            LOG.exception("Could not send chat command reply: game=%s command=%s", gid, command)

def game(gid,botid):
 with LOCK:
  if gid in ACTIVE:
   LOG.warning("Ignoring duplicate gameStart for %s",gid)
   return
  ACTIVE.add(gid)
 try:
  LOG.info("Opening game stream: %s",gid)
  with S.get(f"{API}/api/bot/game/stream/{gid}",stream=True,timeout=(20,90)) as r:
   r.raise_for_status()
   LOG.info("Game stream connected: game=%s HTTP=%s content-type=%s",
            gid,r.status_code,r.headers.get("Content-Type","unknown"))
   fen="startpos";color=None;last=-1;training_positions=[];hello_sent=False;current_board=chess.Board();opponent_name="unknown";speed="unknown";opponent_moves=[];audit_positions=[];last_opponent_ply=-1
   for e in iter_json_events(r,f"game {gid}"):
    event_type=e.get("type")
    if event_type=="chatLine":
     chat=(e.get("room") or "player").lower()
     username=(e.get("username") or "").strip()
     message=(e.get("text") or "")
     if username and username.casefold()!=botid.casefold() and chat in ("player","spectator"):
      LOG.info("Received Lichess chat line: game=%s room=%s user=%s text=%r ply=%d", gid,chat,username,message,len(current_board.move_stack))
      chat_command(gid,username,message,current_board,len(current_board.move_stack),room=chat,rated=GAME_RATED.get(gid,False))
     continue
    if event_type=="gameFull":
     fen=e.get("initialFen","startpos")
     w=(e.get("white") or {}).get("id","").lower()
     black=(e.get("black") or {}).get("id","").lower()
     if botid.lower()==w:color=chess.WHITE
     elif botid.lower()==black:color=chess.BLACK
     else:
      raise RuntimeError(f"Bot account {botid} is not a player in game {gid}")
     st=e.get("state") or {}
     rated=bool(e.get("rated",False))
     GAME_RATED[gid]=rated
     opponent=(e.get("black") or {}) if color==chess.WHITE else (e.get("white") or {})
     opponent_name=opponent.get("name") or opponent.get("id") or "opponent"
     is_bot=(opponent.get("title") or "").upper()=="BOT"
     speed=e.get("speed") or e.get("perf") or "blitz"
     # Maximum playing strength is the default for every opponent.
     # Lower Elo is an explicit opt-in through the in-game !elo command.
     initial_limit,initial_elo=elo_settings_for_game(rated)
     configure_elo_picker(initial_limit,initial_elo,game_id=gid)
     if rated:
      welcome=RATED_ELO_REPLY
     else:
      welcome="Shadowbot is playing at maximum strength by default. In Casual games, type !elo 100-3000 anytime to lower its strength, or !elo max for full power."
     active_elo="maximum strength"
     try:
      post(f"/api/bot/game/{gid}/chat",data={"room":"player","text":welcome})
      hello_sent=True
     except Exception:
      LOG.exception("Could not send Elo picker welcome: game=%s",gid)
     LOG.info("Game ready: game=%s bot_color=%s opponent=%s elo=%s",
              gid,"white" if color==chess.WHITE else "black",opponent_name,active_elo)
    elif event_type=="gameState":
     st=e
    else:
     continue
    if st.get("status") not in (None,"started"):
     LOG.info("Game ended: game=%s status=%s",gid,st.get("status"))
     winner=st.get("winner")
     result=("draw" if winner is None and st.get("status")=="draw" else
             "win" if winner is not None and (winner=="white")==(color==chess.WHITE) else
             "loss" if winner is not None else None)
     if result is not None:
      try:record_game(training_positions,result)
      except Exception:LOG.exception("Could not save completed-game learning data")
      try:
       final_board=parse(fen,st.get("moves",""))
       tactical=[]
       with SHADOWBOT_LOCK:
        if SHADOWBOT_PROCESS is not None:
         tactical=detect_tactical_drops(SHADOWBOT_PROCESS,audit_positions,color,depth=4,threshold_cp=180)
       record_game_insights(opponent_name,result,speed,opening_key(final_board),opponent_moves,
                            len(final_board.move_stack),tactical)
      except Exception:
       LOG.exception("Could not save post-game analysis and opponent profile")
     else:
      LOG.info("Not training from game without a decisive/draw result: %s",st.get("status"))
     break
    moves=st.get("moves","")
    n=len(moves.split())
    if color is None or n==last:
     continue
    b=parse(fen,moves)
    current_board=b.copy()
    if b.turn != color and b.move_stack and n != last_opponent_ply:
     prior=b.copy(); reply_move=prior.pop()
     opponent_moves.append({"capture":prior.is_capture(reply_move),"check":prior.gives_check(reply_move),
                            "castle":prior.is_castling(reply_move)})
     last_opponent_ply=n
    elo_limit,elo_value=GAME_ELO.get(gid,(False,3000))
    if GAME_RATED.get(gid,False):
     elo_limit,elo_value=False,3000
     GAME_ELO[gid]=(False,3000)
    st["_elo_limit"]=elo_limit
    st["_elo_value"]=elo_value
    last=n
    if b.turn!=color:
     continue
    # UPDATED: Do not voluntarily claim threefold repetition. Repeated
    # Bongcloud/king-shuffle positions can occur during a playable game; keep
    # making legal moves instead. Still claim a valid 50-move-rule draw.
    if b.can_claim_fifty_moves():
     try:
      post(f"/api/bot/game/{gid}/claim-draw")
      LOG.info("Claimed available 50-move-rule draw: game=%s", gid)
      continue
     except requests.RequestException:
      LOG.exception("50-move draw claim failed; continuing with a legal move: game=%s", gid)

    # UPDATED: Only skip positions that are actually terminal without a claim.
    if b.is_game_over(claim_draw=False):
     LOG.info("No move needed: game=%s position is terminal (%s)",gid,b.result(claim_draw=False))
     continue
    LOG.info("Thinking: game=%s ply=%d legal_moves=%d engine_search_target=3s",gid,n,len(list(b.legal_moves)))
    try:
     m=choose(b,st)
     if m is None:
      LOG.error("Engine returned no move: game=%s ply=%d fen=%s",gid,n,b.fen())
      continue
     if m not in b.legal_moves:
      raise RuntimeError("Selected move is illegal: "+m.uci())
     LOG.info("Playing: game=%s move=%s",gid,m.uci())
     # UPDATED: Submit the move immediately. Live-game learning must never run
     # extra engine searches before the opponent receives Shadowbot's move.
     post(f"/api/bot/game/{gid}/move/{m.uci()}")
     after_board=b.copy();after_board.push(m)
     audit_positions.append((n+1,b.copy(),m.uci(),after_board))
     LOG.info("Move submitted: game=%s move=%s",gid,m.uci())
     source = getattr(_MOVE_CHOICE, "source", "search")
     if source in ("search", "tablebase", "experience"):
      # UPDATED: Record the engine-selected position without running two
      # additional depth-limited analyses on the live game critical path.
      training_positions.append((b.fen(),m.uci()))
     else:
      LOG.info("Not reinforcing unverified %s move %s",source,m.uci())
     # UPDATED: Send the welcome after the first move, when Lichess chat is ready.
     if not hello_sent:
      try:
       post(f"/api/bot/game/{gid}/chat", data={
        "room": "player", "text": "Hello! I'm Shadowbot 3.0. Good luck and have fun! ♟️"
       })
       hello_sent=True
       LOG.info("Sent first-move welcome: game=%s",gid)
      except Exception:
       LOG.exception("Could not send first-move welcome: game=%s",gid)
    except Exception:
     LOG.exception("Move failed: game=%s ply=%d",gid,n)
     break
 except Exception:
  LOG.exception("Game worker stopped: game=%s",gid)
 finally:
  GAME_ELO.pop(gid,None)
  GAME_RATED.pop(gid,None)
  with LOCK:ACTIVE.discard(gid)
# UPDATED: Training ladder. Move to the next opponent only when the current
# opponent explicitly declines; accepted games are handled by the normal game
# stream and recorded by record_game() when they finish.
CHALLENGE_OPPONENTS = [
    name.strip() for name in os.environ.get(
        "SHADOWBOT_TRAINING_OPPONENTS", "maia9,littleply,maia5"
    ).split(",") if name.strip()
]
CHALLENGE_INTERVAL = max(60, int(os.environ.get("SHADOWBOT_CHALLENGE_INTERVAL_SECONDS", "1800")))
CHALLENGE_CLOCK = max(60, int(os.environ.get("SHADOWBOT_CHALLENGE_CLOCK_SECONDS", "900")))
CHALLENGE_INCREMENT = max(0, int(os.environ.get("SHADOWBOT_CHALLENGE_INCREMENT_SECONDS", "10")))
CHALLENGE_RESPONSE_TIMEOUT = max(60, int(os.environ.get("SHADOWBOT_CHALLENGE_RESPONSE_TIMEOUT_SECONDS", "1800")))


def challenge_request_data():
    """Return the standard rated challenge payload used for every outgoing challenge."""
    return {
        "rated": "true",
        "variant": "standard",
        "color": "random",
        "clock.limit": str(CHALLENGE_CLOCK),
        "clock.increment": str(CHALLENGE_INCREMENT),
        "keepAliveStream": "true",
    }


def should_accept_challenge(challenge):
    """Accept standard rated or casual games with a real-time clock of at least 60 seconds."""
    if not isinstance(challenge, dict):
        return False
    variant_info = challenge.get("variant") or {}
    variant = variant_info.get("key") if isinstance(variant_info, dict) else variant_info
    time_control = challenge.get("timeControl") or {}
    if not isinstance(time_control, dict):
        return False
    try:
        limit = int(time_control.get("limit") or 0)
    except (TypeError, ValueError):
        return False
    return variant == "standard" and limit >= 60


def challenge_opponent(username):
    """Create a rated challenge and wait for its streamed status."""
    response = S.post(
        f"{API}/api/challenge/{username}",
        data=challenge_request_data(),
        stream=True,
        timeout=(20, CHALLENGE_RESPONSE_TIMEOUT),
    )
    try:
        response.raise_for_status()
        for raw in response.iter_lines(chunk_size=1, decode_unicode=True):
            if not raw:
                continue
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="replace")
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                LOG.warning("Ignoring malformed challenge status from %s: %r", username, raw[:160])
                continue
            if not isinstance(event, dict):
                continue

            challenge = event.get("challenge")
            if not isinstance(challenge, dict):
                challenge = event.get("done") if isinstance(event.get("done"), dict) else event
            status = str(challenge.get("status") or event.get("status") or "").lower()
            challenge_id = challenge.get("id") or event.get("id")
            LOG.info("Challenge status: opponent=%s id=%s status=%s",
                     username, challenge_id or "unknown", status or "pending")

            if status == "accepted":
                return "accepted"
            if status == "declined":
                return "declined"
            if status in ("canceled", "cancelled"):
                return "canceled"
            if status == "offline":
                return "offline"
        LOG.warning("Challenge status stream ended without a final status: opponent=%s", username)
        return "unknown"
    finally:
        response.close()


def challenge_scheduler(botid):
    # Wait one interval after startup; one training ladder is run at a time.
    while True:
        time.sleep(CHALLENGE_INTERVAL)
        if not CHALLENGE_OPPONENTS:
            continue
        if any(name.casefold() == botid.casefold() for name in CHALLENGE_OPPONENTS):
            LOG.error("Training opponent list contains the bot's own username; skipping cycle")
            continue
        with LOCK:
            active_games = len(ACTIVE)
        if active_games:
            LOG.info("Skipping training challenge ladder: %d game(s) already active", active_games)
            continue

        for opponent in CHALLENGE_OPPONENTS:
            with LOCK:
                if ACTIVE:
                    LOG.info("Stopping training ladder: a game became active")
                    break
            try:
                LOG.info("Sending rated training challenge to %s", opponent)
                status = challenge_opponent(opponent)
            except requests.HTTPError as ex:
                code = ex.response.status_code if ex.response is not None else "unknown"
                LOG.warning("Challenge to %s failed (HTTP %s): %s", opponent, code, ex)
                if code == 429:
                    LOG.warning("Lichess rate limited challenges; pausing for 60 seconds")
                    time.sleep(60)
                break
            except (requests.RequestException, ValueError, TypeError):
                LOG.exception("Could not complete challenge to %s", opponent)
                break

            if status == "declined":
                LOG.info("%s declined; moving to the next training opponent", opponent)
                continue
            if status == "accepted":
                LOG.info("%s accepted; game will be handled by the normal training pipeline", opponent)
                break
            if status == "offline":
                LOG.info("%s is offline; stopping this ladder without repeatedly challenging", opponent)
                break
            LOG.info("Challenge to %s ended with status=%s; stopping ladder", opponent, status)
            break

def main():
 prepare_book()
 LOG.info("LICHESS_TOKEN startup check: present=%s", bool(TOKEN))
 # UPDATED: Report the actual RAM-budgeted hash target; no legacy 1024 MB cap.
 nnue_path=nnue_network_path()
 LOG.info("Performance profile: quota=%.2f vCPUs, engine=Shadowbot C++, hash=%s MB, threads=%s, evaluator=%s",
          allocated_vcpus(),HASH_OVERRIDE or stockfish_hash_mb(),THREADS_OVERRIDE or physical_core_count(),
          str(nnue_path) if nnue_path is not None else "handcrafted fallback")
 # Verify the exact OAuth scopes: /api/account proves identity, not Bot API permission.
 scope_response=S.post(f"{API}/api/token/test",data=TOKEN,
                       headers={"Content-Type":"text/plain"},timeout=20)
 scope_response.raise_for_status()
 scope_data=scope_response.json()
 token_info=scope_data.get(TOKEN)
 if token_info is None and len(scope_data)==1:
  token_info=next(iter(scope_data.values()))
 if not isinstance(token_info,dict):
  raise SystemExit("Lichess could not verify the configured token with /api/token/test. Check GitHub secret LICHESS_TOKEN.")
 scopes=set(filter(None,str(token_info.get("scopes","")).split(",")))
 LOG.info("Lichess token scopes verified: %s",", ".join(sorted(scopes)) or "(none)")
 if "bot:play" not in scopes:
  raise SystemExit("This token is valid but missing bot:play. Create a Lichess token with 'Play games with the bot API' enabled, then update GitHub secret LICHESS_TOKEN.")
 p=S.get(f"{API}/api/account",timeout=20)
 if p.status_code == 401:
  raise SystemExit("Lichess rejected GitHub secret LICHESS_TOKEN (HTTP 401). Replace it with a fresh Lichess BOT token.")
 p.raise_for_status()
 a=p.json()
 if a.get("title") != "BOT":
  raise SystemExit(f"Lichess account authentication succeeded, but this token belongs to a non-BOT account (title={a.get('title')!r}). Create a Lichess BOT account/token and update Railway.")
 bid=a["id"]
 LOG.info("Training challenge ladder: opponents=%s interval=%ss clock=%s+%s",
          ",".join(CHALLENGE_OPPONENTS), CHALLENGE_INTERVAL, CHALLENGE_CLOCK, CHALLENGE_INCREMENT)
 # PRIORITY: connect the live Lichess event stream before starting optional workers.
 # This makes challenge scheduling and self-play strictly secondary to bot availability.
 retry_delay=2
 background_workers_started=False
 LOG.info("Lichess authentication OK: account=%s title=BOT; prioritising live event listener; engine=Shadowbot C++ with Fathom; Rebel book=%s; local Syzygy=%s (5 pieces); remote API up to %d pieces",
          a.get("username",bid),BOOK,SYZYGY_PATH,SYZYGY_MAX_PIECES)
 while True:
  try:
   with S.get(f"{API}/api/stream/event",stream=True,timeout=(20,90)) as stream:
    stream.raise_for_status()
    stream_started=time.monotonic()
    event_count=0
    LOG.info("Connected to Lichess event stream: HTTP %s, %s; live bot listener is active",
             stream.status_code,stream.headers.get("Content-Type","unknown content type"))
    if not background_workers_started:
     # Optional workloads start only after the primary bot event stream is live.
     threading.Thread(target=challenge_scheduler,args=(bid,),daemon=True,name="shadowbot-challenge-scheduler").start()
     if SELFPLAY_ENABLED:
      threading.Thread(target=selfplay_scheduler,args=(ENGINE,ACTIVE,LOCK),daemon=True,name="shadowbot-selfplay").start()
      LOG.info("Challenge scheduler + idle self-play started after the live event stream.")
     else:
      LOG.info("Challenge scheduler started; idle self-play is disabled (SHADOWBOT_SELFPLAY=0).")
     background_workers_started=True
    for e in iter_json_events(stream,"event"):
     event_count+=1
     retry_delay=2
     k=e.get("type")
     if k=="challenge":
      c=e.get("challenge",{});cid=c.get("id");tc=c.get("timeControl") or {}
      variant=(c.get("variant") or {}).get("key")
      rated=c.get("rated",False);limit=tc.get("limit") or 0
      if should_accept_challenge(c):
       LOG.info("Accepting challenge: id=%s variant=%s rated=%s limit=%s",
                cid,variant,rated,limit)
       post(f"/api/challenge/{cid}/accept")
      elif cid:
       LOG.info("Declining challenge: id=%s variant=%s rated=%s limit=%s",
                cid,variant,rated,limit)
       post(f"/api/challenge/{cid}/decline")
     elif k=="gameStart":
      gid=(e.get("game") or {}).get("id")
      if gid:
       LOG.info("Game started: %s",gid)
       threading.Thread(target=game,args=(gid,bid),daemon=True).start()
    # A clean EOF is still a disconnect. Back off instead of immediately
    # reopening the event stream and creating a rapid reconnect loop.
    LOG.warning("Lichess event stream ended cleanly after %.2fs (%d event(s)); reconnecting in %ss",
                time.monotonic()-stream_started,event_count,retry_delay)
    time.sleep(retry_delay)
    retry_delay=min(retry_delay*2,60)
  except Exception as ex:
   LOG.exception("Lichess event stream disconnected: %s; retrying in %ss",ex,retry_delay)
   time.sleep(retry_delay);retry_delay=min(retry_delay*2,60)
if __name__=="__main__":
 logging.basicConfig(level=os.environ.get("LOG_LEVEL","INFO"),format="%(asctime)s %(levelname)s %(message)s");main()
