//! Port of the spec assembly in `src/utils/kafka_topics.py` `topic_plan`. Python does the config
//! reads and the type coercions (`int(...)`, `str(...)`, which can raise); Rust assembles each
//! `TopicSpec`: the broker-default -1 counts and the `retention.ms` / `cleanup.policy` config keys.
pub mod wire;

use std::collections::BTreeMap;

/// One merged `kafka.topics` entry with its settings already coerced by Python.
pub struct Entry {
    pub logical: String,
    pub name: String,
    pub partitions: i64,
    pub replication_factor: i64,
    /// `str(int(retention_ms))` when the setting is not None, else None.
    pub retention_ms: Option<String>,
    /// `str(cleanup_policy)` when the setting is truthy, else None.
    pub cleanup_policy: Option<String>,
}

#[derive(Debug, PartialEq)]
pub struct Spec {
    pub logical: String,
    pub name: String,
    pub partitions: i64,
    pub replication_factor: i64,
    pub config: BTreeMap<String, String>,
}

#[must_use]
pub fn plan(entries: &[Entry]) -> Vec<Spec> {
    entries
        .iter()
        .map(|e| {
            let mut config = BTreeMap::new();
            if let Some(r) = &e.retention_ms {
                config.insert("retention.ms".to_string(), r.clone());
            }
            if let Some(c) = &e.cleanup_policy {
                config.insert("cleanup.policy".to_string(), c.clone());
            }
            Spec {
                logical: e.logical.clone(),
                name: e.name.clone(),
                partitions: e.partitions,
                replication_factor: e.replication_factor,
                config,
            }
        })
        .collect()
}
