//! Port of `large_doc_processor.validate_chunking` + `chunk_spans`.
//! Offsets are code point indices, like Python `str`.

pub fn validate_chunking(chunk_size: i64, overlap: i64) -> Result<(), String> {
    if chunk_size <= 0 {
        return Err(format!(
            "chunk_size must be a positive integer, got {chunk_size}"
        ));
    }
    if overlap < 0 {
        return Err(format!(
            "overlap must be a non-negative integer, got {overlap}"
        ));
    }
    if 2 * overlap > chunk_size {
        return Err(format!(
            "overlap ({overlap}) must be at most half of chunk_size ({chunk_size})"
        ));
    }
    Ok(())
}

pub fn chunk_spans(
    text: &str,
    chunk_size: i64,
    overlap: i64,
) -> Result<Vec<(usize, usize)>, String> {
    validate_chunking(chunk_size, overlap)?;
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    if n == 0 {
        return Ok(vec![]);
    }
    let (size, ov) = (chunk_size as usize, overlap as usize);
    let mut spans = Vec::new();
    let mut start = 0usize;
    loop {
        let mut end = (start + size).min(n);
        if end < n {
            if let Some(i) = chars[start..end].iter().rposition(|&c| c == '.') {
                if i > size / 2 && i + 1 >= 2 * ov {
                    end = start + i + 1;
                }
            }
        }
        spans.push((start, end));
        if end >= n {
            return Ok(spans);
        }
        start = end - ov;
    }
}
