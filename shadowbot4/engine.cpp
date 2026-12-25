#include "engine.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <new>
#include <random>

namespace sb4 {
namespace {
constexpr int VALUE[6]={100,320,335,500,950,20000};
bool is_promotion(const sb::Move& m){return m.promotion!=sb::NO_PIECE;}
int victim_value(const sb::Position& p,const sb::Move& m){
    if(m.ep)return VALUE[sb::PAWN];
    if(!p.is_capture(m)||p.board[m.to]==sb::EMPTY)return 0;
    return VALUE[sb::type_of(p.board[m.to])];
}
int center_bonus(int sq){const int f=sb::file_of(sq),r=sb::rank_of(sq);return 7-(std::abs(3-f)+std::abs(3-r));}
void update_history_score(int& value,int bonus){
    bonus=std::clamp(bonus,-2048,2048);
    value+=bonus-(value*std::abs(bonus))/16384;
    value=std::clamp(value,-16384,16384);
}
int relative_rank(sb::Color c,int sq){return c==sb::WHITE?sb::rank_of(sq):7-sb::rank_of(sq);}
bool has_null_move_material(const sb::Position& p,sb::Color side){
    // Null-move pruning is unreliable in minor-piece-only endings because
    // zugzwang is common there. Require a rook or queen before allowing it.
    for(int sq=0;sq<64;++sq){
        const auto pc=p.board[sq];
        if(!pc||sb::color_of(pc)!=side)continue;
        const auto t=sb::type_of(pc);
        if(t==sb::ROOK||t==sb::QUEEN)return true;
    }
    return false;
}

// Detect a king trapped on g1/g8 behind the f/g/h pawn wall.
int back_rank_trap_penalty(const sb::Position& p,sb::Color side){
    const int king=p.king_square(side);
    if(king<0)return 0;
    const int rank=side==sb::WHITE?0:7;
    if(sb::rank_of(king)!=rank||sb::file_of(king)!=6)return 0;
    bool enemy_heavy=false;
    for(int sq=0;sq<64;++sq){const auto pc=p.board[sq];if(!pc||sb::color_of(pc)==side)continue;
        const auto t=sb::type_of(pc);if(t==sb::QUEEN||t==sb::ROOK){enemy_heavy=true;break;}}
    if(!enemy_heavy)return 0;
    const int pawn_rank=side==sb::WHITE?1:6;
    for(int f=5;f<=7;++f){const auto pc=p.board[sb::make_square(f,pawn_rank)];
        if(!pc||sb::color_of(pc)!=side||sb::type_of(pc)!=sb::PAWN)return 0;}
    int luft=0;
    const int escape_rank=side==sb::WHITE?1:6;
    for(int f=5;f<=7;++f){const int sq=sb::make_square(f,escape_rank);if(!p.board[sq])++luft;}
    return luft==0?240:0;
}

// Reward a genuinely passed pawn in king-and-piece endgames.
int passed_pawn_race_bonus(const sb::Position& p,sb::Color side){
    int bonus=0;
    const int promotion_rank=side==sb::WHITE?7:0;
    for(int sq=0;sq<64;++sq){
        const auto pc=p.board[sq];
        if(!pc||sb::color_of(pc)!=side||sb::type_of(pc)!=sb::PAWN)continue;
        const int file=sb::file_of(sq),rank=sb::rank_of(sq);
        bool passed=true,clear=true;
        for(int q=0;q<64;++q){
            const auto enemy=p.board[q];
            if(!enemy||sb::color_of(enemy)==side)continue;
            const auto type=sb::type_of(enemy);
            if(type==sb::PAWN&&std::abs(sb::file_of(q)-file)<=1&&
               (side==sb::WHITE?sb::rank_of(q)>rank:sb::rank_of(q)<rank))passed=false;
        }
        if(!passed)continue;
        const int step=side==sb::WHITE?1:-1;
        for(int r=rank+step;r!=promotion_rank+step;r+=step){
            const int target=sb::make_square(file,r);
            if(p.board[target]!=sb::EMPTY){clear=false;break;}
        }
        if(!clear)continue;
        const int steps=side==sb::WHITE?7-rank:rank;
        int value=15+(6-std::min(6,steps))*12;
        const int enemy_king=p.king_square(~side);
        if(enemy_king>=0){
            const int king_distance=std::max(std::abs(sb::file_of(enemy_king)-file),
                                             std::abs(sb::rank_of(enemy_king)-promotion_rank));
            if(king_distance<=steps)value-=100;
        }
        bonus+=std::max(0,value);
    }
    return bonus;
}

// Find a legal move that checkmates immediately, before normal search.
bool find_mate_in_one(const sb::Position& position,sb::Move& mate_move){
    sb::Position p=position;
    sb::MoveList moves;sb::generate_legal(p,moves);
    for(const auto& m:moves){sb::StateInfo st;
        if(!p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))continue;
        bool mate=false;
        if(p.in_check(p.side)){sb::MoveList replies;sb::generate_legal(p,replies);mate=replies.empty();}
        p.unmake_move(st);
        if(mate){mate_move=m;return true;}
    }
    return false;
}
bool has_mate_in_one(sb::Position& p){
    sb::Move ignored=sb::Move::NO_MOVE;
    return find_mate_in_one(p,ignored);
}
bool move_allows_mate_in_one(const sb::Position& root,const sb::Move& m){
    sb::Position child=root;sb::StateInfo st;
    if(!child.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))return true;
    return has_mate_in_one(child);
}
bool back_rank_mate_pressure(const sb::Position& p){
    const int king=p.king_square(p.side);
    if(king<0||sb::rank_of(king)!=(p.side==sb::WHITE?0:7))return false;
    for(int sq=0;sq<64;++sq){const auto pc=p.board[sq];if(!pc||sb::color_of(pc)==p.side)continue;
        const auto t=sb::type_of(pc);if(t==sb::QUEEN||t==sb::ROOK)return true;}
    return false;
}
}
bool opponent_has_mate_in_1(sb::Position position){return has_mate_in_one(position);}
Engine::Engine():scratch_(MAX_PLY),accumulator_stack_(MAX_PLY){resize_hash(64);new_game();}
bool Engine::resize_hash(int mb){
    mb=std::clamp(mb,1,2048);
    const std::size_t bytes=std::size_t(mb)*1024u*1024u;
    const std::size_t count=bytes/sizeof(Entry);
    try { std::vector<Entry> fresh(count); tt_.swap(fresh); hash_mb_=mb; return true; }
    catch(const std::bad_alloc&) { return false; }
}
void Engine::new_game(){
    std::fill(tt_.begin(),tt_.end(),Entry{});
    for(auto& k:killers_)k={sb::Move::NO_MOVE,sb::Move::NO_MOVE};
    for(auto& s:history_)for(auto& f:s)f.fill(0);
    for(auto& side:capture_history_)for(auto& attacker:side)for(auto& victim:attacker)victim.fill(0);
    for(auto& row:countermove_)row.fill(sb::Move::NO_MOVE);
    for(auto& row:continuation_)row.fill(0);
    eval_stack_.fill(-INF);
    stop_.store(false);nodes_=0;
}
bool Engine::set_eval_file(const std::string& path){
    if(path.empty()){net_=nnue3::Network{};eval_file_.clear();return true;}
    nnue3::Network candidate;
    if(!nnue3::load(candidate,path))return false;
    net_=std::move(candidate);eval_file_=path;return true;
}
bool Engine::should_stop(){
    if(stop_.load(std::memory_order_relaxed))return true;
    if(node_limit_ && nodes_>=node_limit_){stop_.store(true,std::memory_order_relaxed);return true;}
    if(timed_&&(nodes_&2047u)==0&&std::chrono::steady_clock::now()>=deadline_){stop_.store(true);return true;}
    return false;
}
int Engine::score_to_tt(int s,int ply){if(s>MATE-MAX_PLY)return s+ply;if(s< -MATE+MAX_PLY)return s-ply;return s;}
int Engine::score_from_tt(int s,int ply){if(s>MATE-MAX_PLY)return s-ply;if(s< -MATE+MAX_PLY)return s+ply;return s;}
int Engine::evaluate(const sb::Position& p,const nnue3::Accumulator& acc)const{
    int score=0;
    if(net_.loaded){
        score=nnue3::evaluate(net_,p,&acc);
        score-=back_rank_trap_penalty(p,p.side);
        score+=back_rank_trap_penalty(p,~p.side);
        score+=passed_pawn_race_bonus(p,p.side);
        score-=passed_pawn_race_bonus(p,~p.side);
    }else{
        int mg=0,eg=0,phase=0;int bishops[2]={0,0};int pawn_files[2][8]{};
        for(int sq=0;sq<64;++sq){const sb::Piece pc=p.board[sq];if(!pc)continue;const auto c=sb::color_of(pc);const int side=c==sb::WHITE?0:1,sign=side==0?1:-1;const auto t=sb::type_of(pc);const int rr=relative_rank(c,sq),cb=center_bonus(sq);int m=VALUE[t],e=VALUE[t];
            switch(t){
            case sb::PAWN:pawn_files[side][sb::file_of(sq)]++;m+=rr*7+cb*2;e+=rr*12+cb;break;
            case sb::KNIGHT:m+=cb*9-12;e+=cb*5;phase+=1;break;
            case sb::BISHOP:m+=cb*5;e+=cb*6;bishops[side]++;phase+=1;break;
            case sb::ROOK:m+=(rr==6?18:0);e+=rr*4;phase+=2;break;
            case sb::QUEEN:m+=cb*2;e+=cb*3;phase+=4;break;
            case sb::KING:m-=cb*7+rr*2;e+=cb*10;break;
            case sb::NO_PIECE:break;
            }
            mg+=sign*m;eg+=sign*e;
        }
        for(int side=0;side<2;++side){const int sign=side==0?1:-1;if(bishops[side]>=2){mg+=sign*28;eg+=sign*42;}
            for(int f=0;f<8;++f)if(pawn_files[side][f]>1){mg-=sign*12;eg-=sign*18;}
        }
        for(int sq=0;sq<64;++sq){const auto pc=p.board[sq];if(!pc||sb::type_of(pc)!=sb::PAWN)continue;const auto c=sb::color_of(pc);const int sign=c==sb::WHITE?1:-1;const int f=sb::file_of(sq),r=sb::rank_of(sq);bool blocked=false;
            for(int q=0;q<64&&!blocked;++q){const auto enemy=p.board[q];if(!enemy||sb::type_of(enemy)!=sb::PAWN||sb::color_of(enemy)==c)continue;if(std::abs(sb::file_of(q)-f)>1)continue;if((c==sb::WHITE&&sb::rank_of(q)>r)||(c==sb::BLACK&&sb::rank_of(q)<r))blocked=true;}
            if(!blocked){const int advance=relative_rank(c,sq);mg+=sign*(advance*advance*2);eg+=sign*(advance*advance*5);}
        }
        for(int side=0;side<2;++side){const auto c=side==0?sb::WHITE:sb::BLACK;const int sign=side==0?1:-1;const int k=p.king_square(c);if(k<0)continue;const int f=sb::file_of(k),r=sb::rank_of(k);int shield=0;const int dr=c==sb::WHITE?1:-1;for(int df=-1;df<=1;++df){const int nf=f+df,nr=r+dr;if(nf>=0&&nf<8&&nr>=0&&nr<8){const auto q=p.board[sb::make_square(nf,nr)];if(q&&sb::color_of(q)==c&&sb::type_of(q)==sb::PAWN)++shield;}}mg+=sign*(shield*12-center_bonus(k)*2);}
        mg-=back_rank_trap_penalty(p,sb::WHITE);mg+=back_rank_trap_penalty(p,sb::BLACK);
        phase=std::min(24,phase);const int raw=(mg*phase+eg*(24-phase))/24
            +passed_pawn_race_bonus(p,sb::WHITE)-passed_pawn_race_bonus(p,sb::BLACK);
        score=p.side==sb::WHITE?raw:-raw;
    }
    if(p.halfmove>16)score=score*(116-std::min(100,p.halfmove))/100;
    return score;
}
int Engine::see(sb::Position p,const sb::Move& first)const{
    if(!p.is_capture(first)&&!is_promotion(first))return 0;
    const int target=first.to;
    int gain[32]{};gain[0]=victim_value(p,first);
    if(is_promotion(first))gain[0]+=VALUE[first.promotion]-VALUE[sb::PAWN];
    sb::StateInfo st;
    if(!p.make_move(first.from,first.to,first.promotion,st,first.ep,first.castle))return -INF;
    int depth=0;
    while(depth<30){
        sb::MoveList moves;sb::generate_legal(p,moves);
        int chosen=-1,least=INF;
        for(int i=0;i<moves.size();++i){
            const auto& m=moves[i];
            if(m.to!=target||!p.is_capture(m)||m.ep)continue;
            const int attacker=VALUE[sb::type_of(p.board[m.from])];
            if(attacker<least){least=attacker;chosen=i;}
        }
        if(chosen<0)break;
        const int current=p.board[target]==sb::EMPTY?0:VALUE[sb::type_of(p.board[target])];
        const auto m=moves[chosen];
        ++depth;
        gain[depth]=current-gain[depth-1];
        if(is_promotion(m))gain[depth]+=VALUE[m.promotion]-VALUE[sb::PAWN];
        sb::StateInfo next;
        if(!p.make_move(m.from,m.to,m.promotion,next,m.ep,m.castle)){--depth;break;}
    }
    while(depth>0){gain[depth-1]=-std::max(-gain[depth-1],gain[depth]);--depth;}
    return gain[0];
}
int Engine::move_score(const sb::Position& p,const sb::Move& m,const sb::Move& ttmove,int ply,const sb::Move& previous)const{
    if(m==ttmove)return 3000000;
    if(is_promotion(m))return 2000000+VALUE[m.promotion];
    if(p.is_capture(m)){
        const int see_score=see(p,m);
        const int attacker=sb::type_of(p.board[m.from]);
        const int victim=m.ep?sb::PAWN:sb::type_of(p.board[m.to]);
        const int history=capture_history_[p.side][attacker][victim][m.to];
        return 1000000+victim_value(p,m)*16-VALUE[attacker]+see_score*8+history*2;
    }
    if(ply<MAX_PLY&&m==killers_[ply][0])return 900000;
    if(ply<MAX_PLY&&m==killers_[ply][1])return 850000;
    int score=history_[p.side][m.from][m.to];
    if(previous.from>=0&&previous.to>=0){
        if(m==countermove_[previous.from][previous.to])score+=500000;
        score+=continuation_[previous.to][m.to];
    }
    return score;
}
int Engine::quiescence(sb::Position& p,nnue3::Accumulator& acc,int alpha,int beta,int ply,int qply){
    seldepth_=std::max(seldepth_,ply);
    if(ply>=MAX_PLY-1)return evaluate(p,acc);
    if(should_stop()) return evaluate(p,acc);
    ++nodes_;
    if(p.halfmove>=100||p.isInsufficientMaterial())return 0;
    const bool check=p.in_check(p.side);const int stand=check?-INF:evaluate(p,acc);
    if(!check){if(stand>=beta)return beta;if(stand>alpha)alpha=stand;}
    auto& scratch=scratch_[ply];auto& moves=scratch.moves;auto& scores=scratch.scores;sb::generate_legal(p,moves);
    scores.fill(0);
    for(int i=0;i<moves.size();++i){
        const auto& m=moves[i];
        if(check)scores[i]=move_score(p,m,sb::Move::NO_MOVE,ply,sb::Move::NO_MOVE);
        else if(p.is_capture(m)||is_promotion(m))scores[i]=move_score(p,m,sb::Move::NO_MOVE,ply,sb::Move::NO_MOVE);
        else if(qply<2)scores[i]=0;
        else scores[i]=-1000000;
    }
    for(int i=0;i<moves.size();++i){
        int best=i;for(int j=i+1;j<moves.size();++j)if(scores[j]>scores[best])best=j;
        std::swap(scores[i],scores[best]);std::swap(moves[i],moves[best]);
        const auto m=moves[i];if(scores[i]<0&&!check)break;
        const int captured_value=victim_value(p,m);
        const sb::Position before=p;auto& child_acc=accumulator_stack_[ply+1];child_acc=acc;sb::StateInfo st;
        if(!p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))continue;
        const bool gives_check=p.in_check(p.side);
        // Never delta/SEE-prune a checking capture: checks can carry mating
        // threats or force a tactical response despite a negative material SEE.
        if(!check&&!gives_check&&p.is_capture(m)&&!is_promotion(m)&&
           stand+captured_value+200<alpha){
            p.unmake_move(st);continue;
        }
        if(!check&&!gives_check&&qply>=2&&p.is_capture(m)&&see(before,m)<-40){
            p.unmake_move(st);continue;
        }
        if(!check&&!p.is_capture(m)&&!is_promotion(m)&&!(qply<2&&gives_check)){
            p.unmake_move(st);continue;
        }
        if(net_.loaded)nnue3::update(net_,before,p,child_acc);
        const int score=-quiescence(p,child_acc,-beta,-alpha,ply+1,qply+1);
        p.unmake_move(st);
        if(stop_.load())return alpha;
        if(score>=beta) return beta;
        if(score>alpha) alpha=score;
    }
    if(moves.empty())return check?-MATE+ply:0; // Checkmate or stalemate.
    return alpha;
}
int Engine::search_node(sb::Position& p,nnue3::Accumulator& acc,int depth,int alpha,int beta,int ply,bool pv,const sb::Move& previous,const sb::Move& excluded){
    seldepth_=std::max(seldepth_,ply);
    if(should_stop()) return evaluate(p,acc);
    ++nodes_;
    if(p.halfmove>=100||p.isInsufficientMaterial())return 0;
    if(ply>=MAX_PLY-1)return evaluate(p,acc);
    // Mate-distance bounds are exact: a side cannot force mate sooner than
    // the remaining plies, nor can the opponent mate beyond the search horizon.
    alpha=std::max(alpha,-MATE+ply);
    beta=std::min(beta,MATE-ply-1);
    if(alpha>=beta)return alpha;
    const bool repetition_allowed = (ply==0) || (previous.from>=0 && repetition_path_[ply-1]);
    repetition_path_[ply]=repetition_allowed;
    if(repetition_allowed){
        int occurrences=0;
        for(const auto key:repetition_history_)if(key==p.key && ++occurrences>=2)return 0;
        for(int i=0;i<ply;++i)if(repetition_path_[i]&&path_keys_[i]==p.key && ++occurrences>=2)return 0;
    }
    path_keys_[ply]=p.key;
    const bool check=p.in_check(p.side);
    if(depth<=0)return quiescence(p,acc,alpha,beta,ply);
    const int original_alpha=alpha;Entry& entry=tt_[p.key%tt_.size()];sb::Move ttmove=sb::Move::NO_MOVE;
    int tt_depth=-1,tt_score=0;
    if(entry.key==p.key){ttmove=entry.move;tt_depth=entry.depth;tt_score=score_from_tt(entry.score,ply);if(excluded.from<0&&entry.depth>=depth&&!pv){const int v=tt_score;if(entry.flag==0)return v;if(entry.flag==1&&v<=alpha)return v;if(entry.flag==2&&v>=beta)return v;}}
    // Preserve the requested search depth on TT misses; the first visit
    // still needs full tactical coverage rather than an implicit depth cut.
    const int static_eval=evaluate(p,acc);
    const bool improving=ply>=2&&eval_stack_[ply-2]>-INF/2&&
                        static_eval>eval_stack_[ply-2];
    eval_stack_[ply]=static_eval;

    // Internal iterative deepening: when a deep PV node has no hash move,
    // search a shallower version first to obtain a useful ordering move.
    if(excluded.from<0&&pv&&depth>=6&&ttmove.from<0){
        (void)search_node(p,acc,depth-2,alpha,beta,ply,true,previous);
        if(stop_.load(std::memory_order_relaxed))return static_eval;
        if(entry.key==p.key){
            ttmove=entry.move;
            tt_depth=entry.depth;
            tt_score=score_from_tt(entry.score,ply);
        }
    }

    // Conservative razoring: at shallow non-PV nodes, let quiescence
    // establish whether the position is already too far below alpha.
    if(excluded.from<0&&!pv&&!check&&ttmove.from<0&&depth<=2&&
       static_eval+180*depth<=alpha){
        const int razor=quiescence(p,acc,alpha,beta,ply);
        if(razor<=alpha)return razor;
    }

    int singular_extension=0;
    if(excluded.from<0&&depth>=8&&ttmove.from>=0&&tt_depth>=depth-3&&ply<MAX_PLY-4){
        const int singular_beta=tt_score-2*depth;
        const int verify=search_node(p,acc,(depth-1)/2,singular_beta-1,singular_beta,ply,false,previous,ttmove);
        if(stop_.load(std::memory_order_relaxed))return static_eval;
        if(verify<singular_beta){
            singular_extension=1;
            if(pv&&verify<singular_beta-35)singular_extension=2;
        }
    }
    const int rfp_margin=(improving?90:105)*depth;
    if(!pv&&!check&&depth<=6&&static_eval-rfp_margin>=beta)
        return static_eval-rfp_margin;
    if(depth>=3&&!check&&ply>0&&beta<MATE-MAX_PLY&&has_null_move_material(p,p.side)){
        sb::StateInfo ns;p.make_null(ns);
        const int reduction=2+depth/4+std::min(2,std::max(0,(static_eval-beta)/250))+(improving?1:0);
        path_capture_[ply+1]=false;
        check_extension_path_[ply+1]=false;
        const int v=-search_node(p,acc,depth-1-reduction,-beta,-beta+1,ply+1,false,sb::Move::NO_MOVE);
        p.unmake_null(ns);
        if(stop_.load(std::memory_order_relaxed))return static_eval;
        if(v>=beta){
            if(depth>=7){
                const int verify=search_node(p,acc,depth-1-reduction,beta-1,beta,ply,false,previous);
                if(stop_.load(std::memory_order_relaxed))return static_eval;
                if(verify>=beta)return beta;
            }else return beta;
        }
    }
    // ProbCut: at deep non-PV nodes, test promising captures/promotions
    // against a raised beta bound at reduced depth. This is selective and
    // deliberately conservative; SEE and a deep-TT guard limit false cuts.
    if(excluded.from<0&&!pv&&!check&&depth>=6&&tt_depth<depth-3&&
       beta<MATE-MAX_PLY){
        const int prob_beta=std::min(INF,beta+180);
        auto& tactical=scratch_[ply].tactical;sb::generate_legal(p,tactical);
        for(const auto& m:tactical){
            if(!p.is_capture(m)&&!is_promotion(m))continue;
            if(p.is_capture(m)&&see(p,m)<-80)continue;
            const sb::Position before=p;
            auto& child_acc=accumulator_stack_[ply+1];child_acc=acc;
            sb::StateInfo st;
            if(!p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))continue;
            if(net_.loaded)nnue3::update(net_,before,p,child_acc);
            const int score=-search_node(p,child_acc,depth-4,
                                         -prob_beta,-prob_beta+1,
                                         ply+1,false,m);
            p.unmake_move(st);
            if(stop_.load(std::memory_order_relaxed))return static_eval;
            if(score>=prob_beta)return score;
        }
    }

    auto& scratch=scratch_[ply];auto& moves=scratch.moves;auto& scores=scratch.scores;auto& failed_quiets=scratch.failed_quiets;sb::generate_legal(p,moves);if(moves.empty())return check?-MATE+ply:0;
    for(int i=0;i<moves.size();++i)scores[i]=move_score(p,moves[i],ttmove,ply,previous);
    int best=-INF;sb::Move bestmove=sb::Move::NO_MOVE;int searched=0;
    int failed_quiet_count=0;
    for(int i=0;i<moves.size();++i){
        int pick=i;for(int j=i+1;j<moves.size();++j)if(scores[j]>scores[pick])pick=j;
        std::swap(scores[i],scores[pick]);std::swap(moves[i],moves[pick]);const auto m=moves[i];
        if(excluded.from>=0&&m==excluded)continue;
        const bool capture=p.is_capture(m);const bool quiet=!capture&&!is_promotion(m);
        const int attacker_type=sb::type_of(p.board[m.from]);
        const int victim_type=m.ep?sb::PAWN:(capture?sb::type_of(p.board[m.to]):sb::PAWN);
        if(!check&&capture&&depth<=5&&see(p,m)<-depth*55)continue;
        if(!pv&&!check&&quiet&&depth<=4&&searched>=5+depth*depth+(improving?2:0)&&scores[i]<400000)continue;
        const sb::Color mover=p.side;
        const int move_history=quiet?history_[mover][m.from][m.to]:0;
        const sb::Position before=p;auto& child_acc=accumulator_stack_[ply+1];child_acc=acc;sb::StateInfo st;
        if(!p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))continue;
        if(net_.loaded)nnue3::update(net_,before,p,child_acc);
        const bool gives_check=p.in_check(p.side);

        // Extended futility and history-leaf pruning. Only prune quiet,
        // non-checking moves at shallow non-PV nodes; always protect TT moves,
        // killers, counter-moves, promotions, checks and all evasions.
        const bool killer_move=ply<MAX_PLY&&
            (m==killers_[ply][0]||m==killers_[ply][1]);
        const bool counter_move=previous.from>=0&&previous.to>=0&&
            m==countermove_[previous.from][previous.to];
        if(!pv&&!check&&quiet&&!gives_check&&m!=ttmove&&!killer_move&&!counter_move){
            const int futility_margin=180+110*(depth-1)+(improving?60:0);
            if(depth>=2&&depth<=3&&searched>0&&
               static_eval+futility_margin<=alpha&&move_history<3000){
                p.unmake_move(st);
                continue;
            }
            if(depth<=2&&move_history < -6000){
                p.unmake_move(st);
                continue;
            }
        }

        path_capture_[ply+1]=capture;
        check_extension_path_[ply+1]=gives_check;
        int extension=0;
        if(ply<MAX_PLY-4){
            if(m==ttmove)extension+=singular_extension;
            if(gives_check&&!check_extension_path_[ply])++extension;
            if(sb::type_of(before.board[m.from])==sb::PAWN){
                const int advance=relative_rank(mover,m.to);
                if(advance==5||advance==6)++extension;
            }
            if(pv&&depth>=4&&capture&&path_capture_[ply]&&previous.to==m.to)++extension;
            if(!gives_check&&depth>2&&back_rank_mate_pressure(p)){
                sb::Position passed=p;sb::StateInfo null_state;passed.make_null(null_state);
                if(has_mate_in_one(passed))++extension;
            }
        }
        extension=std::min(extension,2);
        const int d=depth-1+extension;int score;
        if(searched==0)score=-search_node(p,child_acc,d,-beta,-alpha,ply+1,pv,m);
        else{
            int reduction=(depth>=3&&searched>=3&&quiet&&!check)?std::min(3,1+int(std::log2(depth)*std::log2(searched+1)/2.0)):0;
            if(pv&&reduction>0)--reduction;
            if(gives_check)reduction=0;
            if(move_history>2048&&reduction>0)--reduction;
            else if(move_history< -2048)++reduction;
            if(improving&&reduction>0)--reduction;
            else if(!improving)++reduction;
            reduction=std::clamp(reduction,0,std::min(3,d-1));
            score=-search_node(p,child_acc,d-reduction,-alpha-1,-alpha,ply+1,false,m);
            if(score>alpha&&reduction)score=-search_node(p,child_acc,d,-alpha-1,-alpha,ply+1,false,m);
            if(score>alpha&&score<beta)score=-search_node(p,child_acc,d,-beta,-alpha,ply+1,pv,m);
        }
        p.unmake_move(st);if(stop_.load())return alpha;++searched;
        if(score>best){best=score;bestmove=m;}
        if(ply==0&&excluded.from<0)root_scores_.push_back({m,score});
        if(capture){
            const int bonus=depth*depth*(score>alpha?2:-1);
            update_history_score(capture_history_[mover][attacker_type][victim_type][m.to],bonus);
        }
        if(score>alpha){
            alpha=score;
            if(quiet&&ply<MAX_PLY)update_history_score(history_[mover][m.from][m.to],depth*depth);
        }else if(quiet&&failed_quiet_count<static_cast<int>(failed_quiets.size())){
            failed_quiets[failed_quiet_count++]=m;
        }
        if(alpha>=beta){
            // Reward the quiet move that caused the cutoff and penalize
            // earlier quiets that were searched but failed to improve alpha.
            for(int q=0;q<failed_quiet_count;++q){
                const auto& failed=failed_quiets[q];
                if(failed!=m)
                    update_history_score(history_[mover][failed.from][failed.to],-depth*depth);
            }
            if(quiet&&ply<MAX_PLY){
                if(m!=killers_[ply][0]){killers_[ply][1]=killers_[ply][0];killers_[ply][0]=m;}
                update_history_score(history_[mover][m.from][m.to],depth*depth*2);
                if(previous.from>=0&&previous.to>=0){
                    countermove_[previous.from][previous.to]=m;
                    update_history_score(continuation_[previous.to][m.to],depth*depth*2);
                }
            }
            break;
        }
    }
    if(searched==0&&best==-INF)return static_eval;
    const std::uint8_t flag=best<=original_alpha?1:(best>=beta?2:0);
    // Avoid replacing a substantially deeper entry with a shallow
    // collision; retain the old information unless this is the same key
    // or the new search is close enough in depth to justify replacement.
    if(excluded.from<0&&(entry.key==p.key||depth+2>=entry.depth))
        entry={p.key,bestmove,static_cast<std::int16_t>(score_to_tt(best,ply)),static_cast<std::uint8_t>(std::clamp(depth,0,255)),flag};
    return best;
}
SearchResult Engine::search(sb::Position root,const Limits& limits){
    stop_.store(false);nodes_=0;seldepth_=0;timed_=false;eval_stack_.fill(-INF);node_limit_=limits.strength_limit?limits.node_limit:0;root_scores_.clear();
    repetition_history_=limits.repetition_keys;path_keys_.fill(0);repetition_path_.fill(false);path_capture_.fill(false);check_extension_path_.fill(false);
    int budget=limits.movetime_ms;
    if(budget<=0){const int remaining=root.side==sb::WHITE?limits.wtime_ms:limits.btime_ms;const int inc=root.side==sb::WHITE?limits.winc_ms:limits.binc_ms;if(remaining>=0){budget=std::max(1,std::min(remaining/20+inc*3/4,remaining-100));budget=std::max(1,budget-std::min(250,budget/5));}}
    if(budget>0){
        const int overhead=std::clamp(limits.move_overhead_ms,0,5000);
        budget=std::max(1,budget-overhead);
        timed_=true;soft_timed_=true;search_start_=std::chrono::steady_clock::now();
        deadline_=search_start_+std::chrono::milliseconds(budget);
        normal_soft_budget_ms_=std::max(1,budget/2);
        const int initial_soft=limits.out_of_book?std::min(budget,normal_soft_budget_ms_*3/2):normal_soft_budget_ms_;
        soft_deadline_=search_start_+std::chrono::milliseconds(initial_soft);
    } else { soft_timed_=false;normal_soft_budget_ms_=0; }
    SearchResult result;sb::MoveList legal;sb::generate_legal(root,legal);if(legal.empty())return result;result.best=legal[0];
    sb::Move mate_move=sb::Move::NO_MOVE;
    if(find_mate_in_one(root,mate_move)){
        result.best=mate_move;result.score=MATE-1;return result;
    }
    nnue3::Accumulator root_acc{};if(net_.loaded)nnue3::refresh(net_,root,root_acc);
    std::vector<std::pair<sb::Move,int>> fallback_root_scores;
    for(int i=0;i<legal.size();++i){
            const auto m=legal[i];const sb::Position before=root;auto child_acc=root_acc;sb::StateInfo st;
            if(!root.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))continue;
            if(net_.loaded)nnue3::update(net_,before,root,child_acc);
            const int score=-evaluate(root,child_acc);
            root.unmake_move(st);
        fallback_root_scores.push_back({m,score});
    }
    int previous_score=0;
    sb::Move previous_iteration_best=result.best;
    std::vector<std::pair<sb::Move,int>> completed_root_scores;
    for(int d=1;d<=std::clamp(limits.depth,1,MAX_PLY-2);++d){
        int alpha=d>1?std::max(-INF,previous_score-35):-INF;
        int beta=d>1?std::min(INF,previous_score+35):INF;
        int aspiration_delta=35;
        int score=0;
        while(true){
            root_scores_.clear();
            score=search_node(root,root_acc,d,alpha,beta,0,true,sb::Move::NO_MOVE);
            if(stop_.load())break;
            // Exponentially widen after a fail-low/high to avoid repeatedly
            // searching with tiny windows when the score moves sharply.
            if(score<=alpha){
                alpha=std::max(-INF,alpha-aspiration_delta);
                beta=std::min(INF,beta+aspiration_delta/2);
                aspiration_delta=std::min(INF/2,aspiration_delta*2);
                continue;
            }
            if(score>=beta){
                beta=std::min(INF,beta+aspiration_delta);
                alpha=std::max(-INF,alpha-aspiration_delta/2);
                aspiration_delta=std::min(INF/2,aspiration_delta*2);
                continue;
            }
            break;
        }
        if(stop_.load())break;
        completed_root_scores=root_scores_;
        Entry& e=tt_[root.key%tt_.size()];if(e.key==root.key&&e.move.from>=0)result.best=e.move;
        result.score=score;result.depth=d;result.seldepth=seldepth_;result.nodes=nodes_;
        const bool score_spike=d>1&&std::abs(score-previous_score)>120;
        const bool best_move_changed=d>1&&result.best!=previous_iteration_best;
        previous_score=score;
        previous_iteration_best=result.best;
        if(soft_timed_&&(score_spike||best_move_changed)){
            const int extra=score_spike?normal_soft_budget_ms_*2:normal_soft_budget_ms_/4;
            const auto extended=search_start_+std::chrono::milliseconds(extra);
            soft_deadline_=std::min(deadline_,std::max(soft_deadline_,extended));
        }
        if(soft_timed_&&std::chrono::steady_clock::now()>=soft_deadline_){
            stop_.store(true,std::memory_order_relaxed);
            break;
        }
    }
    std::vector<std::pair<sb::Move,int>> all_root_scores=fallback_root_scores;
    auto merge_scores=[&](const auto& source){for(const auto& item:source){
        auto it=std::find_if(all_root_scores.begin(),all_root_scores.end(),[&](const auto& x){return x.first==item.first;});
        if(it==all_root_scores.end())all_root_scores.push_back(item);else it->second=item.second;
    }};
    merge_scores(completed_root_scores);
    merge_scores(root_scores_);
    std::vector<std::pair<sb::Move,int>> safe_root_scores;
    for(const auto& item:all_root_scores)if(!move_allows_mate_in_one(root,item.first))safe_root_scores.push_back(item);
    const bool has_safe_root=!safe_root_scores.empty();
    if(has_safe_root){
        const auto chosen=std::find_if(safe_root_scores.begin(),safe_root_scores.end(),[&](const auto& x){return x.first==result.best;});
        if(chosen==safe_root_scores.end()){
            const auto best_safe=std::max_element(safe_root_scores.begin(),safe_root_scores.end(),[](const auto& a,const auto& b){return a.second<b.second;});
            result.best=best_safe->first;
            result.score=best_safe->second;
        }
    }
    if(limits.strength_limit&&limits.elo<3000&&!all_root_scores.empty()){
        const auto& pool=has_safe_root?safe_root_scores:all_root_scores;
        const int best_s=std::max_element(pool.begin(),pool.end(),[](const auto& a,const auto& b){return a.second<b.second;})->second;
        const int window=limits.elo<=400?std::clamp(550-(limits.elo-100),250,550):std::max(15,(3000-limits.elo)/8);
        std::vector<std::size_t> cands;
        for(std::size_t i=0;i<pool.size();++i)if(best_s-pool[i].second<=window)cands.push_back(i);
        if(!cands.empty()){
            std::mt19937 rng(std::random_device{}());
            std::uniform_int_distribution<std::size_t> dist(0,cands.size()-1);
            const auto& pick=pool[cands[dist(rng)]];
            result.best=pick.first;
            result.score=pick.second;
        }
    }
    result.nodes=nodes_;result.seldepth=seldepth_;
    return result;
}
}
