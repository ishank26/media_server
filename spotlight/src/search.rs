use crate::{Config, embed, index};
use anyhow::Result;
use rusqlite::{Connection, params};
use serde::Serialize;
use std::{collections::HashMap, path::Path};
#[derive(Clone, Serialize)]
pub struct Hit {
    pub id: i64,
    pub path: String,
    pub name: String,
    pub kind: String,
    pub icon: String,
    pub excerpt: String,
    pub score: f32,
    pub semantic: bool,
    pub size: u64,
    pub modified: i64,
}
#[derive(Serialize)]
pub struct Results {
    pub results: Vec<Hit>,
    pub mode: String,
    pub message: String,
    pub elapsed_ms: u128,
    pub status: serde_json::Value,
}
fn read_hit(r: &rusqlite::Row) -> rusqlite::Result<Hit> {
    Ok(Hit {
        id: r.get(0)?,
        path: r.get(1)?,
        name: r.get(2)?,
        kind: r.get(3)?,
        icon: r.get(4)?,
        excerpt: r.get(5)?,
        size: r.get::<_, i64>(6)? as u64,
        modified: r.get(7)?,
        score: 0.,
        semantic: false,
    })
}
const FIELDS: &str = "f.id,f.path,f.name,f.kind,f.icon,substr(c.text,1,480),f.size,f.mtime";
fn name_score(name: &str, q: &str) -> f32 {
    let name = name.to_lowercase();
    if name == q {
        100.
    } else if name.starts_with(q) {
        85.
    } else if name.contains(q) {
        65.
    } else if q.split_whitespace().all(|t| name.contains(t)) {
        45.
    } else {
        0.
    }
}
fn pattern(q: &str) -> String {
    format!(
        "%{}%",
        q.replace('\\', "\\\\")
            .replace('%', "\\%")
            .replace('_', "\\_")
    )
}
fn fts_query(q: &str) -> String {
    q.split(|c: char| !c.is_alphanumeric())
        .filter(|s| !s.is_empty())
        .take(12)
        .map(|t| format!("\"{}\"*", t.replace('"', "")))
        .collect::<Vec<_>>()
        .join(" OR ")
}
pub fn search(
    db: &Connection,
    cfg: &Config,
    query: &str,
    keyword: bool,
    limit: usize,
    kind: &str,
) -> Result<Results> {
    let start = std::time::Instant::now();
    let q = query
        .trim()
        .chars()
        .take(300)
        .collect::<String>()
        .to_lowercase();
    let mut hits: HashMap<i64, Hit> = HashMap::new();
    let kind = if ["file", "application"].contains(&kind) {
        kind
    } else {
        "all"
    };
    let sql = format!(
        "SELECT {FIELDS} FROM files f JOIN chunks c ON c.file_id=f.id AND c.ordinal=0 WHERE (?1='all' OR f.kind=?1) AND (?2='' OR lower(f.name) LIKE ?3 ESCAPE '\\') ORDER BY (lower(f.name)=?2) DESC,(lower(f.name) LIKE ?4 ESCAPE '\\') DESC,(f.kind='application') DESC,lower(f.name) LIMIT 240"
    );
    let mut stmt = db.prepare(&sql)?;
    for row in stmt.query_map(
        params![kind, q, pattern(&q), pattern(&q).trim_start_matches('%')],
        read_hit,
    )? {
        let mut h = row?;
        h.score = name_score(&h.name, &q);
        if q.is_empty() {
            h.score = if h.kind == "application" { 30. } else { 1. };
        }
        hits.insert(h.id, h);
    }
    let fts = fts_query(&q);
    if !fts.is_empty() {
        let sql = format!(
            "SELECT {FIELDS},bm25(text_fts,8.0,1.0,1.0) FROM text_fts JOIN chunks c ON c.id=text_fts.rowid JOIN files f ON f.id=c.file_id WHERE text_fts MATCH ?1 AND (?2='all' OR f.kind=?2) ORDER BY bm25(text_fts,8.0,1.0,1.0) LIMIT 160"
        );
        let mut stmt = db.prepare(&sql)?;
        for (rank, row) in stmt.query_map(params![fts, kind], read_hit)?.enumerate() {
            let mut h = row?;
            h.score = name_score(&h.name, &q).max(20. + 12. / (1. + rank as f32 / 10.));
            hits.entry(h.id)
                .and_modify(|old| {
                    if h.score > old.score {
                        *old = h.clone();
                    }
                })
                .or_insert(h);
        }
    }
    let status = crate::store::status(db)?;
    let embedded = status["embedded"].as_i64().unwrap_or(0);
    let mut mode = "keyword".to_string();
    let mut message = String::new();
    if !keyword && !q.is_empty() {
        if embedded == 0 {
            message = "Semantic index is waiting for local Gemma resources".into();
        } else {
            match embed::embed(&[format!("task: search result | query: {q}")]) {
                Ok(v) => {
                    mode = "hybrid".into();
                    let v = &v[0];
                    let sql = format!(
                        "SELECT {FIELDS},c.vector FROM chunks c JOIN files f ON f.id=c.file_id WHERE c.vector IS NOT NULL AND (?1='all' OR f.kind=?1)"
                    );
                    let mut stmt = db.prepare(&sql)?;
                    let mut best: Vec<(f32, Hit)> = Vec::new();
                    let mut rows = stmt.query([kind])?;
                    while let Some(row) = rows.next()? {
                        let bytes: Vec<u8> = row.get(8)?;
                        let Ok(w) = embed::decode(&bytes) else {
                            continue;
                        };
                        let sim = v.iter().zip(w).map(|(a, b)| a * b).sum::<f32>();
                        if sim < 0.25 {
                            continue;
                        }
                        if best.len() < 120 || sim > best.last().map_or(0., |p| p.0) {
                            let h = read_hit(row)?;
                            best.push((sim, h));
                            best.sort_by(|a, b| b.0.total_cmp(&a.0));
                            best.truncate(120);
                        }
                    }
                    for (sim, mut h) in best {
                        let gain = (sim - 0.20) * 65.;
                        h.score = name_score(&h.name, &q).max(gain);
                        h.semantic = true;
                        hits.entry(h.id)
                            .and_modify(|old| {
                                old.score = old.score.max(h.score) + 3.;
                                old.semantic = true;
                                if old.excerpt.is_empty() {
                                    old.excerpt = h.excerpt.clone();
                                }
                            })
                            .or_insert(h);
                    }
                }
                Err(_) => {
                    message =
                        "Semantic search is waiting for local Gemma; showing keyword matches".into()
                }
            }
        }
    }
    let mut results = hits.into_values().collect::<Vec<_>>();
    results.sort_by(|a, b| {
        b.score
            .total_cmp(&a.score)
            .then_with(|| a.name.cmp(&b.name))
    });
    let mut policy = cfg.clone();
    policy
        .roots
        .push(crate::home().join(".local/share/applications"));
    policy.roots.push("/usr/share/applications".into());
    policy.roots.push("/usr/local/share/applications".into());
    results.retain(|h| index::accessible(Path::new(&h.path), &policy));
    results.truncate(limit);
    Ok(Results {
        results,
        mode,
        message,
        elapsed_ms: start.elapsed().as_millis(),
        status,
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn literal_query_syntax() {
        assert_eq!(fts_query("\" OR * ; --"), "\"OR\"*");
        assert_eq!(pattern("a_b%"), "%a\\_b\\%%");
        assert!(name_score("Firefox", "fire") > name_score("A Firefox guide", "fire"));
    }
    #[test]
    fn exact_name_survives_candidate_limit() {
        let dir = tempfile::Builder::new()
            .prefix("lumen-ranking-")
            .tempdir_in(crate::home())
            .unwrap();
        let target = dir.path().join("target.txt");
        std::fs::write(&target, "sample").unwrap();
        let cfg = Config {
            roots: vec![dir.path().into()],
            ..Config::default()
        };
        let db = crate::store::open(&dir.path().join("fixture.sqlite")).unwrap();
        for i in 0..301 {
            let name = if i == 300 {
                "target.txt".to_string()
            } else {
                format!("000{i:03}target.txt")
            };
            db.execute("INSERT INTO files(path,name,kind,icon,description,mtime,size,stamp,seen) VALUES(?1,?2,'file','','',0,0,'',0)",params![dir.path().join(&name).to_string_lossy(),name]).unwrap();
            db.execute(
                "INSERT INTO chunks(file_id,ordinal,text) VALUES(?1,0,'')",
                [db.last_insert_rowid()],
            )
            .unwrap();
        }
        let result = search(&db, &cfg, "target.txt", true, 10, "file").unwrap();
        assert_eq!(result.results[0].path, target.to_str().unwrap());
    }
    #[test]
    fn refresh_search_delete_and_revoke() {
        let d = tempfile::Builder::new()
            .prefix("lumen-fixture-")
            .tempdir_in(crate::home())
            .unwrap();
        let p = d.path().join("meeting.txt");
        std::fs::write(&p, "Architectural ideas for the quiet observatory").unwrap();
        let cfg = Config {
            roots: vec![d.path().into()],
            ..Config::default()
        };
        let db = crate::store::open(&d.path().join("index.sqlite")).unwrap();
        index::refresh_with_apps(&db, &cfg, &[]).unwrap();
        let r = search(&db, &cfg, "observatory", true, 10, "file").unwrap();
        assert_eq!(r.results.len(), 1);
        assert_eq!(r.results[0].path, p.to_str().unwrap());
        let mut revoked = cfg.clone();
        revoked.exclude.push(p.clone());
        assert!(
            search(&db, &revoked, "observatory", true, 10, "file")
                .unwrap()
                .results
                .is_empty()
        );
        std::fs::write(&p, "Updated meeting about rainwater").unwrap();
        index::refresh_with_apps(&db, &cfg, &[]).unwrap();
        assert!(
            search(&db, &cfg, "observatory", true, 10, "file")
                .unwrap()
                .results
                .is_empty()
        );
        assert_eq!(
            search(&db, &cfg, "rainwater", true, 10, "file")
                .unwrap()
                .results
                .len(),
            1
        );
        std::fs::remove_file(p).unwrap();
        index::refresh_with_apps(&db, &cfg, &[]).unwrap();
        assert!(
            search(&db, &cfg, "rainwater", true, 10, "file")
                .unwrap()
                .results
                .is_empty()
        );
    }
}
