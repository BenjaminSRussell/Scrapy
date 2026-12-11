//! Deterministic core of Stage 4 entity summarization, ported from
//! `src/stage4/entity_summarization.py`.
//!
//! * `merge_keep`: `merge_facts` keeps the first copy of each (`fact_text`, `source_url`) pair.
//!   Returns the kept indices into `prior + new`.
//! * `cluster_signature`: `cluster_signature` JSON, byte-identical to Python
//!   `json.dumps(groups, ensure_ascii=False, separators=(",", ":"))`.
//! * `citation_map`: `_create_citations` numbering (only facts with source refs get a number).
//! * `embed_citations`: `_embed_citations` marker append.
//!
//! The abstractive model is not here. `SummaryModel` is the seam; Python keeps the
//! transformers pipeline and passes its output in.

use std::collections::HashSet;

/// (`fact_text`, `source_url`) with Python's `str(x or "")` already applied by the caller.
pub type FactKey = (String, String);

/// Indices (into `prior + new`) of facts kept by `merge_facts`, in order.
#[must_use]
pub fn merge_keep(prior: &[FactKey], new: &[FactKey]) -> Vec<usize> {
    let mut seen: HashSet<&FactKey> = HashSet::new();
    let mut kept = Vec::new();
    for (i, key) in prior.iter().chain(new.iter()).enumerate() {
        if seen.insert(key) {
            kept.push(i);
        }
    }
    kept
}

#[derive(Debug, PartialEq, Eq)]
pub enum SignatureError {
    IndexOutOfRange(usize),
}

/// Membership of each cluster, sorted, as Python's `cluster_signature`.
pub fn cluster_signature(
    facts: &[FactKey],
    clusters: &[Vec<usize>],
) -> Result<String, SignatureError> {
    let mut groups: Vec<Vec<[&str; 2]>> = Vec::with_capacity(clusters.len());
    for indices in clusters {
        let mut members: Vec<[&str; 2]> = Vec::with_capacity(indices.len());
        for &i in indices {
            let f = facts.get(i).ok_or(SignatureError::IndexOutOfRange(i))?;
            members.push([f.0.as_str(), f.1.as_str()]);
        }
        members.sort_unstable();
        groups.push(members);
    }
    groups.sort();
    Ok(serde_json::to_string(&groups).expect("string arrays always serialize"))
}

/// `_create_citations`: for each fact (by index) with source refs, a 1-based citation number.
/// Returns (`citation_number`, `fact_index`) pairs.
#[must_use]
pub fn citation_map(has_refs: &[bool]) -> Vec<(usize, usize)> {
    let mut out = Vec::new();
    let mut num = 1;
    for (i, &has) in has_refs.iter().enumerate() {
        if has {
            out.push((num, i));
            num += 1;
        }
    }
    out
}

/// `_embed_citations`: append " [n] [m]..." when there are citations, else return the summary.
#[must_use]
pub fn embed_citations(summary: &str, numbers: &[usize]) -> String {
    if numbers.is_empty() {
        return summary.to_string();
    }
    let markers: Vec<String> = numbers.iter().map(|n| format!("[{n}]")).collect();
    format!("{summary} {}", markers.join(" "))
}

/// Model seam. Production: Python transformers pipeline (not in this crate).
/// Tests use `FixedModel`. The caller falls back to the first sentences on `Err`,
/// as the Python code does on summarizer exceptions.
pub trait SummaryModel {
    fn summarize(&self, input_text: &str) -> Result<String, String>;
}

/// Test double: returns a fixed summary, or fails when `fail` is set.
pub struct FixedModel {
    pub text: String,
    pub fail: bool,
}

impl SummaryModel for FixedModel {
    fn summarize(&self, _input_text: &str) -> Result<String, String> {
        if self.fail {
            Err("model unavailable".into())
        } else {
            Ok(self.text.clone())
        }
    }
}

/// Python: `". ".join(input_text.split(".")[:3]) + "."`
#[must_use]
pub fn fallback_summary(input_text: &str) -> String {
    let parts: Vec<&str> = input_text.split('.').take(3).collect();
    format!("{}.", parts.join(". "))
}

/// Summary text: model output, or the Python fallback when the model fails.
pub fn summarize_with_fallback(model: &dyn SummaryModel, input_text: &str) -> String {
    match model.summarize(input_text) {
        Ok(text) => text,
        Err(_) => fallback_summary(input_text),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn k(t: &str, u: &str) -> FactKey {
        (t.to_string(), u.to_string())
    }

    #[test]
    fn merge_keeps_first_copy_across_prior_and_new() {
        let prior = vec![k("a", "u1"), k("b", "u1")];
        let new = vec![k("a", "u1"), k("a", "u2"), k("b", "u1")];
        // indices into prior+new: 0,1 kept; 2 dup; 3 kept (a,u2); 4 dup
        assert_eq!(merge_keep(&prior, &new), vec![0, 1, 3]);
    }

    #[test]
    fn signature_sorts_and_is_stable_under_cluster_order() {
        let facts = vec![k("z", "u"), k("a", "v"), k("a", "u")];
        let s1 = cluster_signature(&facts, &[vec![0, 1], vec![2]]).unwrap();
        let s2 = cluster_signature(&facts, &[vec![2], vec![1, 0]]).unwrap();
        assert_eq!(s1, s2);
        assert_eq!(s1, r#"[[["a","u"]],[["a","v"],["z","u"]]]"#);
    }

    #[test]
    fn signature_escapes_like_python() {
        let facts = vec![k("say \"hi\"\n\t\u{1}é", "http://x/y")];
        let s = cluster_signature(&facts, &[vec![0]]).unwrap();
        assert_eq!(s, "[[[\"say \\\"hi\\\"\\n\\t\\u0001é\",\"http://x/y\"]]]");
    }

    #[test]
    fn signature_rejects_bad_index() {
        assert_eq!(
            cluster_signature(&[], &[vec![0]]),
            Err(SignatureError::IndexOutOfRange(0))
        );
    }

    #[test]
    fn citations_number_only_referenced_facts() {
        assert_eq!(
            citation_map(&[false, true, true, false, true]),
            vec![(1, 1), (2, 2), (3, 4)]
        );
        assert_eq!(citation_map(&[false]), [] as [(usize, usize); 0]);
    }

    #[test]
    fn embed_appends_markers_only_when_present() {
        assert_eq!(embed_citations("Summary.", &[]), "Summary.");
        assert_eq!(embed_citations("Summary.", &[1, 2]), "Summary. [1] [2]");
    }

    #[test]
    fn model_failure_uses_python_fallback() {
        let text = "One. Two. Three. Four.";
        let ok = FixedModel {
            text: "Model text.".into(),
            fail: false,
        };
        let bad = FixedModel {
            text: String::new(),
            fail: true,
        };
        assert_eq!(summarize_with_fallback(&ok, text), "Model text.");
        assert_eq!(summarize_with_fallback(&bad, text), "One.  Two.  Three.");
    }
}
