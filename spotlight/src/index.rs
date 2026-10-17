use crate::Config;
use anyhow::{Context, Result};
use rusqlite::{Connection, OptionalExtension, params};
use std::{
    collections::{HashMap, HashSet},
    fs::File,
    io::Read,
    os::{fd::FromRawFd, unix::fs::MetadataExt},
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};
use walkdir::WalkDir;

const SKIP_DIRS: &[&str] = &[
    "node_modules",
    "target",
    "vendor",
    "__pycache__",
    "venv",
    "env",
    "site-packages",
    "backups",
    "secrets",
    "credentials",
    "config",
    "data",
    "Cache",
    "cache",
    "Trash",
];
const PRIVATE_NAMES: &[&str] = &[
    "memory.md",
    "lessons.md",
    "user.md",
    "soul.md",
    "agents.md",
    "authorized_keys",
    "known_hosts",
    "shadow",
    "gshadow",
    "passwd",
    "credential.xml",
    "wireguard.conf",
];
/// Applies to both crawling and serving: policy changes revoke old results immediately.
pub fn allowed(path: &Path, cfg: &Config) -> bool {
    if !path.is_absolute()
        || !cfg.roots.iter().any(|r| path.starts_with(r))
        || cfg.exclude.iter().any(|r| path.starts_with(r))
    {
        return false;
    }
    let home = crate::home();
    // Never enter other users, virtual FS, runtime stores, mounts or backups.
    for root in [
        "/proc",
        "/sys",
        "/dev",
        "/run",
        "/tmp",
        "/var",
        "/root",
        "/media",
        "/mnt",
        "/boot",
        "/lost+found",
    ] {
        if path.starts_with(root) {
            return false;
        }
    }
    if path.starts_with("/home") && !path.starts_with(&home) {
        return false;
    }
    let app_root = home.join(".local/share/applications");
    let app = path.starts_with(&app_root);
    for component in path.components() {
        let name = component.as_os_str().to_string_lossy();
        if name.starts_with('.') && !(app && [".local"].contains(&name.as_ref())) {
            return false;
        }
        if SKIP_DIRS.iter().any(|v| name.eq_ignore_ascii_case(v)) {
            return false;
        }
        let low = name.to_lowercase();
        if low.contains("credential")
            || low.contains("secret")
            || low.contains("password")
            || low.contains("token")
            || low.contains("session")
            || low.contains("cookie")
            || low.starts_with("id_rsa")
            || low.starts_with("id_ed25519")
            || low.contains(".env")
            || low.ends_with(".pem")
            || low.ends_with(".key")
            || low.ends_with(".p12")
            || low.ends_with(".sqlite")
            || low.ends_with(".sqlite3")
            || low.ends_with(".db")
            || PRIVATE_NAMES.contains(&low.as_str())
        {
            return false;
        }
    }
    true
}
// Linux openat2 prevents symlinks in EVERY component, including a renamed parent.
pub fn open_regular(path: &Path) -> Result<File> {
    #[repr(C)]
    struct How {
        flags: u64,
        mode: u64,
        resolve: u64,
    }
    let c = std::ffi::CString::new(path.as_os_str().as_encoded_bytes())?;
    let how = How {
        flags: (libc::O_RDONLY | libc::O_CLOEXEC | libc::O_NONBLOCK) as u64,
        mode: 0,
        resolve: 0x04 | 0x02,
    };
    let fd = unsafe {
        libc::syscall(
            libc::SYS_openat2,
            libc::AT_FDCWD,
            c.as_ptr(),
            &how,
            std::mem::size_of::<How>(),
        )
    };
    if fd < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let f = unsafe { File::from_raw_fd(fd as i32) };
    let m = f.metadata()?;
    anyhow::ensure!(
        m.is_file() && m.nlink() == 1,
        "not an ordinary single-link file"
    );
    Ok(f)
}
pub fn accessible(path: &Path, cfg: &Config) -> bool {
    allowed(path, cfg) && open_regular(path).is_ok()
}
fn content(path: &Path, cfg: &Config) -> String {
    if !path.starts_with(crate::home()) {
        return String::new();
    }
    let ext = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_lowercase();
    if ![
        "txt", "md", "rst", "rs", "py", "js", "ts", "jsx", "tsx", "c", "h", "cpp", "go", "java",
        "html", "css", "scss", "sh", "toml", "csv", "tsv",
    ]
    .contains(&ext.as_str())
    {
        return String::new();
    }
    let Ok(f) = open_regular(path) else {
        return String::new();
    };
    if !f.metadata().is_ok_and(|m| m.len() <= cfg.max_file_bytes) {
        return String::new();
    }
    let mut bytes = Vec::new();
    if f.take(cfg.max_file_bytes + 1)
        .read_to_end(&mut bytes)
        .is_err()
        || bytes.len() as u64 > cfg.max_file_bytes
        || bytes.contains(&0)
    {
        return String::new();
    }
    let Ok(text) = String::from_utf8(bytes) else {
        return String::new();
    };
    // Defense in depth: do not persist or embed likely credential-bearing text.
    let lower = text.to_lowercase();
    if [
        "private key-----",
        "api_key",
        "api-key",
        "access_token",
        "refresh_token",
        "bot_token",
        "client_secret",
        "password=",
        "password:",
        "password =",
        "authorization: bearer",
        "sk-proj-",
        "ghp_",
    ]
    .iter()
    .any(|s| lower.contains(s))
    {
        return String::new();
    }
    text.chars().take(cfg.max_text_chars).collect()
}
fn chunks(text: &str, max: usize) -> Vec<String> {
    let chars: Vec<char> = text.chars().collect();
    if chars.is_empty() {
        return vec![String::new()];
    }
    (0..chars.len())
        .step_by(1600)
        .take(max.max(1))
        .map(|i| chars[i..(i + 1900).min(chars.len())].iter().collect())
        .collect()
}
fn desktop(text: &str) -> Option<(String, String, String)> {
    let mut fields = HashMap::new();
    let mut main = false;
    for line in text.lines() {
        if line.starts_with('[') {
            main = line == "[Desktop Entry]";
            continue;
        }
        if main && let Some((k, v)) = line.split_once('=') {
            fields.insert(k.trim(), v.trim());
        }
    }
    if fields.get("Type") != Some(&"Application")
        || fields.get("Hidden") == Some(&"true")
        || fields.get("NoDisplay") == Some(&"true")
    {
        return None;
    }
    let name = fields.get("Name")?.to_string();
    let desc = format!(
        "{} {} {}",
        fields.get("GenericName").unwrap_or(&""),
        fields.get("Comment").unwrap_or(&""),
        fields.get("Keywords").unwrap_or(&"")
    )
    .replace(';', " ");
    Some((
        name,
        desc,
        fields
            .get("Icon")
            .unwrap_or(&"application-x-executable")
            .to_string(),
    ))
}
pub fn refresh(db: &Connection, cfg: &Config) -> Result<serde_json::Value> {
    let app_roots = [
        crate::home().join(".local/share/applications"),
        PathBuf::from("/usr/local/share/applications"),
        PathBuf::from("/usr/share/applications"),
    ];
    refresh_with_apps(db, cfg, &app_roots)
}
pub(crate) fn refresh_with_apps(
    db: &Connection,
    cfg: &Config,
    app_roots: &[PathBuf],
) -> Result<serde_json::Value> {
    let stamp = SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos() as i64;
    let mut roots = cfg.roots.clone();
    for root in app_roots {
        if root.is_dir() && !roots.contains(root) {
            roots.push(root.clone());
        }
    }
    let mut policy = cfg.clone();
    policy.roots = roots.clone();
    let mut seen = HashSet::new();
    let mut app_ids = HashSet::new();
    let mut preferred_apps: HashMap<String, Option<PathBuf>> = HashMap::new();
    let mut scanned = 0usize;
    let mut updated = 0usize;
    let mut errors = 0usize;
    let mut capped = false;
    db.execute_batch("BEGIN IMMEDIATE")?;
    let result = (|| -> Result<()> {
        for root in app_roots.iter().chain(roots.iter()) {
            if !root.is_dir() {
                continue;
            }
            let it = WalkDir::new(root)
                .follow_links(false)
                .same_file_system(true)
                .sort_by_file_name()
                .into_iter()
                .filter_entry(|e| e.depth() == 0 || allowed(e.path(), &policy));
            for entry in it {
                let entry = match entry {
                    Ok(e) => e,
                    Err(_) => {
                        errors += 1;
                        continue;
                    }
                };
                let path = entry.path();
                if !entry.file_type().is_file()
                    || !allowed(path, &policy)
                    || !seen.insert(path.to_path_buf())
                {
                    continue;
                }
                if scanned >= cfg.max_files && !app_roots.iter().any(|r| path.starts_with(r)) {
                    capped = true;
                    break;
                }
                let Ok(f) = open_regular(path) else {
                    errors += 1;
                    continue;
                };
                let meta = f.metadata()?;
                let mut name = entry.file_name().to_string_lossy().to_string();
                let mut kind = "file";
                let mut desc = String::new();
                let mut icon = "text-x-generic".to_string();
                if path.extension().is_some_and(|e| e == "desktop")
                    && app_roots.iter().any(|r| path.starts_with(r))
                {
                    let id = app_roots
                        .iter()
                        .find_map(|r| path.strip_prefix(r).ok())
                        .unwrap()
                        .to_string_lossy()
                        .replace('/', "-");
                    if !app_ids.insert(id.clone()) {
                        continue;
                    }
                    preferred_apps.insert(id.clone(), None);
                    let mut text = String::new();
                    if f.take(128_000).read_to_string(&mut text).is_err() {
                        continue;
                    }
                    let Some((n, d, i)) = desktop(&text) else {
                        continue;
                    };
                    preferred_apps.insert(id, Some(path.to_path_buf()));
                    name = n;
                    desc = d;
                    icon = i;
                    kind = "application";
                }
                scanned += 1;
                let mtime = meta.mtime() * 1_000_000_000 + meta.mtime_nsec();
                let signature = format!(
                    "v1:{}:{}:{}:{}:{}:{}:{}:{}:{}:{}:{}",
                    cfg.max_file_bytes,
                    cfg.max_text_chars,
                    cfg.max_chunks_per_file,
                    meta.dev(),
                    meta.ino(),
                    mtime,
                    meta.len(),
                    meta.ctime(),
                    meta.ctime_nsec(),
                    meta.mode(),
                    meta.uid()
                );
                let old: Option<(i64, String)> = db
                    .query_row(
                        "SELECT id,stamp FROM files WHERE path=?1",
                        [path.to_string_lossy().as_ref()],
                        |r| Ok((r.get(0)?, r.get(1)?)),
                    )
                    .optional()?;
                if let Some((id, old_stamp)) = &old
                    && old_stamp == &signature
                {
                    db.execute("UPDATE files SET seen=?1 WHERE id=?2", params![stamp, id])?;
                    continue;
                }
                let body = if kind == "application" {
                    desc.clone()
                } else {
                    content(path, cfg)
                };
                if let Some((id, _)) = old {
                    db.execute("DELETE FROM text_fts WHERE rowid IN (SELECT id FROM chunks WHERE file_id=?1)",[id])?;
                    db.execute("DELETE FROM chunks WHERE file_id=?1", [id])?;
                }
                db.execute("INSERT INTO files(path,name,kind,icon,description,mtime,size,stamp,seen) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9) ON CONFLICT(path) DO UPDATE SET name=excluded.name,kind=excluded.kind,icon=excluded.icon,description=excluded.description,mtime=excluded.mtime,size=excluded.size,stamp=excluded.stamp,seen=excluded.seen",params![path.to_string_lossy(),name,kind,icon,desc,mtime,meta.len() as i64,signature,stamp])?;
                let id: i64 = db.query_row(
                    "SELECT id FROM files WHERE path=?1",
                    [path.to_string_lossy().as_ref()],
                    |r| r.get(0),
                )?;
                for (ordinal, chunk) in chunks(&body, cfg.max_chunks_per_file).iter().enumerate() {
                    db.execute(
                        "INSERT INTO chunks(file_id,ordinal,text) VALUES(?1,?2,?3)",
                        params![id, ordinal as i64, chunk],
                    )?;
                    db.execute(
                        "INSERT INTO text_fts(rowid,name,path,text) VALUES(?1,?2,?3,?4)",
                        params![db.last_insert_rowid(), name, path.to_string_lossy(), chunk],
                    )?;
                }
                updated += 1;
            }
            if capped {
                break;
            }
        }
        // Prune revoked/missing records even on capped or partial scans. Hidden app
        // tombstones and successful scans also evict unseen old app definitions.
        let mut stmt = db.prepare("SELECT id,path,kind,seen FROM files")?;
        let stale = stmt
            .query_map([], |r| {
                Ok((
                    r.get::<_, i64>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, i64>(3)?,
                ))
            })?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        for (id, path, kind, last) in stale {
            let superseded = app_roots
                .iter()
                .find_map(|r| Path::new(&path).strip_prefix(r).ok())
                .map(|p| p.to_string_lossy().replace('/', "-"))
                .and_then(|id| preferred_apps.get(&id))
                .is_some_and(|preferred| preferred.as_deref() != Some(Path::new(&path)));
            if superseded
                || !accessible(Path::new(&path), &policy)
                || (kind == "application" && last != stamp && !capped && errors == 0)
            {
                db.execute(
                    "DELETE FROM text_fts WHERE rowid IN (SELECT id FROM chunks WHERE file_id=?1)",
                    [id],
                )?;
                db.execute("DELETE FROM files WHERE id=?1", [id])?;
            }
        }
        db.execute(
            "INSERT OR REPLACE INTO meta VALUES('last_scan',?1)",
            [stamp.to_string()],
        )?;
        Ok(())
    })();
    match result {
        Ok(()) => db.execute_batch("COMMIT")?,
        Err(e) => {
            db.execute_batch("ROLLBACK")?;
            return Err(e).context("index transaction rolled back");
        }
    }
    Ok(serde_json::json!({"scanned":scanned,"updated":updated,"unreadable":errors,"capped":capped}))
}
#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    #[test]
    fn policy_denies_private_and_mounts() {
        let cfg = Config {
            roots: vec![PathBuf::from("/")],
            ..Config::default()
        };
        for p in [
            "/etc/shadow",
            "/proc/self/mem",
            "/mnt/backup/note.txt",
            "/home/other/file.txt",
            "/opt/app/.env",
            "/opt/app/credentials.json",
            "/opt/app/session.json",
            "/opt/app/node_modules/x.js",
        ] {
            assert!(!allowed(Path::new(p), &cfg), "{p}");
        }
        assert!(allowed(
            Path::new("/usr/share/applications/firefox.desktop"),
            &cfg
        ));
    }
    #[test]
    fn no_symlink_or_hardlink_reads() {
        let d = tempfile::tempdir().unwrap();
        let p = d.path().join("a");
        fs::write(&p, "hello").unwrap();
        assert!(open_regular(&p).is_ok());
        std::os::unix::fs::symlink(&p, d.path().join("b")).unwrap();
        assert!(open_regular(&d.path().join("b")).is_err());
        fs::hard_link(&p, d.path().join("c")).unwrap();
        assert!(open_regular(&p).is_err());
    }
    #[test]
    fn desktop_and_unicode_chunks() {
        assert!(desktop("[Desktop Entry]\nType=Application\nName=Hidden\nHidden=true").is_none());
        let text = "旅行🪴".repeat(2000);
        let c = chunks(&text, 3);
        assert_eq!(c.len(), 3);
        assert_eq!(c[0].chars().count(), 1900);
    }
}

#[cfg(test)]
mod override_tests {
    use super::*;
    #[test]
    fn hidden_override_revokes_even_with_capped_scan() {
        let dir = tempfile::Builder::new()
            .prefix("lumen-override-")
            .tempdir_in(crate::home())
            .unwrap();
        let user = dir.path().join("user-apps");
        let system = dir.path().join("system-apps");
        fs::create_dir(&user).unwrap();
        fs::create_dir(&system).unwrap();
        let app = system.join("example.desktop");
        fs::write(
            &app,
            "[Desktop Entry]\nType=Application\nName=Example\nExec=example\n",
        )
        .unwrap();
        let cfg = Config {
            roots: vec![dir.path().into()],
            max_files: 1,
            ..Config::default()
        };
        let db = crate::store::open(&dir.path().join("fixture.sqlite")).unwrap();
        refresh_with_apps(&db, &cfg, &[user.clone(), system.clone()]).unwrap();
        assert_eq!(crate::store::status(&db).unwrap()["applications"], 1);
        fs::write(
            user.join("example.desktop"),
            "[Desktop Entry]\nType=Application\nName=Hidden\nHidden=true\n",
        )
        .unwrap();
        fs::write(dir.path().join("a.txt"), "test").unwrap();
        fs::write(dir.path().join("b.txt"), "test").unwrap();
        let report = refresh_with_apps(&db, &cfg, &[user, system]).unwrap();
        assert_eq!(report["capped"], true);
        assert_eq!(crate::store::status(&db).unwrap()["applications"], 0);
    }
    use std::fs;
}
