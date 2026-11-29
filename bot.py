#!/usr/bin/env python3
"""Python handles Lichess; original C++ Marlin search chooses every move."""
import json,logging,os,shutil,subprocess,threading,time
from pathlib import Path
import chess,requests
API="https://lichess.org"
raw_token=(os.environ.get("LICHESS_TOKEN") or "").strip()
if raw_token.lower().startswith("bearer "):raw_token=raw_token[7:]
TOKEN="".join(raw_token.split())
if not TOKEN:raise SystemExit("LICHESS_TOKEN is missing or blank. Add it as a service environment variable in your hosting provider.")
if any(ord(ch)<33 or ord(ch)>126 for ch in TOKEN):raise SystemExit("LICHESS_TOKEN contains invalid non-ASCII or control characters. Replace the GitHub secret with the raw Lichess BOT token, without quotes or a Bearer prefix.")
ENGINE=os.environ.get("MARLIN_ENGINE_PATH","build/marlin")
BOOK=os.environ.get("MARLIN_BOOK_PATH","book.bin")
S=requests.Session();S.headers.update({"Authorization":f"Bearer {TOKEN}","User-Agent":"Marlin-2.0 chess bot","Accept":"application/x-ndjson, application/json"})
LOG=logging.getLogger("marlin");ACTIVE=set();LOCK=threading.Lock()
def post(path):
 r=S.post(f"{API}{path}",timeout=20);r.raise_for_status();return r

def iter_json_events(response,stream_name):
 # Lichess streams are newline-delimited JSON. Ignore blank/keepalive and
 # malformed lines instead of crashing the entire event/game stream.
 content_type=response.headers.get("Content-Type","").lower()
 if content_type and not ("json" in content_type or "ndjson" in content_type):
  sample=next(response.iter_lines(decode_unicode=True),"")
  raise RuntimeError(f"{stream_name} returned {content_type}, not NDJSON: {str(sample)[:160]!r}")
 warned=False
 for raw in response.iter_lines(decode_unicode=True):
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
 # Lichess tablebase covers standard positions with up to 7 pieces.
 if board.occupied.bit_count() > 7:
  return None
 try:
  response=requests.get(
   "https://tablebase.lichess.ovh/standard",
   params={"fen":board.fen()},
   timeout=(2,4),
  )
  response.raise_for_status()
  data=response.json()
  # Unknown positions are not solved; let the C++ engine handle them.
  if data.get("category")=="unknown":
   return None
  for item in data.get("moves",[]):
   uci=item.get("uci")
   if not uci:continue
   move=chess.Move.from_uci(uci)
   if move in board.legal_moves:
    return move
 except (requests.RequestException,ValueError,KeyError,TypeError,chess.InvalidMoveError):
  LOG.warning("Online tablebase lookup failed; using C++ search",exc_info=True)
 return None
def choose(b,state):
 exe=shutil.which(ENGINE)
 if exe is None and Path(ENGINE).is_file():exe=str(Path(ENGINE).resolve())
 if exe is None:raise RuntimeError("C++ Marlin executable missing: "+ENGINE)
 tb_move=get_online_tablebase_move(b)
 if tb_move is not None:
  LOG.info("Lichess tablebase plays %s",tb_move.uci())
  return tb_move
 wtime=int(state.get("wtime",30000));btime=int(state.get("btime",30000))
 winc=int(state.get("winc",0));binc=int(state.get("binc",0))
 root=b.root()
 position="position startpos" if root.fen()==chess.STARTING_FEN else "position fen "+root.fen()
 history=" ".join(m.uci() for m in b.move_stack)
 if history:position+=" moves "+history
 inp=("uci\nisready\n"+f"setoption name BookFile value {BOOK}\n"+
      "setoption name OwnBook value true\n"+position+
      f"\ngo wtime {wtime} btime {btime} winc {winc} binc {binc}\nquit\n")
 r=subprocess.run([exe],input=inp,text=True,capture_output=True,timeout=120)
 if r.returncode:raise RuntimeError(r.stderr[-1000:])
 if "Polyglot book move" in r.stdout:LOG.info("Marlin used the Komodo Polyglot opening book")
 best=next((x.split()[1] for x in reversed(r.stdout.splitlines()) if x.startswith("bestmove ")),None)
 if not best or best=="0000":return None
 m=chess.Move.from_uci(best)
 if m not in b.legal_moves:raise RuntimeError("C++ returned illegal move "+best)
 return m
def parse(fen,moves):
 b=chess.Board() if fen in ("","startpos") else chess.Board(fen)
 for u in moves.split():b.push_uci(u)
 return b
def game(gid,botid):
 with LOCK:
  if gid in ACTIVE:return
  ACTIVE.add(gid)
 try:
  r=S.get(f"{API}/api/bot/game/stream/{gid}",stream=True,timeout=(20,90));r.raise_for_status()
  fen="startpos";color=None;last=-1
  for e in iter_json_events(r,f"game {gid}"):
   if e.get("type")=="gameFull":
    fen=e.get("initialFen","startpos");w=(e.get("white") or {}).get("id","").lower();color=chess.WHITE if w==botid.lower() else chess.BLACK;st=e.get("state",{})
   elif e.get("type")=="gameState":st=e
   else:continue
   if st.get("status") not in (None,"started"):break
   moves=st.get("moves","");n=len(moves.split())
   if color is None or n==last:continue
   last=n;b=parse(fen,moves)
   if b.turn!=color or b.is_game_over(claim_draw=True):continue
   try:m=choose(b,st)
   except (OSError,subprocess.SubprocessError,RuntimeError) as ex:LOG.exception("C++ search failed: %s",ex);break
   if m is not None:LOG.info("Marlin plays %s",m.uci());post(f"/api/bot/game/{gid}/move/{m.uci()}")
  r.close()
 except (requests.RequestException,ValueError,KeyError,chess.InvalidMoveError,chess.IllegalMoveError):LOG.exception("Game stream failed")
 finally:
  with LOCK:ACTIVE.discard(gid)
def main():
 p=S.get(f"{API}/api/account",timeout=20)
 if p.status_code == 401: raise SystemExit("Lichess rejected LICHESS_TOKEN (HTTP 401). Replace the GitHub secret with a fresh BOT token, pasted without quotes or spaces.")
 p.raise_for_status();a=p.json();bid=a["id"]
 retry_delay=2
 LOG.info("Marlin online as %s; engine=%s; Komodo book=%s",a.get("username",bid),ENGINE,BOOK)
 while True:
  try:
   with S.get(f"{API}/api/stream/event",stream=True,timeout=(20,90)) as stream:
    stream.raise_for_status()
    LOG.info("Connected to Lichess event stream: HTTP %s, %s",stream.status_code,stream.headers.get("Content-Type","unknown content type"))
    for e in iter_json_events(stream,"event"):
     retry_delay=2
     k=e.get("type")
     if k=="challenge":
      c=e.get("challenge",{});cid=c.get("id");tc=c.get("timeControl") or {}
      if (c.get("variant") or {}).get("key")=="standard" and not c.get("rated",True) and (tc.get("limit") or 0)>=60:post(f"/api/challenge/{cid}/accept")
      elif cid:post(f"/api/challenge/{cid}/decline")
     elif k=="gameStart":
      gid=(e.get("game") or {}).get("id")
      if gid:threading.Thread(target=game,args=(gid,bid),daemon=True).start()
  except (requests.RequestException,RuntimeError) as ex:LOG.warning("Event stream disconnected: %s; retrying in %ss",ex,retry_delay);time.sleep(retry_delay);retry_delay=min(retry_delay*2,60)
if __name__=="__main__":
 logging.basicConfig(level=os.environ.get("LOG_LEVEL","INFO"),format="%(asctime)s %(levelname)s %(message)s");main()
