//! Ports of two pure Python helpers, checked by golden in tests/fixtures:
//! - `text_truncate`: `truncate_text` from `src/utils/text_truncate.py` (#740).
//! - `quantized`: `quantized_offline_summary` from `src/stage3/quantized_model.py` (#652).
//!
//! Lengths and cuts count code points, as Python `len()` and slicing do.

pub mod text_truncate;
pub mod quantized;
