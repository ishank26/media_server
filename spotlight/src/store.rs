use anyhow::{Result, bail};
use rusqlite::Connection;
use std::{path::Path, time::Duration};
pub fn open(path: &Path) -> Result<Connection> {
    if path
        .symlink_metadata()
        .is_ok_and(|m| m.file_type().is_symlink())
    {
        bail!("database symlink refused");
    }
    let db = Connection::open(path)?;
    db.busy_timeout(Duration::from_secs(5))?;
    db.execute_batch("PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY,path TEXT UNIQUE NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,icon TEXT NOT NULL,description TEXT NOT NULL,mtime INTEGER NOT NULL,size INTEGER NOT NULL,stamp TEXT NOT NULL,seen INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY,file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,ordinal INTEGER NOT NULL,text TEXT NOT NULL,vector BLOB);
    CREATE INDEX IF NOT EXISTS chunks_file ON chunks(file_id);
    CREATE VIRTUAL TABLE IF NOT EXISTS text_fts USING fts5(name,path,text,tokenize='unicode61');
    CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);")?;
    // This ID includes checkpoint, pooling, normalization, dimensions and prefixes.
    let identity = format!("{}:search-result-document-v1", crate::embed::MODEL);
    let old: Option<String> = db
        .query_row(
            "SELECT value FROM meta WHERE key='embedding_identity'",
            [],
            |r| r.get(0),
        )
        .ok();
    if old.as_deref() != Some(&identity) {
        db.execute("UPDATE chunks SET vector=NULL", [])?;
        db.execute(
            "INSERT OR REPLACE INTO meta VALUES('embedding_identity',?1)",
            [identity],
        )?;
    }
    Ok(db)
}
pub fn status(db: &Connection) -> Result<serde_json::Value> {
    let count = |sql: &str| -> Result<i64> { Ok(db.query_row(sql, [], |r| r.get(0))?) };
    let last: Option<String> = db
        .query_row("SELECT value FROM meta WHERE key='last_scan'", [], |r| {
            r.get(0)
        })
        .ok();
    Ok(
        serde_json::json!({"files":count("SELECT count(*) FROM files WHERE kind!='application'")?,"applications":count("SELECT count(*) FROM files WHERE kind='application'")?,"chunks":count("SELECT count(*) FROM chunks")?,"embedded":count("SELECT count(*) FROM chunks WHERE vector IS NOT NULL")?,"pending":count("SELECT count(*) FROM chunks WHERE vector IS NULL")?,"last_scan":last,"model":crate::embed::MODEL}),
    )
}

pub fn read_only(path: &Path) -> Result<Connection> {
    if path
        .symlink_metadata()
        .is_ok_and(|m| m.file_type().is_symlink())
    {
        bail!("database symlink refused");
    }
    let db = Connection::open_with_flags(
        path,
        rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY | rusqlite::OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )?;
    db.busy_timeout(Duration::from_millis(100))?;
    Ok(db)
}
