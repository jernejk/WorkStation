# 7 December 2026: save the normal collection interval in Settings

## Decision

For [WorkStation #239](https://gitea.strant.casa/loryanstrant/WorkStation/issues/239), use the existing saved app-configuration record for the five supported collection intervals: 15, 30, 60, 120 and 240 minutes. Settings > WorkStation > Collection has an explicit Save action. Setup is unchanged.

A saved interval takes precedence over the environment default and is loaded by the existing worker settings refresh. No extra timer, database table or restart is needed. Preserve custom environment defaults until the person explicitly saves a supported interval. New installations retain the 15-minute default.

Keep the existing scheduling anchor (latest run request time). Changing the interval does not cancel or restart an active collection, and manual requests remain immediate. Individual source throttles, background history fetching and daily update checks are unchanged. Increasing the normal collection interval does not promise a proportional usage reduction.

## Trade-off and lesson

An explicit Save costs one more click than immediate-save radio buttons, but avoids changing collection on accidental selection. Rescheduling from the moment of saving would introduce another timing rule and delay a collection that was already due under a shorter interval; retaining the existing anchor keeps scheduling predictable.

Worker time comparisons normalise SQLite's naive UTC timestamps while preserving Postgres's timezone-aware values, so the same scheduling boundary tests exercise both database forms.
