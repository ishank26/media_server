use anyhow::{Result, bail, ensure};
use rusqlite::{Connection, params};
use serde::Deserialize;
use std::time::Duration;
pub const MODEL: &str = "embeddinggemma2-914f7f8-bf16-text-mean-l2-768-v1";
const URL: &str = "http://127.0.0.1:18768/v1/embeddings";
#[derive(Deserialize)]
struct Reply {
    model: String,
    data: Vec<Item>,
}
#[derive(Deserialize)]
struct Item {
    index: usize,
    embedding: Vec<f32>,
}
pub fn embed(texts: &[String]) -> Result<Vec<Vec<f32>>> {
    // Fixed local endpoint, no proxy, redirects, bearer credentials or downloads.
    let agent = ureq::Agent::config_builder()
        .proxy(None)
        .max_redirects(0)
        .timeout_global(Some(Duration::from_secs(32)))
        .build()
        .new_agent();
    let mut res = agent
        .post(URL)
        .send_json(serde_json::json!({"model":MODEL,"input":texts,"encoding_format":"float"}))?;
    let reply: Reply = res.body_mut().with_config().limit(1_048_576).read_json()?;
    ensure!(
        reply.model == MODEL && reply.data.len() == texts.len(),
        "embedding identity/count mismatch"
    );
    let mut rows = reply.data;
    rows.sort_by_key(|v| v.index);
    let mut vectors = Vec::new();
    for (i, row) in rows.into_iter().enumerate() {
        ensure!(row.index == i, "embedding index mismatch");
        vectors.push(normalize(row.embedding)?);
    }
    Ok(vectors)
}
pub fn normalize(mut v: Vec<f32>) -> Result<Vec<f32>> {
    ensure!(
        v.len() == 768 && v.iter().all(|v| v.is_finite()),
        "invalid embedding dimensions/values"
    );
    let norm = v.iter().map(|v| v * v).sum::<f32>().sqrt();
    ensure!(norm.is_finite() && norm > 0.001, "invalid embedding norm");
    for x in &mut v {
        *x /= norm;
    }
    Ok(v)
}
pub fn encode(v: &[f32]) -> Vec<u8> {
    v.iter().flat_map(|v| v.to_le_bytes()).collect()
}
pub fn decode(v: &[u8]) -> Result<Vec<f32>> {
    if v.len() != 768 * 4 {
        bail!("invalid stored vector");
    }
    normalize(
        v.as_chunks::<4>()
            .0
            .iter()
            .map(|v| f32::from_le_bytes(*v))
            .collect(),
    )
}
pub fn pending(db: &Connection, limit: usize) -> Result<serde_json::Value> {
    let mut embedded = 0;
    let mut reason = None;
    while embedded < limit {
        // Prioritize apps, then content-rich files, then name-only system files.
        let mut stmt=db.prepare("SELECT c.id,f.name,f.path,c.text FROM chunks c JOIN files f ON f.id=c.file_id WHERE c.vector IS NULL ORDER BY (f.kind='application') DESC,(length(c.text)>0) DESC,c.id LIMIT ?1")?;
        let rows = stmt
            .query_map([(limit - embedded).min(4) as i64], |r| {
                Ok((
                    r.get::<_, i64>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                ))
            })?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        if rows.is_empty() {
            break;
        }
        let texts = rows
            .iter()
            .map(|(_, n, p, t)| format!("title: {n} | text: {p}\n{t}"))
            .collect::<Vec<_>>();
        match embed(&texts) {
            Ok(vectors) => {
                for ((id, _, _, _), v) in rows.iter().zip(vectors) {
                    db.execute(
                        "UPDATE chunks SET vector=?1 WHERE id=?2",
                        params![encode(&v), id],
                    )?;
                    embedded += 1;
                }
            }
            Err(e) => {
                reason = Some(if e.to_string().contains("503") {
                    "Gemma is waiting for RAM/GPU resources"
                } else {
                    "Local Gemma endpoint unavailable or incompatible"
                });
                break;
            }
        }
    }
    Ok(serde_json::json!({"completed":embedded,"waiting":reason}))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn bad_vectors_refused() {
        assert!(normalize(vec![0.; 768]).is_err());
        assert!(normalize(vec![f32::NAN; 768]).is_err());
        assert!(decode(&[0; 12]).is_err());
        let v = normalize(vec![1.; 768]).unwrap();
        let w = decode(&encode(&v)).unwrap();
        assert!((w.iter().map(|v| v * v).sum::<f32>() - 1.).abs() < 0.0001);
    }
}
