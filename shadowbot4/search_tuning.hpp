#pragma once
// Formula-driven integer search parameters for Shadowbot 4.0.
// Centralized, bounded coefficients are suitable for automated tuning.
#include <algorithm>
#include <cmath>
namespace sb4::tuning {
inline constexpr int LMR_BASE=1, LMR_LOG_SCALE_MILLI=500, LMR_MAX_REDUCTION=3, LMR_HISTORY_DIVISOR=2048;
inline constexpr int TT_MOVE_ORDER_SCORE=3000000, PROMOTION_ORDER_BASE=2000000;
inline constexpr int CAPTURE_ORDER_BASE=1000000, CAPTURE_VICTIM_SCALE=16, CAPTURE_SEE_SCALE=8, CAPTURE_HISTORY_DIVISOR=4;
inline constexpr int KILLER_ONE_SCORE=900000, KILLER_TWO_SCORE=850000, COUNTERMOVE_SCORE=500000;
inline constexpr int HISTORY_GRAVITY=16384, HISTORY_LIMIT=16384, HISTORY_BONUS_CUTOFF_SCALE=2;
inline constexpr int MAX_EXTENSION_PER_MOVE=2;
inline constexpr int NULL_BASE=2, NULL_DEPTH_DIVISOR=4, NULL_MARGIN_DIVISOR=250, NULL_MARGIN_MAX=2;
inline constexpr int FUTILITY_BASE=180, FUTILITY_PER_DEPTH=110, FUTILITY_MAX_DEPTH=3, FUTILITY_MIN_SEARCHED=1, FUTILITY_HISTORY_CEILING=3000, HISTORY_PRUNE_DEPTH=2, HISTORY_PRUNE_THRESHOLD=-6000;
inline constexpr int ASPIRATION_BASE=35, ASPIRATION_PER_DEPTH=2, ASPIRATION_MAX=96;
inline constexpr int QSEARCH_DELTA_MARGIN=200, QSEARCH_SEE_MARGIN=-40, QSEARCH_CHECK_EXTENSION_PLIES=2, QSEARCH_SEE_PRUNE_PLY=2;
inline constexpr int TIME_REMAINING_DIVISOR=20, TIME_INCREMENT_NUMERATOR=3, TIME_INCREMENT_DENOMINATOR=4;
inline constexpr int TIME_SAFETY_MS=100, TIME_OVERHEAD_FRACTION_DIVISOR=5, SOFT_TIME_FRACTION_DIVISOR=2;
inline constexpr int OUT_OF_BOOK_SOFT_NUMERATOR=3, OUT_OF_BOOK_SOFT_DENOMINATOR=2, SCORE_INSTABILITY_CP=120;
inline constexpr int INSTABILITY_SOFT_MULTIPLIER=2;
inline int lmr_reduction(int depth,int searched,int history,bool pv,bool gives_check,int child_depth) noexcept {
 if(depth<3||searched<3||gives_check||child_depth<=1)return 0;
 const double product=std::log2(double(depth))*std::log2(double(searched+1));
 int r=LMR_BASE+int(product*LMR_LOG_SCALE_MILLI/1000.0);
 if(pv&&r>0)--r;
 if(history>LMR_HISTORY_DIVISOR&&r>0)--r; else if(history< -LMR_HISTORY_DIVISOR)++r;
 return std::clamp(r,0,std::min(LMR_MAX_REDUCTION,child_depth-1));
}
inline int null_move_reduction(int depth,int eval_minus_beta) noexcept {
 return NULL_BASE+depth/NULL_DEPTH_DIVISOR+std::clamp(eval_minus_beta/NULL_MARGIN_DIVISOR,0,NULL_MARGIN_MAX);
}
inline int futility_margin(int depth) noexcept { return FUTILITY_BASE+FUTILITY_PER_DEPTH*(depth-1); }
inline int aspiration_window(int depth) noexcept { return std::clamp(ASPIRATION_BASE+ASPIRATION_PER_DEPTH*depth,ASPIRATION_BASE,ASPIRATION_MAX); }
inline int history_bonus(int depth,bool cutoff) noexcept { return depth*depth*(cutoff?HISTORY_BONUS_CUTOFF_SCALE:1); }
inline int capture_order_score(int victim,int attacker,int see,int capture_history) noexcept {
 return CAPTURE_ORDER_BASE+victim*CAPTURE_VICTIM_SCALE-attacker+see*CAPTURE_SEE_SCALE+capture_history/CAPTURE_HISTORY_DIVISOR;
}
} // namespace sb4::tuning
