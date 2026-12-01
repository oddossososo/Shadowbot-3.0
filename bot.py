#!/usr/bin/env python3
"""Lichess controller with a layered, legality-first move-selection pipeline."""
import json,logging,math,os,shutil,subprocess,threading,time
from pathlib import Path
import chess, chess.engine, chess.polyglot, requests
from learning import record_game, suggest_move as learning_suggest_move
API="https://lichess.org"
raw_token=os.environ.get("LICHESS_TOKEN", "").strip().strip('"').strip("'").strip()
if raw_token.lower().startswith("bearer "):raw_token=raw_token[7:].strip()
TOKEN="".join(raw_token.split())
if not TOKEN:raise SystemExit("LICHESS_TOKEN is missing or blank. Set the raw Lichess BOT token in Railway > Marlin-2.0 > Variables.")
if any(ord(ch)<33 or ord(ch)>126 for ch in TOKEN):raise SystemExit("LICHESS_TOKEN contains invalid whitespace, non-ASCII, or control characters. Set the raw token in Railway without quotes or a Bearer prefix.")
ENGINE=os.environ.get("SHADOWBOT_ENGINE_PATH",os.environ.get("MARLIN_ENGINE_PATH","build/shadowbot"))
STOCKFISH=os.environ.get("STOCKFISH_ENGINE_PATH","/app/stockfish/src/stockfish")
BOOK=os.environ.get("SHADOWBOT_BOOK_PATH",os.environ.get("MARLIN_BOOK_PATH","book.bin"))
SYZYGY_MAX_PIECES=7
SYZYGY_CACHE_TTL=max(30,int(os.environ.get("SHADOWBOT_SYZYGY_CACHE_TTL","3600")))
SYZYGY_CACHE={};SYZYGY_CACHE_LOCK=threading.Lock()
S=requests.Session();S.headers.update({"Authorization":f"Bearer {TOKEN}","User-Agent":"Shadowbot 3.0 chess bot","Accept":"application/x-ndjson"})
LOG=logging.getLogger("shadowbot");ACTIVE=set();LOCK=threading.Lock()
def post(path, data=None):
 r=S.post(f"{API}{path}",data=data,timeout=20);r.raise_for_status();return r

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

def get_online_tablebase_move(board):
 # Exact Lichess Syzygy results, cached by FEN to avoid repeat API calls.
 if board.occupied.bit_count() > SYZYGY_MAX_PIECES:
  return None
 key=board.fen()
 now=time.monotonic()
 with SYZYGY_CACHE_LOCK:
  cached=SYZYGY_CACHE.get(key)
  if cached and now-cached[0]<SYZYGY_CACHE_TTL:
   try:
    move=chess.Move.from_uci(cached[1]) if cached[1] else None
    return move if move in board.legal_moves else None
   except ValueError:
    return None
 try:
  response=None
  for attempt in range(2):
   try:
    response=requests.get("https://tablebase.lichess.ovh/standard",params={"fen":key},timeout=(2,5))
    response.raise_for_status()
    break
   except requests.RequestException:
    if attempt:raise
    time.sleep(0.25)
  data=response.json()
  if data.get("category")=="unknown":
   with SYZYGY_CACHE_LOCK:SYZYGY_CACHE[key]=(now,None)
   return None
  # Rank tablebase categories from the side-to-move perspective.
  rank={"win":5,"cursed-win":4,"draw":3,"blessed-loss":2,"loss":1}
  candidates=[]
  for item in data.get("moves",[]):
   uci=item.get("uci")
   if not uci:continue
   try:move=chess.Move.from_uci(uci)
   except ValueError:continue
   if move in board.legal_moves:
    candidates.append((rank.get(item.get("category","unknown"),0),item.get("dtz"),move))
  if not candidates:
   with SYZYGY_CACHE_LOCK:SYZYGY_CACHE[key]=(now,None)
   return None
  best_rank=max(x[0] for x in candidates)
  best=[x for x in candidates if x[0]==best_rank]
  if best_rank>=4:
   chosen=min(best,key=lambda x:abs(x[1]) if isinstance(x[1],int) else 10**9)
  elif best_rank<=2:
   chosen=max(best,key=lambda x:abs(x[1]) if isinstance(x[1],int) else -1)
  else:
   chosen=best[0]
  move=chosen[2]
  with SYZYGY_CACHE_LOCK:
   SYZYGY_CACHE[key]=(now,move.uci())
   if len(SYZYGY_CACHE)>5000:
    SYZYGY_CACHE.pop(min(SYZYGY_CACHE,key=lambda k:SYZYGY_CACHE[k][0]),None)
  return move
 except (requests.RequestException,ValueError,KeyError,TypeError,chess.InvalidMoveError):
  LOG.warning("Online tablebase lookup failed; using Stockfish NNUE",exc_info=True)
 return None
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

STOCKFISH_ENGINE=None
STOCKFISH_LOCK=threading.Lock()
MOVE_OVERHEAD_MS=max(150,min(300,int(os.environ.get("STOCKFISH_MOVE_OVERHEAD_MS","200"))))
THREADS_OVERRIDE=os.environ.get("STOCKFISH_THREADS","").strip()
HASH_OVERRIDE=os.environ.get("STOCKFISH_HASH_MB","").strip()
EVALFILE=os.environ.get("STOCKFISH_EVALFILE","").strip()

def _stop_stockfish():
 global STOCKFISH_ENGINE
 if STOCKFISH_ENGINE is not None:
  try:STOCKFISH_ENGINE.quit()
  except Exception:pass
  STOCKFISH_ENGINE=None

def _fallback_move(board):
 # Last-resort legal move if the external engine cannot be restarted.
 # Prefer checks, promotions, and profitable captures over arbitrary moves.
 values={chess.PAWN:100,chess.KNIGHT:320,chess.BISHOP:335,
         chess.ROOK:500,chess.QUEEN:900,chess.KING:20000}
 moves=list(board.legal_moves)
 if not moves:return None
 def score(move):
  value=0
  if board.gives_check(move):value+=80
  if board.is_capture(move):
   victim=board.piece_at(move.to_square)
   attacker=board.piece_at(move.from_square)
   value+=10*(values.get(victim.piece_type,0) if victim else 100)
   value-=values.get(attacker.piece_type,0)//5 if attacker else 0
  if move.promotion:value+=values.get(move.promotion,0)
  return value
 move=max(moves,key=score)
 LOG.error("EMERGENCY fallback selected %s; Stockfish search unavailable",move.uci())
 return move

def run_stockfish(board,state):
 global STOCKFISH_ENGINE
 wtime=int(state.get("wtime",30000));btime=int(state.get("btime",30000))
 winc=int(state.get("winc",0));binc=int(state.get("binc",0))
 limit=chess.engine.Limit(white_clock=max(0,wtime/1000),black_clock=max(0,btime/1000),
                          white_inc=max(0,winc/1000),black_inc=max(0,binc/1000))
 # Reuse the NNUE process. If it crashes, restart it once rather than
 # abandoning the game; the lock prevents concurrent games sharing it.
 with STOCKFISH_LOCK:
  for attempt in range(2):
   try:
    if STOCKFISH_ENGINE is None:
     exe=shutil.which(STOCKFISH)
     if exe is None and Path(STOCKFISH).is_file():exe=str(Path(STOCKFISH).resolve())
     if exe is None:raise RuntimeError("Stockfish executable missing: "+STOCKFISH)
     STOCKFISH_ENGINE=chess.engine.SimpleEngine.popen_uci(exe,timeout=30)
     threads=max(1,min(1024,int(THREADS_OVERRIDE))) if THREADS_OVERRIDE else physical_core_count()
     hash_mb=max(16,min(33554432,int(HASH_OVERRIDE))) if HASH_OVERRIDE else stockfish_hash_mb()
     options={"Threads":threads,"Hash":hash_mb,"Move Overhead":MOVE_OVERHEAD_MS}
     if EVALFILE and "EvalFile" in STOCKFISH_ENGINE.options:
      options["EvalFile"]=EVALFILE
     STOCKFISH_ENGINE.configure(options)
     LOG.info("Stockfish NNUE/Lazy SMP ready: Threads=%d (quota %.2f vCPUs), Hash=%d MB, Move Overhead=%d ms, EvalFile=%s",
              threads,allocated_vcpus(),hash_mb,MOVE_OVERHEAD_MS,EVALFILE or "Stockfish bundled default")
    result=STOCKFISH_ENGINE.play(board,limit)
    if result.move is None:raise RuntimeError("Stockfish returned no move")
    if result.move not in board.legal_moves:raise RuntimeError("Stockfish returned illegal move "+result.move.uci())
    LOG.info("Stockfish search plays %s",result.move.uci())
    return result.move
   except Exception:
    LOG.exception("Stockfish attempt %d/2 failed",attempt+1)
    _stop_stockfish()
  return _fallback_move(board)

def choose(b,state):
 # One decision pipeline, with every candidate checked against the live board.
 legal=list(b.legal_moves)
 if not legal:return None
 if b.is_checkmate() or b.is_stalemate() or b.is_insufficient_material():
  return None

 # 1. Honour the requested e4/e5 start only in the exact initial position.
 if b.turn==chess.WHITE and len(b.move_stack)==0 and b.board_fen()==chess.STARTING_BOARD_FEN:
  move=chess.Move.from_uci("e2e4")
  if move in legal:
   LOG.info("Opening policy selected e4")
   return move
 if (b.turn==chess.BLACK and len(b.move_stack)==1
     and b.move_stack[0]==chess.Move.from_uci("e2e4")):
  move=chess.Move.from_uci("e7e5")
  if move in legal:
   LOG.info("Opening policy selected e5")
   return move

 # 2. Exact Syzygy results take priority in positions with seven pieces or fewer.
 if b.occupied.bit_count()<=SYZYGY_MAX_PIECES:
  tb_move=get_online_tablebase_move(b)
  if tb_move in legal:
   LOG.info("Syzygy exact endgame move: %s",tb_move.uci())
   return tb_move

 # 3. Komodo Polyglot book is used for the first two full moves only.
 # Missing/corrupt book entries fall through cleanly to the search engine.
 if len(b.move_stack)<4 and b.occupied.bit_count()>7:
  try:
   with chess.polyglot.open_reader(BOOK) as reader:
    book_moves=[entry.move for entry in reader.find_all(b) if entry.move in legal]
   if book_moves:
    # Use proven game outcomes only to break ties among legal book moves.
    learned=learning_suggest_move(b)
    if learned in book_moves:
     book_move=learned
     LOG.info("Learned Komodo book preference: %s (ply=%d)",book_move.uci(),len(b.move_stack))
    else:
     with chess.polyglot.open_reader(BOOK) as reader:
      book_move=reader.weighted_choice(b).move
    if book_move in legal:
     LOG.info("Komodo opening book move: %s (ply=%d)",book_move.uci(),len(b.move_stack))
     return book_move
  except (OSError,ValueError,IndexError,chess.polyglot.PolyglotError):
   LOG.info("No usable Komodo book move; handing position to Stockfish")

 # 4. Stockfish NNUE is the sole normal-play decision maker.
 # Historical win/loss counts are recorded for analysis, never allowed to
 # overrule a fresh engine search with a statistically weak learned move.
 return run_stockfish(b,state)

def parse(fen,moves):
 b=chess.Board() if fen in ("","startpos") else chess.Board(fen)
 for u in moves.split():b.push_uci(u)
 return b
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
   fen="startpos";color=None;last=-1;training_positions=[]
   for e in iter_json_events(r,f"game {gid}"):
    event_type=e.get("type")
    if event_type=="gameFull":
     fen=e.get("initialFen","startpos")
     w=(e.get("white") or {}).get("id","").lower()
     black=(e.get("black") or {}).get("id","").lower()
     if botid.lower()==w:color=chess.WHITE
     elif botid.lower()==black:color=chess.BLACK
     else:
      raise RuntimeError(f"Bot account {botid} is not a player in game {gid}")
     st=e.get("state") or {}
     LOG.info("Game ready: game=%s bot_color=%s opponent=%s",
              gid,"white" if color==chess.WHITE else "black",
              (e.get("black") or {}).get("name") if color==chess.WHITE else (e.get("white") or {}).get("name"))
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
     else:
      LOG.info("Not training from game without a decisive/draw result: %s",st.get("status"))
     break
    moves=st.get("moves","")
    n=len(moves.split())
    if color is None or n==last:
     continue
    b=parse(fen,moves)
    last=n
    if b.turn!=color:
     continue
    if b.is_game_over(claim_draw=True):
     LOG.info("No move needed: game=%s position is already over",gid)
     continue
    LOG.info("Thinking: game=%s ply=%d legal_moves=%d",gid,n,len(list(b.legal_moves)))
    try:
     m=choose(b,st)
     if m is None:
      LOG.error("Engine returned no move: game=%s ply=%d fen=%s",gid,n,b.fen())
      continue
     if m not in b.legal_moves:
      raise RuntimeError("Selected move is illegal: "+m.uci())
     LOG.info("Playing: game=%s move=%s",gid,m.uci())
     training_positions.append((b.fen(),m.uci()))
     post(f"/api/bot/game/{gid}/move/{m.uci()}")
     LOG.info("Move submitted: game=%s move=%s",gid,m.uci())
    except Exception:
     LOG.exception("Move failed: game=%s ply=%d",gid,n)
     break
 except Exception:
  LOG.exception("Game worker stopped: game=%s",gid)
 finally:
  with LOCK:ACTIVE.discard(gid)
CHALLENGE_USER=os.environ.get("SHADOWBOT_CHALLENGE_USER","Maia9").strip()
CHALLENGE_INTERVAL=max(60,int(os.environ.get("SHADOWBOT_CHALLENGE_INTERVAL_SECONDS","1800")))
CHALLENGE_CLOCK=max(60,int(os.environ.get("SHADOWBOT_CHALLENGE_CLOCK_SECONDS","900")))
CHALLENGE_INCREMENT=max(0,int(os.environ.get("SHADOWBOT_CHALLENGE_INCREMENT_SECONDS","10")))

def challenge_scheduler(botid):
 # Wait one full interval after startup, then challenge on a 30-minute cadence.
 while True:
  time.sleep(CHALLENGE_INTERVAL)
  if not CHALLENGE_USER:
   continue
  if CHALLENGE_USER.casefold()==botid.casefold():
   LOG.error("Challenge target is the bot's own username; skipping")
   continue
  with LOCK:
   active_games=len(ACTIVE)
  if active_games:
   LOG.info("Skipping scheduled challenge to %s: %d game(s) already active",
            CHALLENGE_USER,active_games)
   continue
  try:
   LOG.info("Sending scheduled casual challenge to %s (every %ss)",
            CHALLENGE_USER,CHALLENGE_INTERVAL)
   response=post(f"/api/challenge/{CHALLENGE_USER}",data={
    "rated":"false",
    "variant":"standard",
    "color":"random",
    "clock.limit":str(CHALLENGE_CLOCK),
    "clock.increment":str(CHALLENGE_INCREMENT),
   })
   result=response.json()
   challenge=(result.get("challenge") or result)
   LOG.info("Challenge request sent: opponent=%s id=%s status=%s",
            CHALLENGE_USER,challenge.get("id","unknown"),
            challenge.get("status","created"))
  except requests.HTTPError as ex:
   status=ex.response.status_code if ex.response is not None else "unknown"
   LOG.warning("Scheduled challenge to %s failed (HTTP %s): %s",
               CHALLENGE_USER,status,ex)
   if status==429:
    LOG.warning("Lichess rate limited the challenge; pausing for 60 seconds")
    time.sleep(60)
  except (requests.RequestException,ValueError,TypeError):
   LOG.exception("Could not send scheduled challenge to %s",CHALLENGE_USER)

def main():
 LOG.info("LICHESS_TOKEN startup check: present=%s", bool(TOKEN))
 LOG.info("Performance profile: quota=%.2f vCPUs, threads=%s, hash=%s MB, NNUE=%s",
          allocated_vcpus(),THREADS_OVERRIDE or physical_core_count(),
          HASH_OVERRIDE or stockfish_hash_mb(),EVALFILE or "Stockfish bundled network")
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
 LOG.info("Automatic challenges: target=%s interval=%ss clock=%s+%s",
          CHALLENGE_USER,CHALLENGE_INTERVAL,CHALLENGE_CLOCK,CHALLENGE_INCREMENT)
 threading.Thread(target=challenge_scheduler,args=(bid,),daemon=True).start()
 retry_delay=2
 LOG.info("Lichess authentication OK: account=%s title=BOT; engine=Stockfish NNUE/Lazy SMP (%s); Komodo book=%s; Syzygy=%d-piece",
          a.get("username",bid),STOCKFISH,BOOK,SYZYGY_MAX_PIECES)
 while True:
  try:
   with S.get(f"{API}/api/stream/event",stream=True,timeout=(20,90)) as stream:
    stream.raise_for_status()
    stream_started=time.monotonic()
    event_count=0
    LOG.info("Connected to Lichess event stream: HTTP %s, %s; waiting for events",
             stream.status_code,stream.headers.get("Content-Type","unknown content type"))
    for e in iter_json_events(stream,"event"):
     event_count+=1
     retry_delay=2
     k=e.get("type")
     if k=="challenge":
      c=e.get("challenge",{});cid=c.get("id");tc=c.get("timeControl") or {}
      variant=(c.get("variant") or {}).get("key")
      rated=c.get("rated",True);limit=tc.get("limit") or 0
      if variant=="standard" and not rated and limit>=60:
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
