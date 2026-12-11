//! Ports of two pure Python contracts, checked by golden (see `tests/fixtures/handoff_cases.txt)`:
//! - `chunk_handoff`: `src/stage3/chunk_handoff.py` validate/serialize and the
//!   `src/stage4/chunk_handoff.py` deserialize step (#659).
//! - `js_queue`: `js_spider_enabled` and `count_pending` from `src/stage1/js_queue.py` (#645).
//!
//! Error messages copy the Python text, including `repr()` of values for the simple types the
//! goldens use (None, bool, int, str, list of str). `json.loads` NaN/Infinity are not accepted.

pub mod chunk_handoff;
pub mod js_queue;
pub mod pyrepr;
